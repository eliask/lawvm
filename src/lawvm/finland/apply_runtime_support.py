"""Shared runtime-support helpers for Finland replay/apply flows.

These helpers are reused by the executor, grafter compatibility surfaces, and
tests, but they are not themselves dispatch logic. Pulling them out of
``apply.py`` lets the replay kernel shrink while keeping the public helper
surface stable.
"""

import datetime as dt
import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace as dc_replace
from enum import StrEnum
from functools import lru_cache
from typing import TYPE_CHECKING, Literal, cast

from lawvm.core.canonical_intent import Move
from lawvm.core.recovery_kind import RecoveryKind
from lawvm.core.ir import IRNode, LegalAddress, OperationSource
from lawvm.core.ir_helpers import _kind_str, irnode_to_text
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core import tree_ops as _tops
from lawvm.core.tree_ops import LabelIndex, Path, default_label_sort_key, normalized_label_key

from lawvm.core.payload_surface import TargetUnitKind
from lawvm.core.phase_result import Finding
from lawvm.finland.apply_ir_ops import _build_repeal_placeholder_from_label_ir
from lawvm.finland.apply_ir_ops import _relabel_subsection_ir
from lawvm.finland.apply_ir_ops import _shift_lettered_item_labels_after_repeal
from lawvm.finland.apply_payload_ops import _find_amend_paragraph
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.scoped_section_resolver import (
    path_matches_part_scope,
    section_candidate_paths,
)
from lawvm.finland.labels import leaf_label_identity_key
from lawvm.finland.scope import (
    SourceDescendantScopeDisposition,
    SourceDescendantScopeResult,
    _unique_section_chapter,
    _source_descendant_scope_text_hash,
    infer_letter_suffix_section_chapter_from_stem_host,
    normalize_section_host_address,
    source_descendant_scope_result_is_well_formed,
)
from lawvm.finland.op_provenance import RecognizerId, has_recognizer
from lawvm.finland.ops import (
    AmendmentOp,
    PostRepealItemShiftEffect,
    ResolvedOp,
    ResolvedTargetScopeView,
    temporary_signal_for_op,
)
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.standalone_targets import StandaloneSectionTargetsInput
from lawvm.finland.source_normalize import normalize_source_ir
from lawvm.finland.source_normalization_kinds import HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR
from lawvm.finland.source_pathology import (
    build_container_replace_target_absent_pathology,
    build_descendant_scope_authority_unavailable_pathology,
    build_destructive_shape_loss_risk_pathology,
    build_snapshot_child_origin_unresolved_pathology,
    build_unresolved_descendant_scope_cue_pathology,
)

FI_CONTAINER_CHILD_SNAPSHOT_OWNED_BY_RENUMBER_RULE_ID = (
    "fi.container_child_snapshot.omission_shell_owned_by_renumber"
)
_CONTAINER_SNAPSHOT_AMBIGUOUS_RULE_ID = "container_snapshot_target_ambiguous"
_CONTAINER_SNAPSHOT_PART_MISMATCH_RULE_ID = "container_snapshot_part_mismatch"


@dataclass(frozen=True, slots=True)
class _ContainerSnapshotBinding:
    """One chapter or part snapshot target, or a refusal to take the first hit."""

    binding_status: Literal["unique", "ambiguous", "part_mismatch", "missing"]
    path: Path | None = None


if TYPE_CHECKING:
    from lawvm.core.compile_result import SourcePathology
    from lawvm.finland.migration_ledger import MigrationLedger
    from lawvm.finland.statute import ReplayState
    from lawvm.finland.payload_normalize import SubsectionSlotMap

@dataclass(frozen=True, slots=True)
class _PendingSubsectionSnapshotPayload:
    target_norm: str
    payload: IRNode
    is_insert_action: bool
    has_item_target: bool
    item_norm: str
    target_already_rebased: bool


@dataclass(frozen=True, slots=True)
class _UnresolvedSnapshotChildCandidate:
    target_path: Path
    child_payload: IRNode
    snapshot: _LegalOperation | None
    prior_owner: _LegalOperation | None
    candidate_count: int = 1


@dataclass(frozen=True, slots=True)
class _ExpiredSubsectionOwner:
    payload: IRNode
    operation: _LegalOperation


class ExactExpiredSubsectionSlotStatus(StrEnum):
    """Typed outcome of the exact terminal-slot history proof."""

    PROVED = "proved"
    HISTORY_UNAVAILABLE = "history_unavailable"
    INCOMING_TEMPORARY = "incoming_temporary"
    INCOMING_EFFECTIVE_MISSING = "incoming_effective_missing"
    LIVE_SLOT_MISMATCH = "live_slot_mismatch"
    OWNER_ABSENT = "owner_absent"
    OWNER_AMBIGUOUS = "owner_ambiguous"
    OWNER_SOURCE_MISSING = "owner_source_missing"
    OWNER_SOURCE_STATUTE_MISSING = "owner_source_statute_missing"
    OWNER_EFFECTIVE_MISSING = "owner_effective_missing"
    OWNER_ACTION_UNSUPPORTED = "owner_action_unsupported"
    OWNER_NONEXPIRING = "owner_nonexpiring"
    OWNER_NOT_EXPIRED = "owner_not_expired"
    OWNER_PAYLOAD_MISSING = "owner_payload_missing"
    OWNER_PAYLOAD_MISMATCH = "owner_payload_mismatch"


@dataclass(frozen=True, slots=True)
class ExactExpiredSubsectionSlotProof:
    """Proof that one occupied subsection destination is an expired exact slot."""

    target_path: Path
    owner_op_id: str
    owner_source_statute: str
    owner_effective: str
    owner_expires: str
    incoming_effective: str
    owner_payload_hash: str


@dataclass(frozen=True, slots=True)
class ExactExpiredSubsectionSlotAssessment:
    """Total preflight result; a denial never disappears as a bare ``False``."""

    assessment_status: ExactExpiredSubsectionSlotStatus
    proof: ExactExpiredSubsectionSlotProof | None = None

    def __post_init__(self) -> None:
        if (
            self.assessment_status
            is ExactExpiredSubsectionSlotStatus.PROVED
        ) != (
            self.proof is not None
        ):
            raise ValueError(
                "exact expired-subsection assessment proof/status mismatch"
            )


@dataclass(frozen=True, slots=True)
class _ExpiredSubsectionConsumer:
    target_norm: str
    owner: _ExpiredSubsectionOwner
    consumer_op_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _PriorPermanentSectionSnapshotResolution:
    payload: IRNode | None
    unresolved_snapshot: _LegalOperation | None = None


@dataclass(frozen=True, slots=True)
class _ContainerChildSnapshotAuthority:
    """Typed authority decision for one container-derived section candidate."""

    pathology_code: str
    owner_op_ids: tuple[str, ...]


def _snapshot_child_evidence_hash(node: IRNode | None) -> str:
    """Hash the complete IR witness, including ownership/lifecycle attributes."""

    digest = hashlib.sha256()

    def _feed_bytes(encoded: bytes) -> None:
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)

    def _feed(value: str) -> None:
        _feed_bytes(value.encode("utf-8"))

    def _canonical_attr_bytes(value: object) -> bytes:
        if value is None:
            return b"n"
        if isinstance(value, bool):
            return b"b1" if value else b"b0"
        if isinstance(value, str):
            encoded = value.encode("utf-8")
            return b"s" + len(encoded).to_bytes(8, "big") + encoded
        if isinstance(value, int):
            encoded = str(value).encode("ascii")
            return b"i" + len(encoded).to_bytes(8, "big") + encoded
        if isinstance(value, float):
            encoded = value.hex().encode("ascii")
            return b"f" + len(encoded).to_bytes(8, "big") + encoded
        if isinstance(value, bytes):
            return b"y" + len(value).to_bytes(8, "big") + value
        if isinstance(value, tuple):
            parts = [_canonical_attr_bytes(item) for item in value]
            return b"t" + b"".join(
                len(part).to_bytes(8, "big") + part for part in parts
            )
        if isinstance(value, list):
            parts = [_canonical_attr_bytes(item) for item in value]
            return b"l" + b"".join(
                len(part).to_bytes(8, "big") + part for part in parts
            )
        if isinstance(value, (set, frozenset)):
            parts = sorted(_canonical_attr_bytes(item) for item in value)
            return b"e" + b"".join(
                len(part).to_bytes(8, "big") + part for part in parts
            )
        if isinstance(value, Mapping):
            parts: list[bytes] = []
            for key, item in value.items():
                if not isinstance(key, str):
                    raise TypeError(
                        "FI_SNAPSHOT_CHILD_EVIDENCE_ATTR_KEY_UNSUPPORTED: "
                        f"expected str, got {type(key).__name__}"
                    )
                key_bytes = _canonical_attr_bytes(key)
                value_bytes = _canonical_attr_bytes(item)
                parts.append(
                    len(key_bytes).to_bytes(8, "big")
                    + key_bytes
                    + len(value_bytes).to_bytes(8, "big")
                    + value_bytes
                )
            return b"m" + b"".join(sorted(parts))
        raise TypeError(
            "FI_SNAPSHOT_CHILD_EVIDENCE_ATTR_UNSUPPORTED: "
            f"{type(value).__name__}"
        )

    def _visit(current: IRNode | None) -> None:
        if current is None:
            _feed("<none>")
            return
        _feed(current.kind.value)
        _feed(current.label or "")
        _feed(current.text or "")
        _feed(str(len(current.attrs)))
        for key, value in sorted(current.attrs.items()):
            _feed(key)
            _feed_bytes(_canonical_attr_bytes(value))
        _feed(str(len(current.children)))
        for child in current.children:
            _visit(child)

    _visit(node)
    return digest.hexdigest()


def _record_unresolved_snapshot_child_candidate(
    candidates: dict[
        tuple[Path, str, str, str],
        _UnresolvedSnapshotChildCandidate,
    ],
    *,
    target_path: Path,
    child_payload: IRNode,
    snapshot: _LegalOperation | None,
    prior_owner: _LegalOperation | None,
) -> None:
    """Count equal intrinsic child candidates within one production traversal."""

    key = (
        tuple(target_path),
        child_payload.kind.value,
        child_payload.label or "",
        _snapshot_child_evidence_hash(child_payload),
    )
    existing = candidates.get(key)
    if existing is None:
        candidates[key] = _UnresolvedSnapshotChildCandidate(
            target_path=tuple(target_path),
            child_payload=child_payload,
            snapshot=snapshot,
            prior_owner=prior_owner,
        )
        return
    candidates[key] = dc_replace(
        existing,
        candidate_count=existing.candidate_count + 1,
    )


@dataclass(frozen=True, slots=True)
class SectionSnapshotIdentity:
    part: str
    chapter: str
    section: str


@dataclass(frozen=True, slots=True)
class _SectionSnapshotIndex:
    by_identity: dict[SectionSnapshotIdentity, list[int]]
    indexed_len: int


@dataclass(frozen=True, slots=True)
class _TimelineExactTargetIndex:
    earliest_effective_by_path: dict[Path, str]
    indexed_len: int


@dataclass(frozen=True, slots=True)
class _TimelineLatestTargetOpIndex:
    latest_by_path: dict[Path, _LegalOperation]
    indexed_len: int
    # Latest subsection payload whose own source does not expire. A later
    # expiring op updates ``latest_by_path`` and must not replace this.
    latest_non_expiring_subsection_payload_by_path: dict[Path, IRNode]
    # Latest non-repeal direct child of each container, once per history prefix.
    # Value is (history index, path). Repeals do not occupy or erase a label.
    container_direct_children: dict[tuple[Path, str], dict[str, tuple[int, Path]]]


@dataclass(frozen=True, slots=True)
class _TimelineTargetOpsByPathIndex:
    ops_by_path: dict[Path, list[tuple[int, _LegalOperation]]]
    result_cache: dict[tuple[Path, int, str], bool]
    indexed_len: int


@dataclass(frozen=True, slots=True)
class _TimelinePayloadTargetIndex:
    earliest_effective_by_path: dict[Path, str]
    indexed_len: int


@dataclass(frozen=True, slots=True)
class _ParagraphLabelEvent:
    effective: str
    action: StructuralAction
    label: str


@dataclass(frozen=True, slots=True)
class _PriorParagraphLabelIndex:
    events_by_parent_path: dict[Path, list[_ParagraphLabelEvent]]
    indexed_len: int


_PROVISION_INDEXED_KINDS = frozenset({"part", "chapter", "section"})


@lru_cache(maxsize=512)
def _paragraph_label_prefix_re(label: str) -> re.Pattern[str]:
    """Compile a paragraph label prefix stripper for one source label."""

    return re.compile(rf"^\s*{re.escape(label)}\s*[\).]\s*")


def _normalize_snapshot_item_label(label: str | None) -> str:
    """Normalize FI item labels without Roman-to-Arabic conversion.

    Finnish ``kohta`` labels can be plain letters (for example ``i kohta``).
    Generic numeric-token normalization would interpret those as Roman numerals
    and silently retarget ``i`` to ``1``.
    """
    return normalized_label_key(label or "")


def _has_exact_post_repeal_item_shift(rop: ResolvedOp) -> bool:
    """Return whether this exact repeal op owns the typed item-shift effect."""

    return _is_exact_post_repeal_item_shift_authority(
        action=rop.resolved_action_type,
        target_unit_kind=rop.target_unit_kind,
        target_subsection=rop.resolved_target_subsection_label,
        target_item=rop.resolved_target_item_label,
        target_subitem=rop.resolved_target_subitem_label,
        target_special=rop.resolved_target_special,
        shift_label=rop.resolved_post_repeal_item_shift_label,
        shift_effect=rop.resolved_post_repeal_item_shift_effect,
    )


def _is_exact_post_repeal_item_shift_authority(
    *,
    action: str,
    target_unit_kind: TargetUnitKind,
    target_subsection: int | str | None,
    target_item: str | None,
    target_subitem: str | None,
    target_special: str | None,
    shift_label: str | None,
    shift_effect: PostRepealItemShiftEffect | None,
) -> bool:
    """Authorize the parser-owned FI item shift at every replay consumer."""

    if (
        action != "REPEAL"
        or target_unit_kind != "section"
        or target_subsection is None
        or target_subitem is not None
        or target_special is not None
        or shift_effect is None
    ):
        return False
    shift_value = shift_label
    item_value = target_item
    if type(shift_value) is not str or type(item_value) is not str:
        return False
    shift_label = shift_value.strip()
    item_label = item_value.strip()
    return bool(
        shift_label
        and item_label
        and normalized_label_key(item_label) == normalized_label_key(shift_label)
        and normalized_label_key(item_label)
        == normalized_label_key(shift_effect.target_items[0])
    )


class DescendantScopeCarrierFailure(StrEnum):
    """Exact reason a lowering-owned descendant-scope carrier was rejected."""

    MISSING = "scope_carrier_missing"
    MALFORMED = "scope_carrier_malformed"
    TARGET_MISMATCH = "scope_carrier_target_mismatch"
    SOURCE_STATUTE_MISMATCH = "scope_carrier_source_statute_mismatch"
    SOURCE_TEXT_MISMATCH = "scope_carrier_source_text_mismatch"


@dataclass(frozen=True, slots=True)
class DescendantScopeCarrierValidation:
    """Apply-side integrity result; it validates identity, never source meaning."""

    result: SourceDescendantScopeResult | None
    failure: DescendantScopeCarrierFailure | None

    def __post_init__(self) -> None:
        if (self.result is None) == (self.failure is None):
            raise ValueError("descendant-scope validation must carry exactly one outcome")


def _validate_section_source_descendant_scope(
    rop: "ResolvedOp", target_norm: str
) -> DescendantScopeCarrierValidation:
    """Return the exact source/target-bound scope fact, never re-parsed meaning."""
    if _norm_num_token(rop.target_norm) != _norm_num_token(target_norm):
        return DescendantScopeCarrierValidation(
            result=None,
            failure=DescendantScopeCarrierFailure.TARGET_MISMATCH,
        )
    result = rop._source_descendant_scope_result
    if result is None:
        return DescendantScopeCarrierValidation(
            result=None,
            failure=DescendantScopeCarrierFailure.MISSING,
        )
    if type(result) is not SourceDescendantScopeResult:
        return DescendantScopeCarrierValidation(
            result=None,
            failure=DescendantScopeCarrierFailure.MALFORMED,
        )
    if not source_descendant_scope_result_is_well_formed(result):
        return DescendantScopeCarrierValidation(
            result=None,
            failure=DescendantScopeCarrierFailure.MALFORMED,
        )
    source = rop.resolved_op_source
    source_statute = source.statute_id if source is not None else ""
    source_text = source.raw_text if source is not None else ""
    target_host = normalize_section_host_address(rop.resolved_target_address)
    if target_host is None or result.target_address != target_host:
        return DescendantScopeCarrierValidation(
            result=None,
            failure=DescendantScopeCarrierFailure.TARGET_MISMATCH,
        )
    if result.source_statute != source_statute:
        return DescendantScopeCarrierValidation(
            result=None,
            failure=DescendantScopeCarrierFailure.SOURCE_STATUTE_MISMATCH,
        )
    if result.source_text_hash != _source_descendant_scope_text_hash(source_text):
        return DescendantScopeCarrierValidation(
            result=None,
            failure=DescendantScopeCarrierFailure.SOURCE_TEXT_MISMATCH,
        )
    return DescendantScopeCarrierValidation(result=result, failure=None)


def _legacy_target_section_for_scope(scope: "ResolvedTargetScopeView", unit_kind: TargetUnitKind) -> str:
    if unit_kind == "part":
        return str(scope.target_part or scope.target_norm)
    return scope.target_norm


def _legacy_target_special_for_scope(
    scope: "ResolvedTargetScopeView",
    effective_target_special: str | None,
) -> str | None:
    if scope.target_special == "otsikko":
        return effective_target_special
    return scope.target_special or effective_target_special


def _container_kind_for_name(kind_name: str) -> IRNodeKind | None:
    if kind_name == "section":
        return IRNodeKind.SECTION
    if kind_name == "chapter":
        return IRNodeKind.CHAPTER
    if kind_name == "part":
        return IRNodeKind.PART
    return None


def _unique_substantive_section_path(
    state: "ReplayState",
    target_norm: str,
) -> Path | None:
    label_norm = normalized_label_key(target_norm)
    matches = [_tops._as_path(path) for path in (state.provision_index[("section", label_norm)] if ("section", label_norm) in state.provision_index else [])]
    if len(matches) < 2:
        return None

    substantive_paths: list[Path] = []
    for path in matches:
        node = _tops.resolve(state.ir, path)
        if node is None:
            continue
        if node.attrs.get("lawvm_repeal_placeholder") == "1":
            continue
        substantive_paths.append(path)
    if len(substantive_paths) != 1:
        return None
    return substantive_paths[0]


def _prefer_unique_substantive_section_path_over_placeholder(
    state: "ReplayState",
    *,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
    raw_path: Path | None,
) -> Path | None:
    """Prefer the lone live substantive same-label section over a tombstone slot.

    This is intentionally narrow: only unscoped section lookup/hints may be
    redirected, and only when the complete-walk binder yields either the
    repeal placeholder or no path at all because the placeholder shares its
    normalized label with exactly one substantive section.  More than one
    substantive section remains ambiguous and is never selected here.
    """
    if target_chapter or target_part:
        return raw_path
    if raw_path is None:
        return _unique_substantive_section_path(state, target_norm)
    raw_node = _tops.resolve(state.ir, raw_path)
    if raw_node is None or raw_node.attrs.get("lawvm_repeal_placeholder") != "1":
        return raw_path
    substantive_path = _unique_substantive_section_path(state, target_norm)
    if substantive_path is None:
        return raw_path
    return substantive_path


def _snapshot_op_source(
    group_rops: list[ResolvedOp],
    amendment_id: str,
    source_title: str,
    source_issue_date: dt.date | None,
    source_effective_date: dt.date | None,
) -> OperationSource:
    for rop in group_rops:
        source = rop.resolved_op_source
        if source is not None:
            enacted = source.enacted or (source_issue_date.isoformat() if source_issue_date else "")
            effective = source.effective or (source_effective_date.isoformat() if source_effective_date else enacted)
            if enacted != source.enacted or effective != source.effective:
                return OperationSource(
                    statute_id=source.statute_id,
                    title=source.title,
                    enacted=enacted,
                    effective=effective,
                    expires=source.expires,
                    expires_original=source.expires_original,
                    expiry_chain=source.expiry_chain,
                    raw_text=source.raw_text,
                    corrected_by=source.corrected_by,
                    commencement_source=source.commencement_source,
                    commencement_title=source.commencement_title,
                )
            return source
    return OperationSource(
        statute_id=amendment_id,
        title=source_title,
        enacted=source_issue_date.isoformat() if source_issue_date else "",
        effective=source_effective_date.isoformat()
        if source_effective_date
        else (source_issue_date.isoformat() if source_issue_date else ""),
    )


def _op_source_for_merge_base(op: AmendmentOp | ResolvedOp) -> OperationSource | None:
    if isinstance(op, ResolvedOp):
        return op.resolved_op_source
    lo = op.lo
    if lo is not None:
        return lo.source
    return None


def _base_provision_index_for_replay_history(
    replay_history_ops: list[_LegalOperation] | None,
    base_ir: IRNode | None,
) -> LabelIndex | None:
    if base_ir is None:
        return None
    if not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        return _tops.build_provision_label_index(base_ir, indexed_kinds=_PROVISION_INDEXED_KINDS)
    cache = cast(
        dict[int, tuple[IRNode, LabelIndex]] | None,
        replay_history_ops.base_provision_index_cache,
    )
    if cache is None:
        cache = {}
        replay_history_ops.base_provision_index_cache = cache
    key = id(base_ir)
    cached = cache.get(key)
    if cached is not None and cached[0] is base_ir:
        return cached[1]
    index = _tops.build_provision_label_index(base_ir, indexed_kinds=_PROVISION_INDEXED_KINDS)
    cache[key] = (base_ir, index)
    return index


def _base_target_exists_for_replay_history(
    replay_history_ops: list[_LegalOperation] | None,
    base_ir: IRNode | None,
    target_path: Path,
) -> bool:
    if base_ir is None:
        return False
    if not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        return _tops.resolve(base_ir, target_path) is not None
    cache = cast(
        dict[int, tuple[IRNode, dict[Path, bool]]] | None,
        replay_history_ops.base_target_exists_cache,
    )
    if cache is None:
        cache = {}
        replay_history_ops.base_target_exists_cache = cache
    key = id(base_ir)
    cached = cache.get(key)
    if cached is None or cached[0] is not base_ir:
        path_cache: dict[Path, bool] = {}
        cache[key] = (base_ir, path_cache)
    else:
        path_cache = cached[1]
    normalized_path = tuple(target_path)
    cached_exists = path_cache.get(normalized_path)
    if cached_exists is not None:
        return cached_exists
    exists = _tops.resolve(base_ir, normalized_path) is not None
    path_cache[normalized_path] = exists
    return exists


def _base_node_cache_for_replay_history(
    replay_history_ops: list[_LegalOperation] | None,
    base_ir: IRNode | None,
    cache_attr: str,
) -> dict[Path, IRNode | None] | None:
    if base_ir is None or not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        return None
    cache = cast(
        dict[int, tuple[IRNode, dict[Path, IRNode | None]]] | None,
        getattr(replay_history_ops, cache_attr),
    )
    if cache is None:
        cache = {}
        setattr(replay_history_ops, cache_attr, cache)
    key = id(base_ir)
    cached = cache.get(key)
    if cached is None or cached[0] is not base_ir:
        path_cache: dict[Path, IRNode | None] = {}
        cache[key] = (base_ir, path_cache)
        return path_cache
    return cached[1]


def _section_node_from_base_ir(
    base_ir: IRNode | None,
    section_path: Path,
    section_node_cache: dict[Path, IRNode | None] | None = None,
    base_provision_index: LabelIndex | None = None,
) -> IRNode | None:
    if base_ir is None:
        return None
    normalized_path = tuple(section_path)
    if section_node_cache is not None and normalized_path in section_node_cache:
        return section_node_cache[normalized_path]
    section_node = _tops.resolve(base_ir, section_path)
    if section_node is not None and section_node.kind is IRNodeKind.SECTION:
        if section_node_cache is not None:
            section_node_cache[normalized_path] = section_node
        return section_node
    labels = {kind: label for kind, label in section_path}
    section_label = labels.get("section")
    if not section_label:
        if section_node_cache is not None:
            section_node_cache[normalized_path] = None
        return None
    # Exact miss: same part and chapter constraints as find_scoped_section_path.
    # Return the node only when exactly one candidate remains. Cache that node
    # under the path that resolved, never under the caller's failed path.
    candidates = section_candidate_paths(
        base_ir,
        target_section=section_label,
        target_chapter=labels.get("chapter"),
        target_part=labels.get("part"),
        provision_index=base_provision_index,
    )
    if len(candidates) != 1:
        if section_node_cache is not None:
            section_node_cache[normalized_path] = None
        return None
    resolved_path = tuple(candidates[0])
    section_node = _tops.resolve(base_ir, resolved_path)
    if section_node is None or section_node.kind is not IRNodeKind.SECTION:
        if section_node_cache is not None:
            section_node_cache[normalized_path] = None
        return None
    if section_node_cache is not None:
        section_node_cache[resolved_path] = section_node
    return section_node


def _subsection_node_from_base_ir(
    base_ir: IRNode | None,
    subsection_path: Path,
    subsection_node_cache: dict[Path, IRNode | None] | None = None,
    section_node_cache: dict[Path, IRNode | None] | None = None,
    base_provision_index: LabelIndex | None = None,
) -> IRNode | None:
    if base_ir is None or not subsection_path or subsection_path[-1][0] != "subsection":
        return None
    normalized_path = tuple(subsection_path)
    if subsection_node_cache is not None and normalized_path in subsection_node_cache:
        return subsection_node_cache[normalized_path]
    subsection_label = subsection_path[-1][1]
    section_path = tuple(part for part in subsection_path[:-1] if part[0] != "subsection")
    section_node = _section_node_from_base_ir(
        base_ir,
        section_path,
        section_node_cache,
        base_provision_index,
    )
    if section_node is None:
        if subsection_node_cache is not None:
            subsection_node_cache[normalized_path] = None
        return None
    subsection_norm = _norm_num_token(subsection_label)
    for child in section_node.children:
        if child.kind is IRNodeKind.SUBSECTION and child.label:
            if _norm_num_token(child.label) == subsection_norm:
                if subsection_node_cache is not None:
                    subsection_node_cache[normalized_path] = child
                return child
    if subsection_node_cache is not None:
        subsection_node_cache[normalized_path] = None
    return None


def _prior_paragraph_labels_for_subsection_paths(
    *,
    child_paths: set[Path],
    replay_history_ops: list[_LegalOperation],
    base_ir: IRNode | None,
    before_effective: str,
    subsection_node_cache: dict[Path, IRNode | None] | None = None,
    section_node_cache: dict[Path, IRNode | None] | None = None,
    base_provision_index: LabelIndex | None = None,
) -> dict[Path, set[str]]:
    labels_by_path: dict[Path, set[str]] = {tuple(path): set() for path in child_paths}
    if not labels_by_path:
        return labels_by_path

    for child_path, labels in labels_by_path.items():
        base_child = _subsection_node_from_base_ir(
            base_ir,
            child_path,
            subsection_node_cache,
            section_node_cache,
            base_provision_index,
        )
        if base_child is None:
            continue
        labels.update(
            _normalize_snapshot_item_label(grandchild.label)
            for grandchild in base_child.children
            if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label
        )

    if isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        cur_len = len(replay_history_ops)
        index = cast(_PriorParagraphLabelIndex | None, replay_history_ops.prior_paragraph_label_index)
        if index is None or index.indexed_len > cur_len:
            events_by_parent_path: dict[Path, list[_ParagraphLabelEvent]] = {}
            start = 0
        else:
            events_by_parent_path = index.events_by_parent_path
            start = index.indexed_len
        if start < cur_len:
            _add_prior_paragraph_label_events_to_index(
                events_by_parent_path,
                replay_history_ops,
                start=start,
                stop=cur_len,
            )
            replay_history_ops.prior_paragraph_label_index = _PriorParagraphLabelIndex(
                events_by_parent_path=events_by_parent_path,
                indexed_len=cur_len,
            )
        for child_path, labels in labels_by_path.items():
            for event in (events_by_parent_path[child_path] if child_path in events_by_parent_path else ()):
                if before_effective and event.effective and event.effective > before_effective:
                    continue
                if event.action is StructuralAction.REPEAL:
                    labels.discard(event.label)
                else:
                    labels.add(event.label)
        return labels_by_path

    for prior in replay_history_ops:
        if prior.target.special is not None or not prior.target.path:
            continue
        if prior.source is not None:
            prior_effective = prior.source.effective or prior.source.enacted or ""
            if before_effective and prior_effective and prior_effective > before_effective:
                continue
        prior_path = tuple(prior.target.path)
        labels = labels_by_path.get(prior_path)
        if labels is not None and prior.payload is not None:
            if prior.payload.kind is IRNodeKind.SUBSECTION:
                labels.update(
                    _normalize_snapshot_item_label(grandchild.label)
                    for grandchild in prior.payload.children
                    if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label
                )
            continue
        if len(prior_path) < 1 or prior_path[-1][0] != "paragraph":
            continue
        parent_path = prior_path[:-1]
        labels = labels_by_path.get(parent_path)
        if labels is None:
            continue
        paragraph_label = _normalize_snapshot_item_label(prior_path[-1][1])
        if not paragraph_label:
            continue
        if prior.action is StructuralAction.REPEAL:
            labels.discard(paragraph_label)
        else:
            labels.add(paragraph_label)
    return labels_by_path


def _add_prior_paragraph_label_events_to_index(
    events_by_parent_path: dict[Path, list[_ParagraphLabelEvent]],
    replay_history_ops: list[_LegalOperation],
    *,
    start: int,
    stop: int,
) -> None:
    for i in range(start, stop):
        prior = replay_history_ops[i]
        if prior.target.special is not None or not prior.target.path:
            continue
        prior_effective = ""
        if prior.source is not None:
            prior_effective = prior.source.effective or prior.source.enacted or ""
        prior_path = tuple(prior.target.path)
        if prior_path[-1][0] == "paragraph":
            paragraph_label = _normalize_snapshot_item_label(prior_path[-1][1])
            if not paragraph_label:
                continue
            events_by_parent_path.setdefault(prior_path[:-1], []).append(
                _ParagraphLabelEvent(
                    effective=prior_effective,
                    action=prior.action,
                    label=paragraph_label,
                )
            )
            continue
        if prior.payload is not None and prior.payload.kind is IRNodeKind.SUBSECTION:
            parent_events = events_by_parent_path.setdefault(prior_path, [])
            parent_events.extend(
                _ParagraphLabelEvent(
                    effective=prior_effective,
                    action=StructuralAction.REPLACE,
                    label=_normalize_snapshot_item_label(grandchild.label),
                )
                for grandchild in prior.payload.children
                if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label
            )
            continue


@lru_cache(maxsize=8192)
def _section_snapshot_identity(path: Path) -> SectionSnapshotIdentity:
    labels = {kind: label for kind, label in path}
    return SectionSnapshotIdentity(
        part=_norm_num_token(labels.get("part") or ""),
        chapter=_norm_num_token(labels.get("chapter") or ""),
        section=_norm_num_token(labels.get("section") or ""),
    )


def _snapshot_section_los_for_identity(
    replay_history_ops: list[_LegalOperation] | None,
    target_identity: SectionSnapshotIdentity,
) -> list[_LegalOperation]:
    """Return all snapshot_section_ LOs matching *target_identity*, in order.

    This replaces repeated reverse linear scans of replay_history_ops with
    a single indexed pass.  The result is cached on the list object itself
    so that multiple lookups for different identities reuse the same index.
    """
    if replay_history_ops is None:
        return []

    if not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        idx: dict[SectionSnapshotIdentity, list[int]] = {}
        _add_section_snapshots_to_index(idx, replay_history_ops, start=0, stop=len(replay_history_ops))
        indices = idx.get(target_identity)
        if not indices:
            return []
        return [replay_history_ops[i] for i in indices]

    cur_len = len(replay_history_ops)
    index = cast(_SectionSnapshotIndex | None, replay_history_ops.snapshot_index)
    if index is None or index.indexed_len > cur_len:
        idx = {}
        start = 0
    else:
        idx = index.by_identity
        start = index.indexed_len
    if start < cur_len:
        _add_section_snapshots_to_index(idx, replay_history_ops, start=start, stop=cur_len)
        replay_history_ops.snapshot_index = _SectionSnapshotIndex(
            by_identity=idx,
            indexed_len=cur_len,
        )
    indices = idx.get(target_identity)
    if not indices:
        return []
    return [replay_history_ops[i] for i in indices]


def _add_section_snapshots_to_index(
    idx: dict[SectionSnapshotIdentity, list[int]],
    replay_history_ops: list[_LegalOperation],
    *,
    start: int,
    stop: int,
) -> None:
    for i in range(start, stop):
        lo = replay_history_ops[i]
        if not _is_committed_exact_whole_section_history_row(lo):
            continue
        ident = _section_snapshot_identity(lo.target.path)
        idx.setdefault(ident, []).append(i)


def _is_committed_exact_whole_section_history_row(
    operation: _LegalOperation,
) -> bool:
    """Recognize a typed exact section-state row without ID conventions."""

    target = operation.target
    payload = operation.payload
    source = operation.source
    if (
        operation.action
        not in {StructuralAction.INSERT, StructuralAction.REPLACE}
        or target.special is not None
        or target.root is not None
        or target.ordinals
        or not target.path
        or target.path[-1][0] != "section"
        or payload is None
        or payload.kind is not IRNodeKind.SECTION
        or not _has_valid_committed_history_source(source)
    ):
        return False
    if (
        payload.label is None
        or normalized_label_key(payload.label)
        != normalized_label_key(target.path[-1][1])
    ):
        return False
    return True


def _has_valid_committed_history_source(
    source: OperationSource | None,
) -> bool:
    if source is None or not source.statute_id or not source.effective:
        return False
    try:
        dt.date.fromisoformat(source.effective)
    except ValueError:
        return False
    return True


def _is_committed_exact_subsection_history_row(
    operation: _LegalOperation,
) -> bool:
    """Recognize a typed exact subsection-state row without ID conventions."""

    target = operation.target
    payload = operation.payload
    source = operation.source
    return bool(
        operation.action
        in {StructuralAction.INSERT, StructuralAction.REPLACE}
        and target.special is None
        and target.root is None
        and not target.ordinals
        and target.path
        and target.path[-1][0] == "subsection"
        and payload is not None
        and payload.kind is IRNodeKind.SUBSECTION
        and payload.label is not None
        and normalized_label_key(payload.label)
        == normalized_label_key(target.path[-1][1])
        and _has_valid_committed_history_source(source)
    )


def _prior_non_temporary_section_snapshot_payload(
    *,
    section_path: Path,
    replay_history_ops: list[_LegalOperation] | None,
    current_effective: str,
    base_ir: IRNode | None,
    section_node_cache: dict[Path, IRNode | None] | None = None,
) -> _PriorPermanentSectionSnapshotResolution:
    """Resolve the permanent payload before an expired temporary snapshot."""
    if replay_history_ops is None or not current_effective:
        return _PriorPermanentSectionSnapshotResolution(payload=None)

    target_identity = _section_snapshot_identity(section_path)
    matches = _snapshot_section_los_for_identity(replay_history_ops, target_identity)
    if not matches:
        return _PriorPermanentSectionSnapshotResolution(payload=None)

    latest_snapshot = matches[-1]

    if latest_snapshot.source is None:
        return _PriorPermanentSectionSnapshotResolution(
            payload=None,
            unresolved_snapshot=latest_snapshot,
        )
    latest_expires = latest_snapshot.source.expires or ""
    if not latest_expires or current_effective < latest_expires:
        return _PriorPermanentSectionSnapshotResolution(payload=None)

    # Walk backwards from second-to-last looking for a non-temporary snapshot
    for lo in reversed(matches[:-1]):
        if lo.source is None:
            return _PriorPermanentSectionSnapshotResolution(
                payload=None,
                unresolved_snapshot=lo,
            )
        if not lo.source.expires:
            return _PriorPermanentSectionSnapshotResolution(payload=lo.payload)

    return _PriorPermanentSectionSnapshotResolution(
        payload=_section_node_from_base_ir(
            base_ir,
            section_path,
            section_node_cache,
        )
    )


def _latest_section_snapshot_payload(
    *,
    section_path: Path,
    replay_history_ops: list[_LegalOperation] | None,
) -> _LegalOperation | None:
    if replay_history_ops is None:
        return None
    target_identity = _section_snapshot_identity(section_path)
    matches = _snapshot_section_los_for_identity(replay_history_ops, target_identity)
    return matches[-1] if matches else None


def _previous_section_snapshot_payload(
    *,
    section_path: Path,
    replay_history_ops: list[_LegalOperation] | None,
) -> _LegalOperation | None:
    if replay_history_ops is None:
        return None
    target_identity = _section_snapshot_identity(section_path)
    matches = _snapshot_section_los_for_identity(replay_history_ops, target_identity)
    return matches[-2] if len(matches) >= 2 else None


def _expired_temporary_section_merge_base(
    *,
    op: AmendmentOp | ResolvedOp,
    section_path: Path,
    replay_history_ops: list[_LegalOperation] | None,
    base_ir: IRNode | None,
    current_live_section: IRNode | None = None,
    source_pathologies_out: list["SourcePathology"] | None = None,
) -> IRNode | None:
    """Return a safer structural merge base for expired temporary section state.

    Finland replay folds a single mutable tree through the amendment chain.
    When the latest snapshot for a section is temporary but already expired by
    the current permanent op's effective date, sparse merges must not build on
    that contaminated live section. In that case we fall back to the latest
    earlier non-temporary snapshot for the same section, or to the base statute
    section if no permanent snapshot exists yet.
    """
    if replay_history_ops is None or temporary_signal_for_op(op):
        return None
    source = _op_source_for_merge_base(op)
    current_effective = (
        (source.effective if source is not None else "") or (source.enacted if source is not None else "") or ""
    )

    def _prior_payload() -> IRNode | None:
        resolution = _prior_non_temporary_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=replay_history_ops,
            current_effective=current_effective,
            base_ir=base_ir,
        )
        if resolution.unresolved_snapshot is not None:
            op_id = op.op.op_id if isinstance(op, ResolvedOp) else op.op_id
            _append_snapshot_child_origin_unresolved_pathology(
                source_pathologies_out=source_pathologies_out,
                source_statute=source.statute_id if source is not None else "",
                target_path=section_path,
                snapshot=resolution.unresolved_snapshot,
                prior_owner=None,
                reason_code="prior_section_snapshot_source_missing",
                consumer_rule_id="fi.expired_temporary_section_merge_base.v1",
                consumer_op_ids=(op_id,) if op_id else (),
            )
        return resolution.payload

    latest_snapshot = _latest_section_snapshot_payload(
        section_path=section_path,
        replay_history_ops=replay_history_ops,
    )
    if latest_snapshot is not None and latest_snapshot.source is not None:
        latest_expires = latest_snapshot.source.expires or ""
        if latest_expires and current_effective >= latest_expires:
            if current_live_section is not None and latest_snapshot.payload != current_live_section:
                return current_live_section
            return _prior_payload()
        if current_live_section is not None and latest_snapshot.payload != current_live_section:
            previous_snapshot = _previous_section_snapshot_payload(
                section_path=section_path,
                replay_history_ops=replay_history_ops,
            )
            if previous_snapshot is not None and previous_snapshot.source is not None:
                if previous_snapshot.source.expires:
                    # Only rebase to the latest permanent snapshot when the live
                    # section IS the expired-temp state.  If current_live has
                    # diverged beyond previous_snapshot.payload it was legitimately
                    # modified by current-wave ops in the same amendment group and
                    # must not be overwritten.
                    if current_live_section == previous_snapshot.payload:
                        return latest_snapshot.payload
    return _prior_payload()


def _expired_temporary_section_merge_base_rebase_info(
    *,
    op: AmendmentOp | ResolvedOp,
    section_path: Path,
    replay_history_ops: list[_LegalOperation] | None,
    current_live_section: IRNode | None = None,
) -> tuple[str | None, str | None]:
    """Classify whether the temporary merge-base fallback rebased to a safe live snapshot."""
    if replay_history_ops is None or temporary_signal_for_op(op):
        return None, None
    source = _op_source_for_merge_base(op)
    current_effective = (
        (source.effective if source is not None else "") or (source.enacted if source is not None else "") or ""
    )
    latest_snapshot = _latest_section_snapshot_payload(
        section_path=section_path,
        replay_history_ops=replay_history_ops,
    )
    if latest_snapshot is None or latest_snapshot.source is None:
        return None, None
    latest_expires = latest_snapshot.source.expires or ""
    if latest_expires and current_effective >= latest_expires:
        if current_live_section is not None and latest_snapshot.payload != current_live_section:
            return "expired_latest_snapshot_current_live_section", latest_expires
        return "expired_latest_snapshot_prior_non_temporary_snapshot", latest_expires
    if current_live_section is not None and latest_snapshot.payload != current_live_section:
        previous_snapshot = _previous_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=replay_history_ops,
        )
        if previous_snapshot is not None and previous_snapshot.source is not None:
            if previous_snapshot.source.expires:
                if current_live_section == previous_snapshot.payload:
                    return "temporary_previous_snapshot_latest_snapshot", latest_expires
    return None, None


def _expired_temporary_subsection_slot_can_be_consumed(
    *,
    op: AmendmentOp | ResolvedOp,
    section_path: Path,
    subsection_label: str,
    replay_history_ops: list[_LegalOperation] | None,
    source_pathologies_out: list["SourcePathology"] | None = None,
) -> bool:
    """Return whether a permanent INSERT may replace an expired temp slot.

    Ordinary permanent ``INSERT subsection:N`` shifts an existing live
    subsection:N upward.  The exception is a same-label slot whose latest
    replay-history owner is temporary and expired by this op's effective date.
    In that case the source-authorized operation occupies the expired slot
    rather than preserving the dead temporary text as subsection N+1.
    """
    if replay_history_ops is None or temporary_signal_for_op(op):
        return False
    source = _op_source_for_merge_base(op)
    current_effective = (
        (source.effective if source is not None else "") or (source.enacted if source is not None else "") or ""
    )
    if not current_effective:
        return False
    subsection_norm = _norm_num_token(subsection_label)
    consumer_op_ids = (
        op.op.op_id if isinstance(op, ResolvedOp) else op.op_id,
    )

    for history_index in range(len(replay_history_ops) - 1, -1, -1):
        lo = replay_history_ops[history_index]
        if lo.target.special is not None:
            continue
        if not lo.target.path or lo.target.path[-1][0] != "subsection":
            continue
        if _norm_num_token(lo.target.path[-1][1]) != subsection_norm:
            continue
        if _section_snapshot_identity(lo.target.path[:-1]) != _section_snapshot_identity(section_path):
            continue
        if lo.source is None:
            prior_owner = next(
                (
                    prior
                    for prior in reversed(replay_history_ops[:history_index])
                    if prior.target.special is None
                    and prior.target.path == lo.target.path
                ),
                None,
            )
            _append_snapshot_child_origin_unresolved_pathology(
                source_pathologies_out=source_pathologies_out,
                source_statute=source.statute_id if source is not None else "",
                target_path=lo.target.path,
                snapshot=lo,
                prior_owner=prior_owner,
                reason_code="snapshot_source_missing",
                consumer_rule_id="fi.expired_temporary_subsection_slot.v1",
                consumer_op_ids=consumer_op_ids,
            )
            return False
        lo_effective = lo.source.effective or lo.source.enacted or ""
        if lo_effective and lo_effective > current_effective:
            continue
        latest_expires = lo.source.expires or ""
        if not latest_expires:
            prior_owner = next(
                (
                    prior
                    for prior in reversed(replay_history_ops[:history_index])
                    if prior.target.special is None
                    and prior.target.path == lo.target.path
                    and prior.source is not None
                ),
                None,
            )
            if _is_committed_exact_subsection_history_row(lo):
                _append_snapshot_child_origin_unresolved_pathology(
                    source_pathologies_out=source_pathologies_out,
                    source_statute=source.statute_id if source is not None else "",
                    target_path=lo.target.path,
                    snapshot=lo,
                    prior_owner=prior_owner,
                    reason_code="nonexpiring_snapshot_origin_unproved",
                    consumer_rule_id="fi.expired_temporary_subsection_slot.v1",
                    consumer_op_ids=consumer_op_ids,
                )
            return False
        # Section identity and normalized subsection label were proved above.
        # The live IR path may include the structural hcontainer wrapper while
        # replay-history addresses deliberately omit it; raw tuple equality
        # would therefore reject the same exact legal slot.
        return current_effective >= latest_expires
    return False


def assess_exact_expired_temporary_subsection_slot(
    *,
    op: ResolvedOp,
    section_path: Path,
    subsection_label: str,
    live_destination: IRNode,
    replay_history_ops: list[_LegalOperation] | None,
) -> ExactExpiredSubsectionSlotAssessment:
    """Prove an occupied terminal relabel destination from typed replay history.

    This is deliberately narrower than the existing INSERT-slot policy above:
    the latest applicable exact descendant owner must carry an expiring source,
    its expiry must be at or before the incoming effective date, and its complete
    typed payload must equal the live destination node.  The caller may remove
    the destination only when the returned assessment carries a proof.
    """
    if replay_history_ops is None:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.HISTORY_UNAVAILABLE
        )
    if temporary_signal_for_op(op):
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.INCOMING_TEMPORARY
        )
    source = _op_source_for_merge_base(op)
    incoming_effective = (
        (source.effective if source is not None else "")
        or (source.enacted if source is not None else "")
        or ""
    )
    if not incoming_effective:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.INCOMING_EFFECTIVE_MISSING
        )
    subsection_norm = _norm_num_token(subsection_label)
    if (
        live_destination.kind is not IRNodeKind.SUBSECTION
        or _norm_num_token(live_destination.label or "") != subsection_norm
    ):
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.LIVE_SLOT_MISMATCH
        )

    applicable_owners: list[_LegalOperation] = []
    for lo in replay_history_ops:
        if lo.target.special is not None:
            continue
        if not lo.target.path or lo.target.path[-1][0] != "subsection":
            continue
        if _norm_num_token(lo.target.path[-1][1]) != subsection_norm:
            continue
        if (
            _section_snapshot_identity(lo.target.path[:-1])
            != _section_snapshot_identity(section_path)
        ):
            continue
        if lo.source is None:
            return ExactExpiredSubsectionSlotAssessment(
                ExactExpiredSubsectionSlotStatus.OWNER_SOURCE_MISSING
            )
        owner_effective = lo.source.effective or lo.source.enacted or ""
        if not owner_effective:
            return ExactExpiredSubsectionSlotAssessment(
                ExactExpiredSubsectionSlotStatus.OWNER_EFFECTIVE_MISSING
            )
        if owner_effective > incoming_effective:
            continue
        applicable_owners.append(lo)

    if not applicable_owners:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_ABSENT
        )
    latest_effective = max(
        (lo.source.effective or lo.source.enacted)
        for lo in applicable_owners
        if lo.source is not None
    )
    latest_owners = tuple(
        lo
        for lo in applicable_owners
        if (
            lo.source is not None
            and (lo.source.effective or lo.source.enacted)
            == latest_effective
        )
    )
    if len(latest_owners) != 1:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_AMBIGUOUS
        )
    lo = latest_owners[0]
    if lo.source is None:
        raise RuntimeError(
            "FI_EXACT_EXPIRED_SUBSECTION_OWNER_SOURCE_VALIDATION_LOST"
        )
    if not lo.source.statute_id:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_SOURCE_STATUTE_MISSING
        )
    if lo.action not in {
        StructuralAction.INSERT,
        StructuralAction.REPLACE,
    }:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_ACTION_UNSUPPORTED
        )
    owner_expires = lo.source.expires or ""
    if not owner_expires:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_NONEXPIRING
        )
    if incoming_effective < owner_expires:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_NOT_EXPIRED
        )
    if lo.payload is None:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_PAYLOAD_MISSING
        )
    if lo.payload != live_destination:
        return ExactExpiredSubsectionSlotAssessment(
            ExactExpiredSubsectionSlotStatus.OWNER_PAYLOAD_MISMATCH
        )
    return ExactExpiredSubsectionSlotAssessment(
        ExactExpiredSubsectionSlotStatus.PROVED,
        ExactExpiredSubsectionSlotProof(
            target_path=tuple(section_path)
            + (("subsection", subsection_norm),),
            owner_op_id=lo.op_id,
            owner_source_statute=lo.source.statute_id,
            owner_effective=latest_effective,
            owner_expires=owner_expires,
            incoming_effective=incoming_effective,
            owner_payload_hash=_snapshot_child_evidence_hash(lo.payload),
        ),
    )


def exact_expired_subsection_proof_matches_live_destination(
    proof: ExactExpiredSubsectionSlotProof,
    live_destination: IRNode,
) -> bool:
    """Validate that an execution-time destination is the preflight witness."""
    return (
        live_destination.kind is IRNodeKind.SUBSECTION
        and _snapshot_child_evidence_hash(live_destination)
        == proof.owner_payload_hash
    )


def _snapshot_path_tuple_for_dedup(value: object) -> tuple[object, ...]:
    """Return tuple-shaped pathology evidence for a conservative dedup key.

    This key is evidence-only.  A malformed or absent detail value returns an
    empty tuple, which can only retain an extra pathology; it never authorizes
    or suppresses a legal mutation.
    """

    return value if isinstance(value, tuple) else ()


def _append_snapshot_child_origin_unresolved_pathology(
    *,
    source_pathologies_out: list["SourcePathology"] | None,
    source_statute: str,
    target_path: Path,
    snapshot: _LegalOperation,
    prior_owner: _LegalOperation | None,
    child_payload: IRNode | None = None,
    reason_code: str,
    consumer_rule_id: str,
    consumer_op_ids: tuple[str, ...],
    candidate_count: int = 1,
) -> None:
    """Append one exact-witness unresolved-origin receipt per snapshot child."""

    if source_pathologies_out is None:
        return
    effective_child = child_payload or snapshot.payload
    effective_child_kind = (
        effective_child.kind.value if effective_child is not None else ""
    )
    effective_child_label = (
        effective_child.label or "" if effective_child is not None else ""
    )
    child_discriminator = _snapshot_child_evidence_hash(effective_child)
    snapshot_source_statute = (
        snapshot.source.statute_id if snapshot.source is not None else ""
    )
    snapshot_key = (
        snapshot.op_id,
        snapshot_source_statute,
        tuple(target_path),
        effective_child_kind,
        effective_child_label,
        child_discriminator,
        reason_code,
        consumer_rule_id,
        consumer_op_ids,
    )
    if any(
        pathology.code == "FI_SNAPSHOT_CHILD_ORIGIN_UNRESOLVED"
        and (
            str(pathology.detail.get("snapshot_op_id") or ""),
            str(pathology.detail.get("snapshot_source_statute") or ""),
            tuple(
                (str(step[0]), str(step[1]))
                for step in _snapshot_path_tuple_for_dedup(
                    pathology.detail["target_path"] if "target_path" in pathology.detail else ()
                )
                if isinstance(step, (list, tuple)) and len(step) == 2
            ),
            str(pathology.detail.get("child_kind") or ""),
            str(pathology.detail.get("child_label") or ""),
            str(pathology.detail.get("child_discriminator") or ""),
            str(pathology.detail.get("reason_code") or ""),
            str(pathology.detail.get("consumer_rule_id") or ""),
            tuple(
                str(value)
                for value in _snapshot_path_tuple_for_dedup(
                    pathology.detail["consumer_op_ids"] if "consumer_op_ids" in pathology.detail else ()
                )
            ),
        )
        == snapshot_key
        for pathology in source_pathologies_out
    ):
        return
    pathology = build_snapshot_child_origin_unresolved_pathology(
            source_statute=source_statute,
            target_path=tuple(target_path),
            snapshot_op_id=snapshot.op_id,
            snapshot_source_statute=snapshot_source_statute,
            snapshot_effective=(
                snapshot.source.effective or snapshot.source.enacted or ""
                if snapshot.source is not None
                else ""
            ),
            child_kind=effective_child_kind,
            child_label=effective_child_label,
            child_discriminator=child_discriminator,
            reason_code=reason_code,
            consumer_rule_id=consumer_rule_id,
            consumer_op_ids=consumer_op_ids,
            candidate_count=candidate_count,
            prior_owner_op_id=prior_owner.op_id if prior_owner is not None else "",
            prior_owner_source_statute=(
                prior_owner.source.statute_id
                if prior_owner is not None and prior_owner.source is not None
                else ""
            ),
            prior_owner_expires=(
                prior_owner.source.expires or ""
                if prior_owner is not None and prior_owner.source is not None
                else ""
            ),
        )
    source_pathologies_out.append(pathology)


def _resolved_destination_path_for_rop(rop: ResolvedOp) -> Path | None:
    """Best-effort full destination path for a renumbered late-waist op."""
    if not rop.is_renumber_action:
        return None
    destination_address = rop.resolved_destination_address
    if destination_address is None:
        return None
    if isinstance(rop.intent, Move):
        # A typed Move carries the complete cross-parent endpoint.  The legacy
        # renumber projection below deliberately rebuilds a same-parent
        # relabel path and would erase that destination scope.
        return _tops._as_path(destination_address.path)
    source_address = rop.resolved_target_address
    source_path = source_address.path if source_address is not None else ()
    if source_path:
        dest_leaf_kind = source_path[-1][0]
        return source_path[:-1] + ((dest_leaf_kind, destination_address.leaf_label()),)
    if destination_address.path:
        return destination_address.path
    return None


def _snapshot_op_id(target_unit_kind: TargetUnitKind, target_norm: str) -> str:
    """Return the neutral snapshot op id for one structural target."""
    return f"snapshot_{target_unit_kind}_{target_norm}"


def _container_child_snapshot_op_id(
    child_label: str,
    *,
    parent_unit_kind: TargetUnitKind,
    parent_norm: str,
) -> str:
    """Return the neutral child snapshot op id emitted from a container snapshot."""
    return f"snapshot_section_{child_label}_from_{parent_unit_kind}_{parent_norm}"


def _legal_operation_is_complete_snapshot_owner(
    op: _LegalOperation | None,
) -> bool:
    """Return True when a prior snapshot names complete-subtree ownership."""
    return op is not None and op.snapshot_ownership == "complete_subtree"


def _legal_operation_is_sparse_overlay_snapshot(
    op: _LegalOperation | None,
) -> bool:
    """Return True when a prior snapshot names sparse-overlay ownership."""
    return op is not None and op.snapshot_ownership == "sparse_overlay"


def _named_snapshot_ownership_from_completeness(
    payload: IRNode | None,
    completeness: object | None,
    *,
    named_ownership: str = "unresolved",
) -> str:
    """Name snapshot ownership from a typed completeness witness."""
    from lawvm.core.timeline_occurrence import name_timeline_snapshot_ownership
    from lawvm.core.payload_elaboration import PayloadCompletenessWitness

    if completeness is None or not isinstance(completeness, PayloadCompletenessWitness):
        return named_ownership
    return name_timeline_snapshot_ownership(
        content=payload,
        completeness_kind=str(completeness.kind or ""),
        tail_policy=str(completeness.tail_policy or ""),
        named_ownership=named_ownership,
    ).value


def _stamp_exact_section_snapshot_payload(payload: IRNode) -> IRNode:
    """Return the payload unchanged.

    Complete-subtree ownership is named on the emitted ``LegalOperation``,
    never stamped onto ``IRNode.attrs``.
    """
    return payload


def _stamp_complete_snapshot_owner(payload: IRNode) -> IRNode:
    """Return the payload unchanged.

    Complete-subtree ownership is named on the emitted ``LegalOperation``.
    """
    return payload


def _is_rebased_sparse_subsection_surface_exact(payload: IRNode, group_rops: list[ResolvedOp]) -> bool:
    """Return True when sparse omission alignment produced an exact section surface.

    Historical absorbed-moment cases can replace a first and final subsection
    while the omission-expanded payload owns the whole contiguous subsection
    range between them. In that family, a section snapshot must mask older child
    timelines outside the rebased range; otherwise PIT grafts stale tail
    subsections back under the correct post-apply section root.
    """
    if payload.kind is not IRNodeKind.SECTION:
        return False
    target_labels: set[int] = set()
    for rop in group_rops:
        if not rop.is_replace_action or not rop.targets_subsection_only():
            return False
        label = str(rop.resolved_target_subsection_label or "").strip()
        if not label.isdigit():
            return False
        target_labels.add(int(label))
    if len(target_labels) < 2:
        return False

    payload_labels: list[int] = []
    for child in payload.children:
        if child.kind is not IRNodeKind.SUBSECTION:
            continue
        label = str(child.label or "").strip()
        if not label.isdigit():
            return False
        payload_labels.append(int(label))
    if not payload_labels:
        return False
    max_label = max(payload_labels)
    if payload_labels != list(range(1, max_label + 1)):
        return False
    return 1 in target_labels and max_label in target_labels


def _section_child_snapshot_op_id(
    child_label: str,
    *,
    parent_norm: str,
) -> str:
    """Return the neutral child snapshot op id emitted from a section snapshot."""
    return f"snapshot_subsection_{child_label}_from_section_{parent_norm}"


def _inherit_parent_snapshot_ownership_attrs(child: IRNode, parent: IRNode) -> IRNode:
    """Return the child unchanged.

    Parent complete-subtree ownership is copied onto the child
    ``LegalOperation.snapshot_ownership``, not onto payload attrs.
    """
    return child


def _payload_has_heading_body_subsection_split(payload: IRNode) -> bool:
    for child in payload.children:
        rule = child.attrs.get("lawvm_source_normalization_rule")
        if rule == HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR:
            return True
        if isinstance(rule, tuple) and HEADING_BODY_SUBSECTION_SPLIT_RULE_ATTR in rule:
            return True
    return False


def _payload_contains_relative_target(payload: IRNode, relative_path: Path) -> bool:
    node = payload
    for kind_name, label in relative_path:
        child = next(
            (
                candidate
                for candidate in node.children
                if _kind_str(candidate.kind) == kind_name and _same_norm_label(candidate.label, label)
            ),
            None,
        )
        if child is None:
            return False
        node = child
    return True


def _timeline_target_exists(
    target_path: Path,
    *,
    replay_history_ops: list[_LegalOperation],
    base_ir: IRNode | None,
    before_effective: str = "",
) -> bool:
    """Return True if target_path already exists in base or prior emitted replay history."""
    if base_ir is not None and _tops.resolve(base_ir, target_path) is not None:
        return True
    for lo in replay_history_ops:
        lo_effective = lo.source.effective if lo.source is not None else ""
        if before_effective and lo_effective and lo_effective >= before_effective:
            continue
        if lo.target.path == target_path:
            return True
        if (
            lo.payload is not None
            and len(lo.target.path) < len(target_path)
            and target_path[: len(lo.target.path)] == lo.target.path
            and _payload_contains_relative_target(lo.payload, target_path[len(lo.target.path) :])
        ):
            return True
    return False


def _timeline_exact_target_exists_in_history(
    replay_history_ops: list[_LegalOperation],
    target_path: Path,
    *,
    before_effective: str = "",
) -> bool:
    if not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        for lo in replay_history_ops:
            lo_effective = lo.source.effective if lo.source is not None else ""
            if before_effective and lo_effective and lo_effective >= before_effective:
                continue
            if lo.target.path == target_path:
                return True
        return False

    cur_len = len(replay_history_ops)
    index = cast(_TimelineExactTargetIndex | None, replay_history_ops.timeline_exact_target_index)
    if index is None or index.indexed_len > cur_len:
        earliest_effective_by_path: dict[Path, str] = {}
        start = 0
    else:
        earliest_effective_by_path = index.earliest_effective_by_path
        start = index.indexed_len
    if start < cur_len:
        for idx in range(start, cur_len):
            lo = replay_history_ops[idx]
            effective = lo.source.effective if lo.source is not None else ""
            existing = earliest_effective_by_path.get(lo.target.path)
            if existing is None or not effective or (existing and effective < existing):
                earliest_effective_by_path[lo.target.path] = effective
        replay_history_ops.timeline_exact_target_index = _TimelineExactTargetIndex(
            earliest_effective_by_path=earliest_effective_by_path,
            indexed_len=cur_len,
        )
    earliest_effective = earliest_effective_by_path.get(target_path)
    if earliest_effective is None:
        return False
    if not before_effective:
        return True
    return not earliest_effective or earliest_effective < before_effective


def _non_expiring_subsection_payload(lo: _LegalOperation) -> IRNode | None:
    """Return this op's subsection payload only when the op itself does not expire."""

    if lo.target.special is not None or lo.source is None or lo.source.expires:
        return None
    payload = lo.payload
    if payload is None or payload.kind is not IRNodeKind.SUBSECTION:
        return None
    return payload


def _note_direct_container_child(
    lo: _LegalOperation,
    history_index: int,
    container_direct_children: dict[tuple[Path, str], dict[str, tuple[int, Path]]],
) -> None:
    """Record one non-repeal direct child. A repeal leaves the previous child."""

    if lo.target.special is not None or lo.action is StructuralAction.REPEAL:
        return
    path = lo.target.path
    if not path:
        return
    parent = tuple(path[:-1])
    child_kind = path[-1][0]
    bucket = container_direct_children.get((parent, child_kind))
    if bucket is None:
        bucket = {}
        container_direct_children[(parent, child_kind)] = bucket
    bucket[_norm_num_token(path[-1][1])] = (history_index, tuple(path))


def _ordered_container_child_paths(
    stored: dict[str, tuple[int, Path]] | None,
) -> dict[str, Path]:
    """Return child paths in newest-non-repeal order, matching the old tail scan."""

    if not stored:
        return {}
    ordered = sorted(stored.items(), key=lambda item: item[1][0], reverse=True)
    return {norm: path for norm, (_history_index, path) in ordered}


def _ensure_timeline_latest_target_op_index(
    replay_history_ops: ReplayLegalOperationCaptureList,
) -> _TimelineLatestTargetOpIndex:
    """Extend the path index through the current history prefix."""

    cur_len = len(replay_history_ops)
    index = cast(
        _TimelineLatestTargetOpIndex | None,
        replay_history_ops.timeline_latest_target_op_index,
    )
    rebuilt = index is None or index.indexed_len > cur_len
    if rebuilt:
        latest_by_path: dict[Path, _LegalOperation] = {}
        non_expiring_payloads: dict[Path, IRNode] = {}
        container_direct_children: dict[tuple[Path, str], dict[str, tuple[int, Path]]] = {}
        start = 0
    else:
        assert index is not None
        latest_by_path = index.latest_by_path
        non_expiring_payloads = index.latest_non_expiring_subsection_payload_by_path
        container_direct_children = index.container_direct_children
        start = index.indexed_len
    if rebuilt or start < cur_len:
        for idx in range(start, cur_len):
            lo = replay_history_ops[idx]
            if lo.target.special is not None:
                continue
            latest_by_path[lo.target.path] = lo
            payload = _non_expiring_subsection_payload(lo)
            if payload is not None:
                non_expiring_payloads[tuple(lo.target.path)] = payload
            _note_direct_container_child(lo, idx, container_direct_children)
        index = _TimelineLatestTargetOpIndex(
            latest_by_path=latest_by_path,
            indexed_len=cur_len,
            latest_non_expiring_subsection_payload_by_path=non_expiring_payloads,
            container_direct_children=container_direct_children,
        )
        replay_history_ops.timeline_latest_target_op_index = index
    assert index is not None
    return index


def _latest_target_op_for_path(
    replay_history_ops: list[_LegalOperation],
    target_path: Path,
) -> _LegalOperation | None:
    if not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        for lo in reversed(replay_history_ops):
            if lo.target.special is not None:
                continue
            if lo.target.path == target_path:
                return lo
        return None

    index = _ensure_timeline_latest_target_op_index(replay_history_ops)
    return index.latest_by_path.get(tuple(target_path))


def _latest_non_expiring_subsection_payload_for_path(
    replay_history_ops: list[_LegalOperation],
    target_path: Path,
) -> IRNode | None:
    """Latest subsection payload on ``target_path`` whose source does not expire.

    An expiring later op stays the latest op and does not replace this payload.
    """

    normalized = tuple(target_path)
    if not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        found: IRNode | None = None
        for lo in replay_history_ops:
            if tuple(lo.target.path) != normalized:
                continue
            payload = _non_expiring_subsection_payload(lo)
            if payload is not None:
                found = payload
        return found

    index = _ensure_timeline_latest_target_op_index(replay_history_ops)
    return index.latest_non_expiring_subsection_payload_by_path.get(normalized)


def _record_payload_descendant_paths(
    parent_path: Path,
    payload: IRNode,
    *,
    effective: str,
    earliest_effective_by_path: dict[Path, str],
) -> None:
    """Record labelled descendant paths under a legal-operation payload."""
    stack: list[tuple[Path, IRNode]] = [(parent_path, child) for child in reversed(payload.children) if child.label]
    while stack:
        path, node = stack.pop()
        node_path = path + ((_kind_str(node.kind), cast(str, node.label)),)
        existing = earliest_effective_by_path.get(node_path)
        if existing is None or not effective or (existing and effective < existing):
            earliest_effective_by_path[node_path] = effective
        for child in reversed(node.children):
            if child.label:
                stack.append((node_path, child))


def _timeline_payload_target_exists_in_history(
    replay_history_ops: list[_LegalOperation],
    target_path: Path,
    *,
    before_effective: str = "",
) -> bool:
    """Return True if a prior operation payload contains target_path.

    This is the indexed equivalent of the descendant-payload branch in
    ``_timeline_target_exists``.  Effective-date cutoff semantics intentionally
    mirror that scanner: undated operations remain visible under a cutoff, and
    dated operations at/after ``before_effective`` are ignored.
    """
    if not isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        return _timeline_target_exists(
            target_path,
            replay_history_ops=replay_history_ops,
            base_ir=None,
            before_effective=before_effective,
        )

    cur_len = len(replay_history_ops)
    index = cast(_TimelinePayloadTargetIndex | None, replay_history_ops.timeline_payload_target_index)
    if index is None or index.indexed_len > cur_len:
        earliest_effective_by_path: dict[Path, str] = {}
        start = 0
    else:
        earliest_effective_by_path = index.earliest_effective_by_path
        start = index.indexed_len
    if start < cur_len:
        for idx in range(start, cur_len):
            lo = replay_history_ops[idx]
            if lo.payload is None:
                continue
            effective = lo.source.effective if lo.source is not None else ""
            _record_payload_descendant_paths(
                lo.target.path,
                lo.payload,
                effective=effective,
                earliest_effective_by_path=earliest_effective_by_path,
            )
        replay_history_ops.timeline_payload_target_index = _TimelinePayloadTargetIndex(
            earliest_effective_by_path=earliest_effective_by_path,
            indexed_len=cur_len,
        )
    earliest_effective = earliest_effective_by_path.get(tuple(target_path))
    if earliest_effective is None:
        return False
    if not before_effective:
        return True
    return not earliest_effective or earliest_effective < before_effective


def _container_replace_prior_child_paths(
    *,
    container_path: Path,
    base_container_payload: IRNode | None,
    replay_history_ops: list[_LegalOperation],
    child_kind: IRNodeKind = IRNodeKind.SECTION,
) -> dict[str, Path]:
    """Collect live direct-child paths a container REPLACE may need to retire.

    Combines the most recent non-repeal direct-child snapshot under
    ``container_path`` from prior replay history with the base-statute
    container's direct structural children. Keyed by normalized child label, so
    a container REPLACE can decide which prior children survive its new payload.
    """
    child_path_kind = child_kind.value
    container_key = (tuple(container_path), child_path_kind)
    if isinstance(replay_history_ops, ReplayLegalOperationCaptureList):
        index = _ensure_timeline_latest_target_op_index(replay_history_ops)
        stored = index.container_direct_children.get(container_key)
    else:
        local_children: dict[tuple[Path, str], dict[str, tuple[int, Path]]] = {}
        for history_index, prev_lo in enumerate(replay_history_ops):
            _note_direct_container_child(prev_lo, history_index, local_children)
        stored = local_children.get(container_key)
    prior_child_paths = _ordered_container_child_paths(stored)
    if base_container_payload is not None:
        for child in base_container_payload.children:
            if child.kind is not child_kind or not child.label:
                continue
            child_norm = _norm_num_token(child.label)
            prior_child_paths.setdefault(
                child_norm,
                container_path + ((child_path_kind, child.label),),
            )
    return prior_child_paths


def _group_has_item_scoped_snapshot_mutations(group_rops: list[ResolvedOp]) -> bool:
    """True when an item-scoped op must not promote a sparse whole-section shell."""
    return any(rop.effective_target_item_label is not None for rop in group_rops)


def _group_has_descendant_scoped_snapshot_mutations(group_rops: list[ResolvedOp]) -> bool:
    """True when child-scoped ops must not promote a sparse whole-section shell."""
    return any(
        rop.resolved_target_subsection_label is not None
        or rop.effective_target_paragraph is not None
        or rop.effective_target_item_label is not None
        or rop.effective_target_special is not None
        for rop in group_rops
    )


def _normalized_snapshot_text_len(node: IRNode) -> int:
    return len(" ".join(irnode_to_text(node).split()))


def _payload_has_in_place_merge_child(node: IRNode) -> bool:
    return any(
        child.attrs.get("lawvm_in_place_merge") == "1" for child in node.children if child.kind is IRNodeKind.SUBSECTION
    )


def _section_payload_is_missing_descendant_insert(payload: IRNode, group_rops: list[ResolvedOp]) -> bool:
    """True when a same-group descendant INSERT is absent from a complete section payload."""
    if payload.kind is not IRNodeKind.SECTION:
        return False

    def _descendant_target_key(rop: ResolvedOp) -> tuple[str, str | None] | None:
        subsection_label = str(rop.resolved_target_subsection_label or "").strip()
        if not subsection_label and rop.effective_target_paragraph is not None:
            subsection_label = str(rop.effective_target_paragraph)
        if not subsection_label:
            return None
        item_label = (
            _normalize_snapshot_item_label(rop.effective_target_item_label)
            if rop.effective_target_item_label is not None
            else None
        )
        return (_norm_num_token(subsection_label), item_label)

    repealed_targets = {
        key for rop in group_rops if rop.is_repeal_action and (key := _descendant_target_key(rop)) is not None
    }
    subsection_by_label = {
        _norm_num_token(child.label): child
        for child in payload.children
        if child.kind is IRNodeKind.SUBSECTION and child.label
    }
    for rop in group_rops:
        if not rop.is_insert_action:
            continue
        target_key = _descendant_target_key(rop)
        if target_key is None or target_key in repealed_targets:
            continue
        subsection_label, item_label = target_key

        subsection = subsection_by_label.get(subsection_label)
        if subsection is None:
            return True
        if item_label is None:
            continue

        item_labels = {
            _normalize_snapshot_item_label(child.label)
            for child in subsection.children
            if child.kind is IRNodeKind.PARAGRAPH and child.label
        }
        if item_label not in item_labels:
            return True
    return False


def _prefer_live_fold_section_snapshot_for_descendant_scoped_group(
    *,
    state: "ReplayState",
    authorized_live_path: Path | None,
    payload: IRNode | None,
    payload_from_muutos_ir: bool,
    payload_is_complete_owner: bool,
    group_rops: list[ResolvedOp],
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    source_pathologies_out: list["SourcePathology"] | None,
    source_statute: str,
) -> tuple[IRNode | None, bool]:
    """Keep the dense replay fold when item/subsection ops own the mutation."""
    if (
        payload is None
        or authorized_live_path is None
        or target_unit_kind != "section"
        or not _group_has_descendant_scoped_snapshot_mutations(group_rops)
    ):
        return payload, payload_from_muutos_ir
    if payload.attrs.get("lawvm_consumed_subsection_targets"):
        return payload, payload_from_muutos_ir

    live_payload = _tops.resolve(state.ir, authorized_live_path)
    if live_payload is None or live_payload.kind is not IRNodeKind.SECTION:
        return payload, payload_from_muutos_ir

    live_len = _normalized_snapshot_text_len(live_payload)
    payload_len = _normalized_snapshot_text_len(payload)
    has_post_repeal_item_shift = any(
        _has_exact_post_repeal_item_shift(rop) for rop in group_rops
    )
    complete_owner_should_win = (
        payload_is_complete_owner
        and not _payload_has_in_place_merge_child(payload)
        and not has_post_repeal_item_shift
        and not _section_payload_is_missing_descendant_insert(payload, group_rops)
    )
    if live_len <= payload_len or complete_owner_should_win:
        return payload, payload_from_muutos_ir

    if source_pathologies_out is not None:
        source_pathologies_out.append(
            build_destructive_shape_loss_risk_pathology(
                source_statute=source_statute,
                target_unit_kind="section",
                target_label=f"{target_norm} §",
                recovery_kind=RecoveryKind.SECTION_SNAPSHOT_PRESERVE_LIVE_FOLD_FOR_DESCENDANT_SCOPED_ITEM,
                live_sibling_count=live_len,
                payload_sibling_count=payload_len,
            )
        )
    return live_payload, False


def _container_child_snapshot_authority(
    *,
    target_path: Path,
    source_statute: str,
    source_pathologies: tuple["SourcePathology", ...],
    replay_history_ops: list[_LegalOperation],
) -> _ContainerChildSnapshotAuthority | None:
    """Classify an already-typed omission shell without re-reading its IR surface.

    The payload-surface phase owns the shell classification. This late boundary
    only checks whether that exact destination already has a same-source
    canonical RENUMBER owner. A matching pathology is never executable snapshot
    authority: with an owner it is carried context; without one it remains the
    existing blocking source-pathology residual.
    """

    by_kind = {
        kind: _norm_num_token(label)
        for kind, label in target_path
    }
    destination_section = by_kind.get("section", "")
    if not destination_section:
        return None

    matching_pathology = next(
        (
            pathology
            for pathology in source_pathologies
            if pathology.code == "RECODIFICATION_OMISSION_ONLY_SECTION_SHELL"
            and pathology.source_statute == source_statute
            and _norm_num_token(
                str(pathology.detail.get("destination_target_norm") or "")
            )
            == destination_section
            and (
                not str(pathology.detail.get("target_chapter") or "")
                or _norm_num_token(
                    str(pathology.detail.get("target_chapter") or "")
                )
                == by_kind.get("chapter", "")
            )
            and (
                not str(pathology.detail.get("target_part") or "")
                or _norm_num_token(str(pathology.detail.get("target_part") or ""))
                == by_kind.get("part", "")
            )
        ),
        None,
    )
    if matching_pathology is None:
        return None

    destination = LegalAddress(path=target_path)
    owner_op_ids = tuple(
        op.op_id
        for op in replay_history_ops
        if op.action is StructuralAction.RENUMBER
        and op.destination == destination
        and op.source is not None
        and op.source.statute_id == source_statute
    )
    return _ContainerChildSnapshotAuthority(
        pathology_code=matching_pathology.code,
        owner_op_ids=owner_op_ids,
    )


def _emit_section_snapshot(
    state: "ReplayState",
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
    group_rops: list[ResolvedOp],
    lo_ops_out: list[_LegalOperation],
    amendment_id: str,
    source_title: str,
    source_issue_date: dt.date | None,
    source_effective_date: dt.date | None,
    base_ir: IRNode | None = None,
    path_hint: Path | None = None,
    migration_ledger: "MigrationLedger | None" = None,
    standalone_section_targets: StandaloneSectionTargetsInput = None,
    source_pathologies_out: list["SourcePathology"] | None = None,
    source_pathologies: tuple["SourcePathology", ...] = (),
    findings_out: list[Finding] | None = None,
    replay_history_ops: list[_LegalOperation] | None = None,
) -> None:
    """Emit a snapshot using the caller's direct replay-history ledger."""
    candidate_ops_out = lo_ops_out
    if replay_history_ops is not None:
        lo_ops_out = replay_history_ops

    def _unique_candidate_op_id(base_id: str, target_path: Path) -> str:
        """Keep same-label snapshot identities distinct at one amendment.

        Snapshot labels are not identities: two sections (or two containers)
        may legitimately carry the same label in different parents.  The old
        label-only ids made the final timeline identity gate reject the whole
        amendment when such a pair was emitted.  Preserve the historical id for
        the first occurrence, and give later occurrences a deterministic path
        discriminator.  This is an evidence-plane identity repair only; the
        legal target path and payload remain unchanged.
        """
        used_ids = {candidate.op_id for candidate in candidate_ops_out}
        if base_id not in used_ids:
            return base_id
        path_digest = hashlib.sha256(
            repr(tuple(target_path)).encode("utf-8")
        ).hexdigest()[:16]
        candidate_id = f"{base_id}__path_{path_digest}"
        suffix = 2
        while candidate_id in used_ids:
            candidate_id = f"{base_id}__path_{path_digest}_{suffix}"
            suffix += 1
        return candidate_id

    action: StructuralAction = StructuralAction.REPLACE
    normalized_target_norm = _norm_num_token(target_norm)

    op_source = _snapshot_op_source(group_rops, amendment_id, source_title, source_issue_date, source_effective_date)
    group_consumer_op_ids = tuple(
        sorted({rop.op.op_id for rop in group_rops if rop.op.op_id})
    )

    def _account_unresolved_section_snapshot_source(
        *,
        target_path: Path,
        snapshot: _LegalOperation,
        reason_code: str,
        consumer_rule_id: str,
    ) -> None:
        _append_snapshot_child_origin_unresolved_pathology(
            source_pathologies_out=source_pathologies_out,
            source_statute=op_source.statute_id,
            target_path=target_path,
            snapshot=snapshot,
            prior_owner=None,
            reason_code=reason_code,
            consumer_rule_id=consumer_rule_id,
            consumer_op_ids=group_consumer_op_ids,
        )

    def _account_unresolved_snapshot_candidate(
        *,
        target_path: Path,
        child_payload: IRNode,
        snapshot: _LegalOperation | None,
        prior_owner: _LegalOperation | None,
        reason_code: str,
        consumer_rule_id: str,
        candidate_count: int = 1,
    ) -> None:
        if snapshot is not None:
            _append_snapshot_child_origin_unresolved_pathology(
                source_pathologies_out=source_pathologies_out,
                source_statute=op_source.statute_id,
                target_path=target_path,
                snapshot=snapshot,
                prior_owner=prior_owner,
                child_payload=child_payload,
                reason_code=reason_code,
                consumer_rule_id=consumer_rule_id,
                consumer_op_ids=group_consumer_op_ids,
                candidate_count=candidate_count,
            )
            return
        if source_pathologies_out is None:
            return
        pathology = build_snapshot_child_origin_unresolved_pathology(
            source_statute=op_source.statute_id,
            target_path=target_path,
            snapshot_op_id=f"pending_snapshot_section_{target_norm}",
            snapshot_source_statute=op_source.statute_id,
            snapshot_effective=op_source.effective or op_source.enacted or "",
            child_kind=child_payload.kind.value,
            child_label=child_payload.label or "",
            child_discriminator=_snapshot_child_evidence_hash(child_payload),
            reason_code=reason_code,
            consumer_rule_id=consumer_rule_id,
            consumer_op_ids=group_consumer_op_ids,
            candidate_count=candidate_count,
            prior_owner_op_id=prior_owner.op_id if prior_owner is not None else "",
            prior_owner_source_statute=(
                prior_owner.source.statute_id
                if prior_owner is not None and prior_owner.source is not None
                else ""
            ),
            prior_owner_expires=(
                prior_owner.source.expires or ""
                if prior_owner is not None and prior_owner.source is not None
                else ""
            ),
        )
        pathology_key = (
            pathology.target_label,
            pathology.detail["child_discriminator"],
            pathology.detail["reason_code"],
            pathology.detail["consumer_op_ids"],
        )
        if any(
            (
                existing.target_label,
                existing.detail.get("child_discriminator"),
                existing.detail.get("reason_code"),
                existing.detail.get("consumer_op_ids"),
            )
            == pathology_key
            for existing in source_pathologies_out
        ):
            return
        source_pathologies_out.append(pathology)

    base_provision_index = _base_provision_index_for_replay_history(lo_ops_out, base_ir)
    base_section_node_cache = _base_node_cache_for_replay_history(
        lo_ops_out,
        base_ir,
        "base_section_node_cache",
    )
    base_subsection_node_cache = _base_node_cache_for_replay_history(
        lo_ops_out,
        base_ir,
        "base_subsection_node_cache",
    )

    def _timeline_path(tree_path: Path) -> Path:
        return tuple((k, v) for k, v in tree_path if v)

    def _timeline_target_exists_for_snapshot(
        target_path: Path,
        *,
        replay_history_ops: list[_LegalOperation],
        base_ir: IRNode | None,
        before_effective: str = "",
    ) -> bool:
        if not replay_history_ops:
            return _base_target_exists_for_replay_history(lo_ops_out, base_ir, tuple(target_path))
        normalized_target_path = tuple(target_path)
        cache: dict[tuple[object, ...], bool] | None = None
        if isinstance(lo_ops_out, ReplayLegalOperationCaptureList):
            if lo_ops_out.timeline_target_exists_cache is None:
                lo_ops_out.timeline_target_exists_cache = {}
            cache = cast(dict[tuple[object, ...], bool], lo_ops_out.timeline_target_exists_cache)
        history_key = id(replay_history_ops) if replay_history_ops else 0
        true_key = (normalized_target_path, history_key, id(base_ir), before_effective)
        len_key = (normalized_target_path, history_key, len(replay_history_ops), id(base_ir), before_effective)
        if cache is not None:
            if cache.get(true_key) is True:
                return True
            cached = cache.get(len_key)
            if cached is not None:
                return cached
        if _timeline_exact_target_exists_in_history(
            replay_history_ops,
            normalized_target_path,
            before_effective=before_effective,
        ):
            exists = True
        elif _base_target_exists_for_replay_history(lo_ops_out, base_ir, normalized_target_path):
            exists = True
        else:
            exists = _timeline_payload_target_exists_in_history(
                replay_history_ops,
                normalized_target_path,
                before_effective=before_effective,
            )
        if cache is not None:
            if exists:
                cache[true_key] = True
            cache[len_key] = exists
        return exists

    resolved_path: Path | None = None
    payload: IRNode | None = None
    payload_from_muutos_ir = False
    complete_payload_is_live_fold = False
    container_snapshot_refusal: str | None = None

    def _use_root_address_for_pseudo_chapter_section() -> bool:
        if target_unit_kind != "section" or not target_chapter or migration_ledger is not None:
            return False
        scoped_path = state.find_section_path(normalized_target_norm, target_chapter, target_part)
        if scoped_path is not None:
            return False
        if base_ir is not None:
            base_chapter_path = _tops.find(
                base_ir,
                "chapter",
                target_chapter,
                label_index=base_provision_index,
            )
            if base_chapter_path is not None:
                return False
        chapter_path = state.find("chapter", target_chapter)
        return chapter_path is not None and any(kind == "hcontainer" for kind, _label in _tops._as_path(chapter_path))

    snapshot_not_before = source_effective_date.isoformat() if source_effective_date is not None else ""
    payload_is_complete_owner = False

    def _project_snapshot_path(path: Path | None) -> Path | None:
        if not path:
            return path
        if migration_ledger is not None:
            addr = LegalAddress(path=path)
            migrated = migration_ledger.current_address_with_prefix_migrations(addr, not_before=snapshot_not_before)
            if migrated != addr and _tops.resolve(state.ir, migrated.path) is not None:
                return migrated.path
            return path
        if _use_root_address_for_pseudo_chapter_section():
            return tuple((kind, label) for kind, label in path if kind in {"section", "subsection", "item"} and label)
        return path

    for rop in group_rops:
        dest_path = _resolved_destination_path_for_rop(rop)
        if dest_path is None:
            continue
        emitted_path = _project_snapshot_path(dest_path)
        if emitted_path is None:
            continue
        payload = _tops.resolve(state.ir, emitted_path)
        if payload is None:
            payload = _tops.resolve(state.ir, dest_path)
        if payload is not None:
            resolved_path = _timeline_path(emitted_path)
            break

    def _candidate_lookup_labels() -> list[str]:
        labels: list[str] = []
        if target_unit_kind in {"chapter", "part"}:
            for rop in group_rops:
                raw_label = rop.target_norm or ""
                if raw_label and raw_label not in labels:
                    labels.append(raw_label)
        for label in (target_norm, normalized_target_norm):
            if label and label not in labels:
                labels.append(label)
        return labels

    def _unique_global_section_path(label: str) -> Path | None:
        idx = state.provision_index
        raw_path = _tops.find(state.ir, "section", label, label_index=idx)
        if raw_path is None:
            return None
        label_norm = normalized_label_key(label)
        if len(idx[("section", label_norm)] if ("section", label_norm) in idx else []) != 1:
            return None
        return _tops._as_path(raw_path)

    def _unique_authorized_live_section_path() -> Path | None:
        """Resolve the exact live tree path without dropping typed scope.

        Timeline addresses may omit publisher wrappers such as ``hcontainer``.
        Select from the provision index only when the target's carried
        chapter/part scope leaves exactly one live section candidate.
        """

        label_norm = normalized_label_key(normalized_target_norm)
        matches = [
            _tops._as_path(path)
            for path in (state.provision_index[("section", label_norm)] if ("section", label_norm) in state.provision_index else ())
            if _tops.resolve(state.ir, _tops._as_path(path)) is not None
        ]
        chapter_scopes = {
            _norm_num_token(label)
            for candidate in group_rops
            if (address := candidate.resolved_target_address) is not None
            for kind, label in address.path
            if kind == "chapter"
        }
        part_scopes = {
            _norm_num_token(label)
            for candidate in group_rops
            if (address := candidate.resolved_target_address) is not None
            for kind, label in address.path
            if kind == "part"
        }
        if target_chapter:
            chapter_scopes.add(_norm_num_token(target_chapter))
        if target_part:
            part_scopes.add(_norm_num_token(target_part))
        if resolved_path is not None:
            chapter_scopes.update(
                _norm_num_token(label)
                for kind, label in resolved_path
                if kind == "chapter"
            )
            part_scopes.update(
                _norm_num_token(label)
                for kind, label in resolved_path
                if kind == "part"
            )
        if len(chapter_scopes) > 1 or len(part_scopes) > 1:
            return None
        chapter_scope = next(iter(chapter_scopes), None)
        part_scope = next(iter(part_scopes), None)
        scoped = [
            path
            for path in matches
            if (
                chapter_scope is None
                or chapter_scope
                in {
                    _norm_num_token(label)
                    for kind, label in path
                    if kind == "chapter"
                }
            )
            and (
                part_scope is None
                or part_scope
                in {
                    _norm_num_token(label)
                    for kind, label in path
                    if kind == "part"
                }
            )
        ]
        return scoped[0] if len(scoped) == 1 else None

    def _group_payload_kind() -> str | None:
        return target_unit_kind if target_unit_kind in {"section", "chapter", "part"} else None

    def _whole_target_repeal() -> bool:
        if target_unit_kind in {"section", "chapter", "part"}:
            return any(rop.is_repeal_action and rop.targets_whole_unit(target_unit_kind) for rop in group_rops)
        return False

    def _whole_section_insert_replaces_explicit_child_repeal() -> bool:
        if target_unit_kind != "section":
            return False
        has_whole_insert_payload = any(
            rop.is_insert_action
            and rop.targets_whole_unit("section")
            and rop.muutos_ir is not None
            and rop.muutos_ir.kind is IRNodeKind.SECTION
            for rop in group_rops
        )
        if not has_whole_insert_payload:
            return False
        return any(rop.is_repeal_action and rop.targets_subsection_only() for rop in group_rops)

    def _complete_whole_section_source_payload() -> IRNode | None:
        """Return the source-owned section payload for exact whole-section snapshots.

        Snapshot emission normally observes post-apply replay state.  If the
        mutable apply fold failed to hit the target, that state may still carry
        stale descendants.  A complete whole-section source payload is the
        stronger witness: it owns the section child surface and should be the
        timeline snapshot payload.
        """
        nonlocal complete_payload_is_live_fold
        if target_unit_kind != "section" or _whole_target_repeal():
            return None
        candidates: list[IRNode] = []
        descendant_scoped_candidates = 0
        preserve_fold_recovery_kind: RecoveryKind | None = None

        def _latest_exact_target_op_before_effective(target_path: Path) -> _LegalOperation | None:
            for prior in reversed(lo_ops_out):
                if prior.target.special is not None or prior.target.path != target_path:
                    continue
                prior_effective = prior.source.effective if prior.source is not None else ""
                if op_source.effective and prior_effective and prior_effective >= op_source.effective:
                    continue
                return prior
            return None

        def _insert_target_is_not_live_before_effective() -> bool:
            if resolved_path is None:
                return False
            latest = _latest_exact_target_op_before_effective(tuple(resolved_path))
            if latest is None:
                return False
            if latest.action is StructuralAction.REPEAL or latest.payload is None:
                return True
            if latest.source is not None:
                latest_expires = latest.source.expires or ""
                if latest_expires and op_source.effective and op_source.effective >= latest_expires:
                    return True
            return False

        def _whole_section_insert_can_own_snapshot(rop: ResolvedOp) -> bool:
            if not rop.is_insert_action:
                return False
            if _whole_section_insert_replaces_explicit_child_repeal():
                return True
            if temporary_signal_for_op(rop):
                # First-time temporary section inserts often need post-apply
                # normalization/rebasing.  If an exact prior section snapshot
                # ended before this insert, the fold may still carry stale
                # background content at that address; the complete source
                # section payload is the stronger overlay/rebirth witness.
                return bool(op_source.expires) and _insert_target_is_not_live_before_effective()
            # A whole-section insert after a prior exact target ended owns the
            # reborn section child surface.  Initial inserts and existing-section
            # insert/merge families still need the post-apply fold snapshot
            # because source payload may need ontology normalization or rebasing.
            return _insert_target_is_not_live_before_effective()

        for rop in group_rops:
            if not rop.targets_whole_unit("section"):
                continue
            if not rop.is_replace_action and not (_whole_section_insert_can_own_snapshot(rop)):
                continue
            source_payload = rop.muutos_ir
            if source_payload is None or source_payload.kind is not IRNodeKind.SECTION:
                continue
            source_payload, _normalization_facts = normalize_source_ir(
                source_payload,
                op_source.statute_id or "",
                allow_dotted_paragraph_subsection_promotion=False,
            )
            if source_payload.label and _norm_num_token(source_payload.label) != normalized_target_norm:
                continue
            completeness = rop.payload_completeness
            if completeness is None:
                continue
            if str(completeness.tail_policy or "").strip() != "replace_if_target_scope_requires":
                continue
            descendant_scope_validation = _validate_section_source_descendant_scope(
                rop,
                normalized_target_norm,
            )
            descendant_scope = descendant_scope_validation.result
            if descendant_scope is None:
                # Missing typed ownership may not authorize a whole-section
                # snapshot that could erase descendant state. Preserve the fold.
                descendant_scoped_candidates += 1
                preserve_fold_recovery_kind = (
                    RecoveryKind.SECTION_SNAPSHOT_PRESERVE_FOLD_FOR_UNRESOLVED_DESCENDANT_SCOPE
                )
                if source_pathologies_out is not None:
                    failure = descendant_scope_validation.failure
                    if failure is None:
                        raise RuntimeError(
                            "failed descendant-scope validation lacks a typed reason"
                        )
                    source_pathologies_out.append(
                        build_descendant_scope_authority_unavailable_pathology(
                            source_statute=op_source.statute_id,
                            target_section=target_norm,
                            target_chapter=target_chapter or "",
                            diagnostic_reason=failure.value,
                            source_clause=op_source.raw_text,
                        )
                    )
            elif descendant_scope.matched:
                descendant_scoped_candidates += 1
                preserve_fold_recovery_kind = (
                    RecoveryKind.SECTION_SNAPSHOT_PRESERVE_FOLD_FOR_DESCENDANT_SCOPED_SOURCE
                )
            elif (
                descendant_scope.disposition
                is SourceDescendantScopeDisposition.SOURCE_UNAVAILABLE
            ):
                # Absence of source text is not a proved clean negative. Preserve
                # existing descendants and emit a residual that makes no cue claim.
                descendant_scoped_candidates += 1
                preserve_fold_recovery_kind = (
                    RecoveryKind.SECTION_SNAPSHOT_PRESERVE_FOLD_FOR_UNRESOLVED_DESCENDANT_SCOPE
                )
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_descendant_scope_authority_unavailable_pathology(
                            source_statute=op_source.statute_id,
                            target_section=target_norm,
                            target_chapter=target_chapter or "",
                            diagnostic_reason="source_text_unavailable",
                        )
                    )
            elif (
                descendant_scope.disposition
                is SourceDescendantScopeDisposition.UNRESOLVED_CUE
            ):
                # An unparsed construction is uncertainty, never permission to
                # replace the whole descendant surface.
                descendant_scoped_candidates += 1
                preserve_fold_recovery_kind = (
                    RecoveryKind.SECTION_SNAPSHOT_PRESERVE_FOLD_FOR_UNRESOLVED_DESCENDANT_SCOPE
                )
                if source_pathologies_out is not None:
                    unparsed_cue = descendant_scope.unparsed_cue
                    if unparsed_cue is None:
                        raise RuntimeError(
                            "unresolved descendant-scope result lacks its source cue"
                        )
                    source_pathologies_out.append(
                        build_unresolved_descendant_scope_cue_pathology(
                            source_statute=op_source.statute_id,
                            target_section=target_norm,
                            target_chapter=target_chapter or "",
                            unparsed_cue=unparsed_cue,
                        )
                    )
            candidates.append(source_payload)
        if len(candidates) == 1 and descendant_scoped_candidates == 1:
            if preserve_fold_recovery_kind is None:
                raise RuntimeError(
                    "descendant-scoped snapshot preservation lacks a typed recovery kind"
                )
            # Prefer the already-authorized path selected above. Some uncovered
            # recovery calls have only an empty snapshot path at this point; in
            # that case use the exact typed target address already carried by
            # the sole operation. Never re-resolve by a bare label.
            live_path = tuple(resolved_path) if resolved_path else None
            live_node = _tops.resolve(state.ir, live_path) if live_path is not None else None
            if live_node is None or live_node.kind is not IRNodeKind.SECTION:
                indexed_path = _unique_authorized_live_section_path()
                indexed_node = (
                    _tops.resolve(state.ir, indexed_path)
                    if indexed_path is not None
                    else None
                )
                if indexed_node is not None and indexed_node.kind is IRNodeKind.SECTION:
                    live_path = indexed_path
                    live_node = indexed_node
            if source_pathologies_out is not None:
                live_child_count = len(live_node.children) if live_node is not None else 0
                source_pathologies_out.append(
                    build_destructive_shape_loss_risk_pathology(
                        source_statute=op_source.statute_id,
                        target_unit_kind="section",
                        target_label=f"{target_norm} §",
                        recovery_kind=preserve_fold_recovery_kind,
                        live_sibling_count=live_child_count,
                        payload_sibling_count=len(candidates[0].children),
                    )
                )
            if live_node is not None and live_node.kind is IRNodeKind.SECTION:
                # The fold is already post-apply. Preserve that result directly;
                # routing it through the ordinary snapshot rebase would restore
                # an older exact-parent snapshot and silently undo the landed
                # descendant writes (real witness: 2018/1069 via 2025/1024 §6).
                complete_payload_is_live_fold = True
                return live_node
            return None
        return candidates[0] if len(candidates) == 1 else None

    def _container_direct_child_kind() -> IRNodeKind | None:
        if target_unit_kind == "chapter":
            return IRNodeKind.SECTION
        if target_unit_kind == "part":
            return IRNodeKind.CHAPTER
        return None

    def _complete_whole_container_source_child_labels() -> set[str] | None:
        """Return the authoritative child-label set of a complete container replace.

        A whole-container REPLACE whose source payload owns its full child surface
        (``tail_policy == replace_if_target_scope_requires``) defines exactly which
        direct children the new container contains. Snapshot emission otherwise observes
        the post-apply replay state, which may still carry sections an earlier
        merge-style apply failed to drop. When this returns a label set, children
        absent from it are stale orphans and must be repealed, not snapshotted
        forward. Returns ``None`` for partial/sparse amendments and for anything
        that is not a single complete whole-container replacement, so those keep
        preserving live children unchanged.
        """
        if target_unit_kind not in {"chapter", "part"} or _whole_target_repeal():
            return None
        direct_child_kind = _container_direct_child_kind()
        if direct_child_kind is None:
            return None
        expected_payload_kind = IRNodeKind.CHAPTER if target_unit_kind == "chapter" else IRNodeKind.PART
        container_replaces = [
            rop for rop in group_rops if rop.is_replace_action and rop.targets_whole_unit(target_unit_kind)
        ]
        if len(container_replaces) != 1:
            return None
        rop = container_replaces[0]
        source_payload = rop.muutos_ir
        if source_payload is None or source_payload.kind is not expected_payload_kind:
            return None
        if source_payload.label and _norm_num_token(source_payload.label) != normalized_target_norm:
            return None
        completeness = rop.payload_completeness
        if completeness is None:
            return None
        if str(completeness.tail_policy or "").strip() != "replace_if_target_scope_requires":
            return None
        source_child_labels = completeness.detail.get("source_child_labels")
        if isinstance(source_child_labels, tuple):
            labels = {_norm_num_token(label) for label in source_child_labels if str(label or "").strip()}
            labels.discard("")
            if labels:
                return labels
        labels = {
            _norm_num_token(child.label)
            for child in source_payload.children
            if child.kind is direct_child_kind and child.label
        }
        if not labels:
            return None
        return labels

    def _container_replace_orphan_child_labels(
        *,
        authoritative_child_labels: set[str] | None,
        payload: IRNode,
        container_path: Path,
        base_container_payload: IRNode | None,
        action: StructuralAction,
    ) -> set[str]:
        """Return the post-apply direct children this container REPLACE retires.

        Mirrors the drop decision applied below so the snapshot-emission loop can
        skip exactly the children that will be repealed (carrying them forward as
        REPLACE snapshots would re-orphan them).

        A direct child present in the post-apply live tree but absent from the
        authoritative/effective replacement set is a *merge-pollution orphan*: a
        complete whole-container REPLACE that an earlier merge-style apply failed to
        drop. Those are always retired here, even for chapter ranges or re-heading
        combos whose authoritative set is much smaller than the polluted live
        tree. The sparse guard only protects *prior-only* untouched siblings — old
        sections that survive in prior history but were never merged into this
        payload — so genuinely fragmentary chapter amendments keep their live
        sections unchanged.
        """
        if action is not StructuralAction.REPLACE or target_unit_kind not in {"chapter", "part"}:
            return set()
        direct_child_kind = _container_direct_child_kind()
        if direct_child_kind is None:
            return set()
        # PART-level orphan retirement requires an authoritative child-label set
        # (a genuine single complete part REPLACE, tail_policy
        # replace_if_target_scope_requires). Finnish part payloads interpose
        # crossHeading/heading wrappers, so the payload_labels fallback below would
        # treat live chapters (not *direct* children of the wrapped payload) as
        # merge-pollution orphans and spuriously repeal them — the content=None
        # chapter snapshot then masks its own same-wave child sections (regression:
        # 1929/234 part_5 dropped live chapters 1/2, masking sections 110-113).
        # Without an authoritative set, preserve the live part chapters; chapter-
        # level retirement (which has no wrapper interposition) keeps its fallback.
        if target_unit_kind == "part" and authoritative_child_labels is None:
            return set()
        payload_labels = {
            _norm_num_token(child.label)
            for child in payload.children
            if child.kind is direct_child_kind and child.label
        }
        effective_labels = authoritative_child_labels if authoritative_child_labels is not None else payload_labels
        # Merge-pollution orphans: present in the freshly-applied live tree but
        # absent from the authoritative replacement section set. These are never
        # sparse-protected — an untouched sibling never appears in the payload.
        if _whole_chapter_replace_is_sparse(
            effective_labels=effective_labels,
            payload=payload,
            container_path=container_path,
            base_container_payload=base_container_payload,
        ):
            # Genuinely sparse/fragmentary chapter amendment: the payload merged
            # into the live chapter, so live sections absent from the (often
            # misclassified-small) authoritative set are legitimately-merged
            # sections, not orphans. Retire nothing — preserve the live chapter.
            return set()
        return {
            _norm_num_token(child.label)
            for child in payload.children
            if child.kind is direct_child_kind and child.label and _norm_num_token(child.label) not in effective_labels
        }

    def _whole_chapter_replace_is_sparse(
        *,
        effective_labels: set[str] | None,
        payload: IRNode,
        container_path: Path,
        base_container_payload: IRNode | None,
    ) -> bool:
        """Whether this chapter REPLACE is a sparse/fragmentary amendment.

        Sparseness is measured against *prior-only* siblings — old sections that
        live in prior history but were never merged into the post-apply payload.
        Sections that the merge left in the live tree but the source omitted are
        merge-pollution orphans, not sparse-protected siblings, so they are
        excluded from the count. This keeps a complete whole-chapter REPLACE whose
        authoritative section set is smaller than the merge-polluted live tree
        (chapter ranges, re-heading combos) from being misread as sparse.
        """
        if not effective_labels:
            return False
        payload_has_heading = any(child.kind is IRNodeKind.HEADING for child in payload.children)
        if not payload_has_heading:
            return False
        live_labels = {
            _norm_num_token(child.label)
            for child in payload.children
            if child.kind is IRNodeKind.SECTION and child.label
        }
        prior_child_paths = _container_replace_prior_child_paths(
            container_path=container_path,
            base_container_payload=base_container_payload,
            replay_history_ops=lo_ops_out,
        )
        overlapping = {norm for norm in prior_child_paths if norm in effective_labels}
        # Untouched siblings: in prior history, absent from this payload, and not
        # part of the authoritative replacement set.
        prior_only_missing = {
            norm for norm in prior_child_paths if norm not in effective_labels and norm not in live_labels
        }
        return bool(overlapping) and bool(prior_only_missing) and len(prior_only_missing) > len(effective_labels)

    def _subsection_child_by_label(section: IRNode, label: str) -> IRNode | None:
        label_norm = _norm_num_token(label)
        for child in section.children:
            if child.kind is IRNodeKind.SUBSECTION and child.label:
                if _norm_num_token(child.label) == label_norm:
                    return child
        return None

    def _snapshot_subsection_target_label(rop: ResolvedOp) -> str:
        label = str(rop.resolved_target_subsection_label or "").strip()
        if label:
            return label
        paragraph = rop.effective_target_paragraph
        return str(paragraph) if paragraph is not None else ""

    def _snapshot_targets_subsection_only(rop: ResolvedOp) -> bool:
        address = rop.resolved_target_address
        if address is not None and address.path and address.path[-1][0] == "subsection":
            return (
                address.special is None
                and rop.effective_target_item_label is None
                and rop.effective_target_special is None
            )
        if rop.effective_target_paragraph is None:
            return False
        if rop.effective_target_item_label is not None or rop.effective_target_special is not None:
            return False
        if address is not None and address.path:
            return address.special is None and address.path[-1][0] == "section"
        return True

    def _rebase_section_payload_on_latest_exact_snapshot(section_path: Path, section_payload: IRNode) -> IRNode | None:
        """Overlay source-owned subsection changes onto the prior exact section.

        If a prior complete whole-section snapshot was emitted but the mutable
        replay fold still contains older descendants, later subsection-level
        snapshots must use the exact prior parent as their merge base.  The only
        overlay allowed here is a same-label subsection payload owned by the
        current typed op.
        """
        if section_payload.kind is not IRNodeKind.SECTION:
            return None
        latest = _latest_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=lo_ops_out,
        )
        if latest is None or latest.payload is None or latest.payload.kind is not IRNodeKind.SECTION:
            return None
        if latest.source is None:
            _account_unresolved_section_snapshot_source(
                target_path=section_path,
                snapshot=latest,
                reason_code="latest_section_snapshot_source_missing",
                consumer_rule_id="fi.section_snapshot_exact_parent_rebase.v1",
            )
            return None
        latest_payload = latest.payload
        latest_expires = latest.source.expires or ""
        temporary_parent_snapshot = bool(latest_expires)
        if latest_expires and op_source.effective and op_source.effective >= latest_expires:
            prior_resolution = _prior_non_temporary_section_snapshot_payload(
                section_path=section_path,
                replay_history_ops=lo_ops_out,
                current_effective=op_source.effective,
                base_ir=base_ir,
                section_node_cache=base_section_node_cache,
            )
            if prior_resolution.unresolved_snapshot is not None:
                _account_unresolved_section_snapshot_source(
                    target_path=section_path,
                    snapshot=prior_resolution.unresolved_snapshot,
                    reason_code="prior_section_snapshot_source_missing",
                    consumer_rule_id="fi.section_snapshot_exact_parent_rebase.v1",
                )
                return None
            if prior_resolution.payload is not None:
                latest_payload = prior_resolution.payload
                temporary_parent_snapshot = True
        if (
            not _legal_operation_is_complete_snapshot_owner(latest)
            and not temporary_parent_snapshot
        ):
            return None

        replacements: dict[str, IRNode] = {}
        # Subsection REPEAL ops in the same group must not let the prior whole-
        # section snapshot carry the repealed subsection's stale content forward.
        # Resolve each repealed subsection against the post-apply section payload:
        # under the placeholder profile it survives as a repeal tombstone (which
        # we overlay onto the rebased parent); under the removing profile it is
        # gone and must be dropped from the rebased parent rather than inherited
        # verbatim from the latest exact snapshot.
        repealed_overlay: dict[str, IRNode] = {}
        repealed_dropped: set[str] = set()
        for rop in group_rops:
            if not rop.is_replace_action or not _snapshot_targets_subsection_only(rop):
                continue
            target_label = _snapshot_subsection_target_label(rop)
            if not target_label:
                continue
            replacement = _subsection_child_by_label(section_payload, target_label)
            if replacement is None:
                continue
            replacements[_norm_num_token(target_label)] = replacement
        for rop in group_rops:
            if not rop.is_repeal_action or not _snapshot_targets_subsection_only(rop):
                continue
            target_label = _snapshot_subsection_target_label(rop)
            if not target_label:
                continue
            target_norm_label = _norm_num_token(target_label)
            applied = _subsection_child_by_label(section_payload, target_label)
            if applied is not None and applied.attrs.get("lawvm_repeal_placeholder") == "1":
                repealed_overlay[target_norm_label] = applied
            else:
                repealed_dropped.add(target_norm_label)
        if not replacements and not repealed_overlay and not repealed_dropped:
            # No subsection-level overlay warrants a rebase. A heading-only group
            # is already handled in the replay fold (`_apply_whole_section_op`),
            # so do not rebuild from the prior exact snapshot here — that would
            # drop live subsections absent from the older parent payload.
            return None
        # A same-group section-heading change ("N §:ään uusi otsikko") is owned
        # by the current amendment, so the rebased parent must adopt the current
        # heading rather than inherit the prior exact snapshot's heading.
        heading_overlay: IRNode | None = None
        if any(rop.effective_target_special in {"otsikko", "otsikko_edella"} for rop in group_rops):
            heading_overlay = next(
                (c for c in section_payload.children if c.kind is IRNodeKind.HEADING),
                None,
            )

        changed = False
        heading_placed = False
        seen: set[str] = set()
        new_children: list[IRNode] = []
        dropped_expired_temporary_children = 0
        for child in latest_payload.children:
            if heading_overlay is not None and child.kind is IRNodeKind.HEADING:
                changed = True
                continue
            if heading_overlay is not None and not heading_placed and child.kind is IRNodeKind.NUM:
                new_children.append(child)
                new_children.append(heading_overlay)
                heading_placed = True
                changed = True
                continue
            if child.kind is IRNodeKind.SUBSECTION and child.label:
                child_norm = _norm_num_token(child.label)
                replacement = replacements.get(child_norm)
                if replacement is not None:
                    new_children.append(replacement)
                    seen.add(child_norm)
                    changed = changed or replacement != child
                    continue
                repealed_tombstone = repealed_overlay.get(child_norm)
                if repealed_tombstone is not None:
                    new_children.append(repealed_tombstone)
                    seen.add(child_norm)
                    changed = changed or repealed_tombstone != child
                    continue
                if child_norm in repealed_dropped:
                    seen.add(child_norm)
                    changed = True
                    continue
                child_path = section_path + (("subsection", child.label),)
                # Latest op can be the expired temporary snapshot. The permanent
                # text is the latest non-expiring subsection payload, not that op.
                latest_child_snapshot = _latest_target_op_for_path(
                    lo_ops_out,
                    child_path,
                )
                latest_child_expires = (
                    latest_child_snapshot.source.expires
                    if latest_child_snapshot is not None and latest_child_snapshot.source is not None
                    else ""
                )
                if op_source.effective and latest_child_expires and op_source.effective >= latest_child_expires:
                    prior_child_payload = _latest_non_expiring_subsection_payload_for_path(
                        lo_ops_out,
                        child_path,
                    )
                    if prior_child_payload is not None:
                        new_children.append(prior_child_payload)
                    else:
                        base_child_payload = _subsection_node_from_base_ir(
                            base_ir,
                            child_path,
                            base_subsection_node_cache,
                            base_section_node_cache,
                            base_provision_index,
                        )
                        if base_child_payload is not None:
                            new_children.append(base_child_payload)
                    dropped_expired_temporary_children += 1
                    seen.add(child_norm)
                    changed = True
                    continue
            new_children.append(child)
        if heading_overlay is not None and not heading_placed:
            # The prior exact snapshot carried no heading; splice the new one in
            # directly behind the num so the order stays "N § Otsikko".
            spliced: list[IRNode] = []
            inserted = False
            for child in new_children:
                spliced.append(child)
                if not inserted and child.kind is IRNodeKind.NUM:
                    spliced.append(heading_overlay)
                    inserted = True
            if not inserted:
                spliced.insert(0, heading_overlay)
            new_children = spliced
            heading_placed = True
            changed = True
        if not changed:
            return None

        missing = sorted(set(replacements) - seen, key=default_label_sort_key)
        for child_norm in missing:
            new_children.append(replacements[child_norm])

        if source_pathologies_out is not None:
            source_pathologies_out.append(
                build_destructive_shape_loss_risk_pathology(
                    source_statute=op_source.statute_id,
                    target_unit_kind="section",
                    target_label=normalized_target_norm,
                    recovery_kind=(
                        RecoveryKind.SECTION_SNAPSHOT_DROP_EXPIRED_TEMPORARY_SUBSECTION
                        if dropped_expired_temporary_children
                        else RecoveryKind.SECTION_SNAPSHOT_REBASE_ON_LATEST_EXACT_PARENT
                    ),
                    live_sibling_count=len(
                        [child for child in section_payload.children if child.kind is IRNodeKind.SUBSECTION]
                    ),
                    payload_sibling_count=len(
                        [child for child in latest.payload.children if child.kind is IRNodeKind.SUBSECTION]
                    ),
                )
            )

        return IRNode(
            kind=latest_payload.kind,
            label=latest_payload.label,
            text=latest_payload.text,
            attrs=dict(latest_payload.attrs),
            children=tuple(new_children),
        )

    def _expired_temporary_subsection_payload(
        section_path: Path,
        subsection_label: str,
        *,
        consumer_op_ids: tuple[str, ...],
    ) -> _ExpiredSubsectionOwner | None:
        subsection_norm = _norm_num_token(subsection_label)
        if not op_source.effective:
            return None

        for history_index in range(len(lo_ops_out) - 1, -1, -1):
            lo = lo_ops_out[history_index]
            if lo.target.special is not None:
                continue
            if not lo.target.path or lo.target.path[-1][0] != "subsection":
                continue
            if _section_snapshot_identity(lo.target.path[:-1]) != _section_snapshot_identity(section_path):
                continue
            if _norm_num_token(lo.target.path[-1][1]) != subsection_norm:
                continue
            if lo.source is None:
                prior_owner = next(
                    (
                        prior
                        for prior in reversed(lo_ops_out[:history_index])
                        if prior.target.special is None
                        and prior.target.path == lo.target.path
                    ),
                    None,
                )
                _append_snapshot_child_origin_unresolved_pathology(
                    source_pathologies_out=source_pathologies_out,
                    source_statute=op_source.statute_id,
                    target_path=lo.target.path,
                    snapshot=lo,
                    prior_owner=prior_owner,
                    reason_code="snapshot_source_missing",
                    consumer_rule_id="fi.section_snapshot_shifted_expiry_cleanup.v1",
                    consumer_op_ids=consumer_op_ids,
                )
                return None
            lo_effective = lo.source.effective or lo.source.enacted or ""
            if lo_effective and lo_effective > op_source.effective:
                continue
            latest_expires = lo.source.expires or ""
            if latest_expires and op_source.effective >= latest_expires:
                return (
                    _ExpiredSubsectionOwner(payload=lo.payload, operation=lo)
                    if lo.payload is not None
                    and lo.payload.kind is IRNodeKind.SUBSECTION
                    else None
                )
            if not latest_expires:
                prior_owner = next(
                    (
                        prior
                        for prior in reversed(lo_ops_out[:history_index])
                        if prior.target.special is None
                        and prior.target.path == lo.target.path
                        and prior.source is not None
                    ),
                    None,
                )
                if _is_committed_exact_subsection_history_row(lo):
                    _append_snapshot_child_origin_unresolved_pathology(
                        source_pathologies_out=source_pathologies_out,
                        source_statute=op_source.statute_id,
                        target_path=lo.target.path,
                        snapshot=lo,
                        prior_owner=prior_owner,
                        reason_code="nonexpiring_snapshot_origin_unproved",
                        consumer_rule_id="fi.section_snapshot_shifted_expiry_cleanup.v1",
                        consumer_op_ids=consumer_op_ids,
                    )
            return None
        return None

    def _account_shifted_expired_temporary_subsection_candidates(
        section_path: Path,
        section_payload: IRNode,
    ) -> None:
        if section_payload.kind is not IRNodeKind.SECTION:
            return
        expired_consumers: list[_ExpiredSubsectionConsumer] = []
        for rop in group_rops:
            if not rop.is_insert_action or not _snapshot_targets_subsection_only(rop):
                continue
            target_label = _snapshot_subsection_target_label(rop)
            if not target_label:
                continue
            if not _expired_temporary_subsection_slot_can_be_consumed(
                op=rop,
                section_path=section_path,
                subsection_label=target_label,
                replay_history_ops=lo_ops_out,
                source_pathologies_out=source_pathologies_out,
            ):
                continue
            consumer_op_ids = (rop.op.op_id,) if rop.op.op_id else ()
            expired_owner = _expired_temporary_subsection_payload(
                section_path,
                target_label,
                consumer_op_ids=consumer_op_ids,
            )
            if expired_owner is not None:
                expired_consumers.append(
                    _ExpiredSubsectionConsumer(
                        target_norm=_norm_num_token(target_label),
                        owner=expired_owner,
                        consumer_op_ids=consumer_op_ids,
                    )
                )
        if not expired_consumers:
            return

        def _norm_text(node: IRNode) -> str:
            return " ".join(irnode_to_text(node).split())

        expired_text_by_target = {
            consumer.target_norm: _norm_text(consumer.owner.payload)
            for consumer in expired_consumers
        }
        unresolved_by_consumer: dict[
            tuple[str, ...],
            dict[
                tuple[Path, str, str, str],
                _UnresolvedSnapshotChildCandidate,
            ],
        ] = {}
        for child in section_payload.children:
            if child.kind is IRNodeKind.SUBSECTION and child.label:
                child_norm = _norm_num_token(child.label)
                child_text = _norm_text(child)
                for consumer in expired_consumers:
                    expired_text = expired_text_by_target[consumer.target_norm]
                    if (
                        child_norm == consumer.target_norm
                        or not child_text
                        or child_text != expired_text
                    ):
                        continue
                    child_path = tuple(section_path) + (
                        ("subsection", child.label),
                    )
                    candidates = unresolved_by_consumer.setdefault(
                        consumer.consumer_op_ids,
                        {},
                    )
                    _record_unresolved_snapshot_child_candidate(
                        candidates,
                        target_path=child_path,
                        child_payload=child,
                        snapshot=consumer.owner.operation,
                        prior_owner=None,
                    )
        for consumer_op_ids, candidates in unresolved_by_consumer.items():
            for candidate in candidates.values():
                assert candidate.snapshot is not None
                _append_snapshot_child_origin_unresolved_pathology(
                    source_pathologies_out=source_pathologies_out,
                    source_statute=op_source.statute_id,
                    target_path=candidate.target_path,
                    snapshot=candidate.snapshot,
                    prior_owner=candidate.prior_owner,
                    child_payload=candidate.child_payload,
                    reason_code="shifted_expired_sibling_origin_unproved",
                    consumer_rule_id="fi.section_snapshot_shifted_expiry_cleanup.v1",
                    consumer_op_ids=consumer_op_ids,
                    candidate_count=candidate.candidate_count,
                )
    def _drop_expired_temporary_subsection_children(
        section_path: Path,
        section_payload: IRNode,
    ) -> IRNode | None:
        if section_payload.kind is not IRNodeKind.SECTION or not op_source.effective:
            return None
        current_group_targets = {
            _norm_num_token(_snapshot_subsection_target_label(rop))
            for rop in group_rops
            if (
                _snapshot_subsection_target_label(rop)
                and (rop.is_insert_action or rop.is_replace_action or rop.is_repeal_action)
                and _snapshot_targets_subsection_only(rop)
            )
        }
        new_children: list[IRNode] = []
        changed = False
        for child in section_payload.children:
            if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                new_children.append(child)
                continue
            child_norm = _norm_num_token(child.label)
            if child_norm in current_group_targets:
                new_children.append(child)
                continue
            child_path = section_path + (("subsection", child.label),)
            latest_child_snapshot = _latest_snapshot_for_path(child_path)
            latest_child_expires = (
                latest_child_snapshot.source.expires
                if latest_child_snapshot is not None and latest_child_snapshot.source is not None
                else ""
            )
            if not latest_child_expires or op_source.effective < latest_child_expires:
                new_children.append(child)
                continue
            prior_payload = _latest_non_expiring_subsection_payload_for_path(
                lo_ops_out,
                child_path,
            )
            if prior_payload is not None:
                new_children.append(prior_payload)
            else:
                base_child_payload = _subsection_node_from_base_ir(
                    base_ir,
                    child_path,
                    base_subsection_node_cache,
                    base_section_node_cache,
                    base_provision_index,
                )
                if base_child_payload is not None:
                    new_children.append(base_child_payload)
            changed = True
        if not changed:
            return None
        if source_pathologies_out is not None:
            source_pathologies_out.append(
                build_destructive_shape_loss_risk_pathology(
                    source_statute=op_source.statute_id,
                    target_unit_kind="section",
                    target_label=target_norm,
                    recovery_kind=RecoveryKind.SECTION_SNAPSHOT_DROP_EXPIRED_TEMPORARY_SUBSECTION,
                    live_sibling_count=len(
                        [child for child in section_payload.children if child.kind is IRNodeKind.SUBSECTION]
                    ),
                    payload_sibling_count=len([child for child in new_children if child.kind is IRNodeKind.SUBSECTION]),
                )
            )
        return IRNode(
            kind=section_payload.kind,
            label=section_payload.label,
            text=section_payload.text,
            attrs=dict(section_payload.attrs),
            children=tuple(new_children),
        )

    def _account_absent_carried_snapshot_subsections(
        section_path: Path,
        section_payload: IRNode,
    ) -> None:
        """Account for carried subsection fragments absent from the latest snapshot."""
        if section_payload.kind is not IRNodeKind.SECTION:
            return
        latest = _latest_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=lo_ops_out,
        )
        if latest is None or latest.payload is None or latest.payload.kind is not IRNodeKind.SECTION:
            return
        latest_labels = {
            _norm_num_token(child.label)
            for child in latest.payload.children
            if child.kind is IRNodeKind.SUBSECTION and child.label
        }
        if not latest_labels:
            return
        unresolved_candidates: dict[
            tuple[Path, str, str, str],
            _UnresolvedSnapshotChildCandidate,
        ] = {}
        for child in section_payload.children:
            if child.kind is IRNodeKind.SUBSECTION and child.label:
                child_norm = _norm_num_token(child.label)
                if (
                    child_norm not in latest_labels
                    and child.attrs.get("lawvm_in_place_merge") == "1"
                ):
                    child_path = tuple(section_path) + (("subsection", child.label),)
                    prior_owner = _latest_target_op_for_path(lo_ops_out, child_path)
                    _record_unresolved_snapshot_child_candidate(
                        unresolved_candidates,
                        target_path=child_path,
                        child_payload=child,
                        snapshot=latest,
                        prior_owner=prior_owner,
                    )
        for candidate in unresolved_candidates.values():
            _append_snapshot_child_origin_unresolved_pathology(
                source_pathologies_out=source_pathologies_out,
                source_statute=op_source.statute_id,
                target_path=candidate.target_path,
                snapshot=latest,
                prior_owner=candidate.prior_owner,
                child_payload=candidate.child_payload,
                reason_code="absent_in_place_merge_child_origin_unproved",
                consumer_rule_id="fi.section_snapshot_absent_child_scan.v1",
                consumer_op_ids=group_consumer_op_ids,
                candidate_count=candidate.candidate_count,
            )
    def _latest_snapshot_for_path(target_path: Path) -> _LegalOperation | None:
        return _latest_target_op_for_path(lo_ops_out, target_path)

    def _account_unresolved_temporary_paragraph_children(
        child_path: Path,
        subsection_payload: IRNode,
        *,
        preserve_paragraph_labels: set[str] | None = None,
    ) -> IRNode | None:
        if subsection_payload.kind is not IRNodeKind.SUBSECTION:
            return None
        preserve_labels = preserve_paragraph_labels or set()
        subsection_label = _norm_num_token(child_path[-1][1]) if child_path else ""
        targets_this_subsection = False
        for rop in group_rops:
            rop_subsection = _norm_num_token(_snapshot_subsection_target_label(rop))
            rop_targets_subsection = rop_subsection == subsection_label and (
                _snapshot_targets_subsection_only(rop) or bool(rop.resolved_target_item_label)
            )
            if rop_targets_subsection:
                targets_this_subsection = True
            amend_sub = rop.resolved_amend_sub_ir()
            if (
                rop_targets_subsection
                and amend_sub is not None
                and irnode_to_text(amend_sub) == irnode_to_text(subsection_payload)
            ):
                return None
        if not targets_this_subsection:
            return None
        latest = _latest_snapshot_for_path(child_path)
        if latest is None or latest.payload is None or latest.payload.kind is not IRNodeKind.SUBSECTION:
            return None
        if latest.source is None:
            _append_snapshot_child_origin_unresolved_pathology(
                source_pathologies_out=source_pathologies_out,
                source_statute=op_source.statute_id,
                target_path=child_path,
                snapshot=latest,
                prior_owner=None,
                child_payload=subsection_payload,
                reason_code="latest_snapshot_source_missing",
                consumer_rule_id="fi.temporary_paragraph_origin_scan.v1",
                consumer_op_ids=group_consumer_op_ids,
            )
            return None
        latest_expires = latest.source.expires or ""
        if op_source.effective and latest_expires and op_source.effective < latest_expires:
            return None

        def _norm_text(node: IRNode) -> str:
            return " ".join(irnode_to_text(node).split())

        def _norm_paragraph_body_text(node: IRNode) -> str:
            text = _norm_text(node)
            if node.kind is not IRNodeKind.PARAGRAPH or not node.label:
                return text
            return _paragraph_label_prefix_re(str(node.label)).sub("", text, count=1)

        if not op_source.effective:
            return None

        prior_payload: IRNode | None = None
        expired_overlay_payloads: list[IRNode] = []
        found_prior_permanent_payload = False
        for prior in reversed(lo_ops_out):
            if prior.target.special is not None or prior.target.path != child_path:
                continue
            if prior.source is None:
                _append_snapshot_child_origin_unresolved_pathology(
                    source_pathologies_out=source_pathologies_out,
                    source_statute=op_source.statute_id,
                    target_path=child_path,
                    snapshot=latest,
                    prior_owner=prior,
                    child_payload=subsection_payload,
                    reason_code="prior_snapshot_source_missing",
                    consumer_rule_id="fi.temporary_paragraph_origin_scan.v1",
                    consumer_op_ids=group_consumer_op_ids,
                )
                break
            if prior.source.expires:
                if (
                    op_source.effective >= prior.source.expires
                    and prior.payload is not None
                    and prior.payload.kind is IRNodeKind.SUBSECTION
                ):
                    expired_overlay_payloads.append(prior.payload)
                continue
            if (
                not found_prior_permanent_payload
                and prior.payload is not None
                and prior.payload.kind is IRNodeKind.SUBSECTION
            ):
                prior_payload = prior.payload
                found_prior_permanent_payload = True
        prior_paragraph_texts = {
            _norm_paragraph_body_text(child)
            for child in (prior_payload.children if prior_payload is not None else ())
            if child.kind is IRNodeKind.PARAGRAPH and _norm_paragraph_body_text(child)
        }
        expired_paragraph_texts = {
            _norm_paragraph_body_text(child)
            for payload in expired_overlay_payloads
            for child in payload.children
            if child.kind is IRNodeKind.PARAGRAPH and _norm_paragraph_body_text(child)
        } - prior_paragraph_texts
        prior_owner_op = next(
            (
                prior
                for prior in reversed(lo_ops_out)
                if prior is not latest
                and prior.target.special is None
                and prior.target.path == child_path
            ),
            None,
        )
        if not latest_expires:
            complete_owner = _legal_operation_is_complete_snapshot_owner(latest)
            if not complete_owner and not expired_paragraph_texts:
                return None
            latest_labels = {
                leaf_label_identity_key(child.label)
                for child in latest.payload.children
                if child.kind is IRNodeKind.PARAGRAPH and child.label
            }
            if not latest_labels:
                return None
            unresolved_candidates: dict[
                tuple[Path, str, str, str],
                _UnresolvedSnapshotChildCandidate,
            ] = {}
            for child in subsection_payload.children:
                if child.kind is IRNodeKind.PARAGRAPH and child.label:
                    if leaf_label_identity_key(child.label) in preserve_labels:
                        continue
                    child_text = _norm_paragraph_body_text(child)
                    expired_overlay_child = child_text in expired_paragraph_texts
                    if (
                        leaf_label_identity_key(child.label) not in latest_labels
                        and child_text
                        and (complete_owner or expired_overlay_child)
                    ):
                        _record_unresolved_snapshot_child_candidate(
                            unresolved_candidates,
                            target_path=child_path,
                            child_payload=child,
                            snapshot=latest,
                            prior_owner=prior_owner_op,
                        )
            for candidate in unresolved_candidates.values():
                _append_snapshot_child_origin_unresolved_pathology(
                    source_pathologies_out=source_pathologies_out,
                    source_statute=op_source.statute_id,
                    target_path=candidate.target_path,
                    snapshot=latest,
                    prior_owner=candidate.prior_owner,
                    child_payload=candidate.child_payload,
                    reason_code="absent_paragraph_origin_unproved",
                    consumer_rule_id="fi.temporary_paragraph_origin_scan.v1",
                    consumer_op_ids=group_consumer_op_ids,
                    candidate_count=candidate.candidate_count,
                )
            return None
        if not expired_paragraph_texts:
            return None
        unresolved_candidates = {}
        for child in subsection_payload.children:
            if child.kind is IRNodeKind.PARAGRAPH:
                child_text = _norm_paragraph_body_text(child)
                if child_text in expired_paragraph_texts:
                    _record_unresolved_snapshot_child_candidate(
                        unresolved_candidates,
                        target_path=child_path,
                        child_payload=child,
                        snapshot=latest,
                        prior_owner=prior_owner_op,
                    )
        for candidate in unresolved_candidates.values():
            _append_snapshot_child_origin_unresolved_pathology(
                source_pathologies_out=source_pathologies_out,
                source_statute=op_source.statute_id,
                target_path=candidate.target_path,
                snapshot=latest,
                prior_owner=candidate.prior_owner,
                child_payload=candidate.child_payload,
                reason_code="expired_paragraph_origin_unproved",
                consumer_rule_id="fi.temporary_paragraph_origin_scan.v1",
                consumer_op_ids=group_consumer_op_ids,
                candidate_count=candidate.candidate_count,
            )
        return None

    def _explicitly_targeted_paragraph_labels_by_subsection() -> dict[str, set[str]]:
        labels: dict[str, set[str]] = {}
        for rop in group_rops:
            subsection_label = str(rop.resolved_target_subsection_label or "").strip()
            item_label = str(rop.resolved_target_item_label or "").strip()
            if subsection_label and item_label and (rop.is_insert_action or rop.is_replace_action):
                labels.setdefault(_norm_num_token(subsection_label), set()).add(leaf_label_identity_key(item_label))
        return labels

    def _account_section_subsection_payload_origins(
        section_path: Path,
        section_payload: IRNode,
    ) -> None:
        if section_payload.kind is not IRNodeKind.SECTION:
            return
        preserve_labels_by_subsection = _explicitly_targeted_paragraph_labels_by_subsection()
        for child in section_payload.children:
            if child.kind is IRNodeKind.SUBSECTION and child.label:
                child_path = section_path + (("subsection", child.label),)
                child_norm_label = _norm_num_token(child.label)
                _account_unresolved_temporary_paragraph_children(
                    child_path,
                    child,
                    preserve_paragraph_labels=(preserve_labels_by_subsection[child_norm_label] if child_norm_label in preserve_labels_by_subsection else set()),
                )

    def _account_carried_target_subsection_text_in_siblings(
        section_path: Path,
        section_payload: IRNode,
        *,
        include_content_prefix: bool = True,
    ) -> None:
        if section_payload.kind is not IRNodeKind.SECTION:
            return

        def _norm_text(node: IRNode) -> str:
            return " ".join(irnode_to_text(node).split())

        def _signature_prefix(text: str) -> str:
            if len(text) < 96:
                return ""
            return text[:96]

        def _leading_token_signature(text: str) -> tuple[str, ...]:
            tokens: list[str] = []
            for raw in text.split():
                token = raw.strip(" \t\r\n.,;:!?()[]{}\"'“”’`´")
                if token:
                    tokens.append(token.casefold())
                if len(tokens) == 6:
                    break
            return tuple(tokens) if len(tokens) == 6 else ()

        def _rop_targets_this_section(rop: ResolvedOp) -> bool:
            rop_section = _norm_num_token(rop.resolved_target_section_label or rop.target_norm)
            if rop_section != normalized_target_norm:
                return False
            current_chapter = _norm_num_token(target_chapter or "")
            rop_chapter = _norm_num_token(rop.resolved_target_scope_chapter_label or "")
            if current_chapter and rop_chapter and rop_chapter != current_chapter:
                return False
            current_part = _norm_num_token(target_part or "")
            rop_part = _norm_num_token(rop.resolved_target_scope_part_label or "")
            if current_part and rop_part and rop_part != current_part:
                return False
            return True

        if section_payload.attrs.get("lawvm_consumed_subsection_targets"):
            return

        target_prefixes_by_label: dict[str, set[str]] = {}
        target_texts_by_label: dict[str, set[str]] = {}
        target_token_signatures_by_label: dict[str, set[tuple[str, ...]]] = {}
        protected_subsection_labels: set[str] = set()
        for rop in group_rops:
            if not _rop_targets_this_section(rop):
                continue
            if (
                (rop.is_insert_action or rop.is_replace_action)
                and _snapshot_targets_subsection_only(rop)
                and rop.resolved_amend_sub_ir() is not None
            ):
                protected_label = _snapshot_subsection_target_label(rop)
                if protected_label:
                    protected_subsection_labels.add(_norm_num_token(protected_label))
            if not rop.is_replace_action or not _snapshot_targets_subsection_only(rop):
                continue
            target_label = _snapshot_subsection_target_label(rop)
            if not target_label:
                continue
            amend_sub = rop.resolved_amend_sub_ir()
            if amend_sub is None or amend_sub.kind is not IRNodeKind.SUBSECTION:
                continue
            target_text = _norm_text(amend_sub)
            target_key = _norm_num_token(target_label)
            target_texts_by_label.setdefault(target_key, set()).add(target_text)
            prefix = _signature_prefix(target_text)
            if not prefix:
                token_signature = _leading_token_signature(target_text)
            else:
                token_signature = _leading_token_signature(target_text)
                target_prefixes_by_label.setdefault(target_key, set()).add(prefix)
            if token_signature:
                target_token_signatures_by_label.setdefault(
                    target_key,
                    set(),
                ).add(token_signature)
        if not target_prefixes_by_label and not target_token_signatures_by_label and not target_texts_by_label:
            return

        latest_snapshot = _latest_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=lo_ops_out,
        )
        target_labels = (
            set(target_prefixes_by_label) | set(target_token_signatures_by_label) | set(target_texts_by_label)
        )
        unresolved_candidates: dict[
            tuple[Path, str, str, str],
            _UnresolvedSnapshotChildCandidate,
        ] = {}
        for subsection in section_payload.children:
            if subsection.kind is not IRNodeKind.SUBSECTION or not subsection.label:
                continue
            subsection_key = _norm_num_token(subsection.label)
            if subsection_key in target_labels or subsection_key in protected_subsection_labels:
                continue
            target_prefixes = {prefix for prefixes in target_prefixes_by_label.values() for prefix in prefixes}
            target_token_signatures = {
                token_signature
                for token_signatures in target_token_signatures_by_label.values()
                for token_signature in token_signatures
            }

            for child in subsection.children:
                child_text = _norm_text(child)
                if any(child_text in texts for texts in target_texts_by_label.values()):
                    continue
                carried_child_kind = child.kind in {
                    IRNodeKind.CONTENT,
                    IRNodeKind.PARAGRAPH,
                    IRNodeKind.WRAP_UP,
                }
                strict_prefix_labels = {
                    label
                    for label, texts in target_texts_by_label.items()
                    for target_text in texts
                    if target_text != child_text and len(child_text) >= 40 and target_text.startswith(child_text)
                }
                strict_target_prefix = bool(strict_prefix_labels)
                carried_target_text = (
                    strict_target_prefix
                    or (
                        include_content_prefix
                        and child.kind is IRNodeKind.CONTENT
                        and any(child_text.startswith(prefix) for prefix in target_prefixes)
                    )
                    or (carried_child_kind and _leading_token_signature(child_text) in target_token_signatures)
                )
                if carried_target_text and child_text:
                    subsection_path = tuple(section_path) + (
                        ("subsection", subsection.label),
                    )
                    _record_unresolved_snapshot_child_candidate(
                        unresolved_candidates,
                        target_path=subsection_path,
                        child_payload=child,
                        snapshot=latest_snapshot,
                        prior_owner=_latest_target_op_for_path(
                            lo_ops_out,
                            subsection_path,
                        ),
                    )
        for candidate in unresolved_candidates.values():
            _account_unresolved_snapshot_candidate(
                target_path=candidate.target_path,
                child_payload=candidate.child_payload,
                snapshot=candidate.snapshot,
                prior_owner=candidate.prior_owner,
                reason_code=(
                    "carried_target_similarity_origin_unproved"
                    if candidate.snapshot is not None
                    else "pending_snapshot_child_origin_unproved"
                ),
                consumer_rule_id="fi.carried_target_sibling_scan.v1",
                candidate_count=candidate.candidate_count,
            )
    def _relabel_subsection_payload(subsection: IRNode, label: str) -> IRNode:
        if subsection.label == label:
            return subsection
        return IRNode(
            kind=subsection.kind,
            label=label,
            text=subsection.text,
            attrs=dict(subsection.attrs),
            children=tuple(subsection.children),
        )

    def _explicit_subsection_group_snapshot_payload(
        section_path: Path,
        section_payload: IRNode,
    ) -> IRNode | None:
        """Materialize explicit subsection ops over the prior section snapshot.

        Sparse Finlex amendment bodies can serialize a section as
        ``subsection / omission / subsection...`` while the johtolause supplies
        the true target labels.  If the mutable replay fold kept the dense body
        labels, timeline export must prefer the elaborated source-owned
        subsection payloads over that lossy section observation.
        """
        nonlocal payload_is_complete_owner
        if section_payload.kind is not IRNodeKind.SECTION:
            return None
        if section_payload.attrs.get("lawvm_consumed_subsection_targets"):
            return None

        def _targets_current_section(rop: ResolvedOp) -> bool:
            section_label = rop.resolved_target_section_label or rop.target_norm
            if _norm_num_token(str(section_label or "")) != normalized_target_norm:
                return False
            rop_chapter = rop.resolved_target_scope_chapter_label
            if target_chapter and rop_chapter and _norm_num_token(rop_chapter) != _norm_num_token(target_chapter):
                return False
            rop_part = rop.resolved_target_scope_part_label
            if target_part and rop_part and _norm_num_token(rop_part) != _norm_num_token(target_part):
                return False
            return True

        section_group_rops = [rop for rop in group_rops if _targets_current_section(rop)]
        if not section_group_rops:
            return None

        def _account_same_target_payload_conflict(
            target_label: str,
            first: IRNode,
            second: IRNode,
        ) -> None:
            child_path = section_path + (("subsection", target_label),)
            prior_owner = _latest_target_op_for_path(lo_ops_out, child_path)
            latest_parent = _latest_section_snapshot_payload(
                section_path=section_path,
                replay_history_ops=lo_ops_out,
            )
            for candidate in (first, second):
                _account_unresolved_snapshot_candidate(
                    target_path=child_path,
                    child_payload=candidate,
                    snapshot=prior_owner or latest_parent,
                    prior_owner=prior_owner,
                    reason_code="same_target_structural_payload_conflict",
                    consumer_rule_id="fi.explicit_subsection_group_payload.v1",
                    candidate_count=2,
                )

        subsection_payloads: dict[str, IRNode] = {}
        pending_subsection_payloads: list[_PendingSubsectionSnapshotPayload] = []
        repealed_item_labels_by_subsection: dict[str, set[str]] = {}
        item_target_labels_by_subsection: dict[str, set[str]] = {}
        renumber_destinations: dict[str, str] = {}
        renumber_destination_labels = {
            _norm_num_token(destination_path[-1][1])
            for rop in section_group_rops
            if (destination_path := _resolved_destination_path_for_rop(rop)) and destination_path[-1][0] == "subsection"
        }
        whole_repealed_source_labels: set[str] = set()
        whole_subsection_targets: set[str] = set()
        has_insert = False
        has_item_scoped_ops = any(
            rop.resolved_target_subsection_label is not None and rop.resolved_target_item_label is not None
            for rop in section_group_rops
        )
        for rop in section_group_rops:
            if rop.effective_target_special in {"otsikko", "otsikko_edella"}:
                continue
            if rop.is_renumber_action and rop.targets_subsection_only():
                source_label = _norm_num_token(str(rop.resolved_target_subsection_label or "").strip())
                destination = rop.resolved_destination_address
                destination_label = ""
                if destination is not None:
                    destination_label = _norm_num_token(
                        next((label for kind, label in reversed(destination.path) if kind == "subsection"), "")
                    )
                if not source_label or not destination_label:
                    return None
                renumber_destinations[source_label] = destination_label
                amend_sub = rop.resolved_amend_sub_ir()
                if amend_sub is not None and amend_sub.kind is IRNodeKind.SUBSECTION:
                    relabelled = _relabel_subsection_payload(amend_sub, destination_label)
                    existing = subsection_payloads.get(destination_label)
                    if existing is not None and existing != relabelled:
                        _account_same_target_payload_conflict(
                            destination_label,
                            existing,
                            relabelled,
                        )
                        return None
                    subsection_payloads[destination_label] = relabelled
                    whole_subsection_targets.add(destination_label)
                continue
            if rop.is_repeal_action:
                if rop.resolved_target_subsection_label is not None and rop.resolved_target_item_label is not None:
                    target_label = _norm_num_token(str(rop.resolved_target_subsection_label or "").strip())
                    item_label = _normalize_snapshot_item_label(str(rop.resolved_target_item_label or "").strip())
                    if not target_label or not item_label:
                        return None
                    repealed_item_labels_by_subsection.setdefault(target_label, set()).add(item_label)
                    continue
                if has_item_scoped_ops and rop.targets_subsection_only():
                    # Whole-subsection repeals are emitted as explicit child
                    # tombstones after the section snapshot. They must not make
                    # item-scoped sibling payloads fall back to the stale live
                    # fold for the whole section.
                    continue
                if rop.targets_subsection_only():
                    target_label = _norm_num_token(str(rop.resolved_target_subsection_label or "").strip())
                    if target_label and target_label in renumber_destination_labels:
                        whole_repealed_source_labels.add(target_label)
                        continue
                else:
                    return None
            if not (rop.is_insert_action or rop.is_replace_action):
                return None
            targets_subsection_payload = rop.targets_subsection_only() or (
                rop.resolved_target_subsection_label is not None and rop.resolved_target_item_label is not None
            )
            if not targets_subsection_payload:
                return None
            target_label = str(rop.resolved_target_subsection_label or "").strip()
            target_norm = _norm_num_token(target_label)
            if not target_norm:
                return None
            item_label = str(rop.resolved_target_item_label or "").strip()
            item_norm = _normalize_snapshot_item_label(item_label)
            amend_sub = rop.resolved_amend_sub_ir()
            if item_norm and rop.muutos_ir is not None and rop.muutos_ir.kind is IRNodeKind.SECTION:
                scoped_amend_sub = next(
                    (
                        child
                        for child in rop.muutos_ir.children
                        if child.kind is IRNodeKind.SUBSECTION
                        and child.label
                        and _norm_num_token(child.label) == target_norm
                        and _find_amend_paragraph(item_norm, child, None) is not None
                    ),
                    None,
                )
                if scoped_amend_sub is not None and (
                    amend_sub is None or scoped_amend_sub != amend_sub
                ):
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_destructive_shape_loss_risk_pathology(
                                source_statute=op_source.statute_id,
                                target_unit_kind="section",
                                target_label=f"{normalized_target_norm} § {target_norm} mom {item_norm} kohta",
                                recovery_kind=RecoveryKind.SECTION_SNAPSHOT_SCOPED_ITEM_PAYLOAD_BIND,
                                live_sibling_count=sum(
                                    1
                                    for child in (amend_sub.children if amend_sub is not None else ())
                                    if child.kind is IRNodeKind.PARAGRAPH
                                ),
                                payload_sibling_count=sum(
                                    1
                                    for child in scoped_amend_sub.children
                                    if child.kind is IRNodeKind.PARAGRAPH
                                ),
                            )
                        )
                    amend_sub = scoped_amend_sub
            if amend_sub is None and item_norm:
                amend_item = _find_amend_paragraph(item_norm, None, rop.muutos_ir)
                if amend_item is not None:
                    amend_sub = IRNode(
                        kind=IRNodeKind.SUBSECTION,
                        label=target_norm,
                        children=(amend_item,),
                    )
            if amend_sub is None or amend_sub.kind is not IRNodeKind.SUBSECTION:
                return None
            relabelled = _relabel_subsection_payload(amend_sub, target_norm)
            target_already_rebased = has_recognizer(
                rop.provenance, RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE
            )
            pending_subsection_payloads.append(
                _PendingSubsectionSnapshotPayload(
                    target_norm=target_norm,
                    payload=relabelled,
                    is_insert_action=rop.is_insert_action,
                    has_item_target=bool(item_label),
                    item_norm=item_norm,
                    target_already_rebased=target_already_rebased,
                )
            )
            has_insert = has_insert or rop.is_insert_action

        for pending_payload in pending_subsection_payloads:
            effective_norm = pending_payload.target_norm
            relabelled = pending_payload.payload
            if not pending_payload.is_insert_action and not pending_payload.target_already_rebased:
                effective_norm = renumber_destinations.get(pending_payload.target_norm, pending_payload.target_norm)
            relabelled = _relabel_subsection_payload(relabelled, effective_norm)
            existing = subsection_payloads.get(effective_norm)
            if existing is not None and existing != relabelled:
                _account_same_target_payload_conflict(
                    effective_norm,
                    existing,
                    relabelled,
                )
                return None
            subsection_payloads[effective_norm] = relabelled
            if not pending_payload.has_item_target:
                whole_subsection_targets.add(effective_norm)
            else:
                item_target_labels_by_subsection.setdefault(effective_norm, set()).add(pending_payload.item_norm)

        single_sparse_whole_subsection_replace = (
            len(subsection_payloads) == 1
            and not renumber_destinations
            and not repealed_item_labels_by_subsection
            and not item_target_labels_by_subsection
            and len(section_group_rops) == 1
            and section_group_rops[0].is_replace_action
            and section_group_rops[0].targets_subsection_only()
            and section_group_rops[0].payload_completeness is not None
            and str(section_group_rops[0].payload_completeness.tail_policy or "").strip() == "preserve_unstated_tail"
        )
        if len(subsection_payloads) < 2 and not renumber_destinations and not single_sparse_whole_subsection_replace:
            has_item_payload = any(rop.resolved_target_item_label is not None for rop in section_group_rops)
            if not has_item_payload or not subsection_payloads:
                return None

        current_by_label = {
            _norm_num_token(child.label): child
            for child in section_payload.children
            if child.kind is IRNodeKind.SUBSECTION and child.label
        }
        if (
            not single_sparse_whole_subsection_replace
            and not repealed_item_labels_by_subsection
            and all(
                label in current_by_label
                and current_by_label[label] == subsection_payload
                for label, subsection_payload in subsection_payloads.items()
            )
        ):
            return None

        rebased_from_expired_temporary_snapshot = False
        latest = _latest_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=lo_ops_out,
        )

        def _labeled_descendant_addresses(node: IRNode) -> set[tuple[str, str]]:
            addresses: set[tuple[str, str]] = set()
            stack = list(node.children)
            while stack:
                child = stack.pop()
                if child.label:
                    addresses.add((child.kind.value, _norm_num_token(child.label)))
                stack.extend(child.children)
            return addresses

        def _live_section_is_safe_sparse_merge_base(
            latest_section: IRNode,
            live_section: IRNode,
        ) -> bool:
            touched_labels = set(subsection_payloads)
            latest_children = {
                _norm_num_token(child.label): child
                for child in latest_section.children
                if child.kind is IRNodeKind.SUBSECTION and child.label
            }
            live_children = {
                _norm_num_token(child.label): child
                for child in live_section.children
                if child.kind is IRNodeKind.SUBSECTION and child.label
            }
            if set(live_children) - set(latest_children):
                return False
            untouched_differences = 0
            for label, live_child in live_children.items():
                if label in touched_labels:
                    continue
                latest_child = latest_children.get(label)
                if latest_child is None:
                    return False
                if live_child == latest_child:
                    continue
                if _labeled_descendant_addresses(live_child) - _labeled_descendant_addresses(latest_child):
                    return False
                untouched_differences += 1
            if untouched_differences <= 1:
                return True
            current_effective = op_source.effective or op_source.enacted
            if not current_effective:
                return False
            for latest_child in latest_section.children:
                if latest_child.kind is not IRNodeKind.SUBSECTION or not latest_child.label:
                    continue
                child_label = _norm_num_token(latest_child.label)
                child_snapshot = _latest_snapshot_for_path(section_path + (("subsection", child_label),))
                if child_snapshot is None or child_snapshot.source is None:
                    continue
                child_expires = child_snapshot.source.expires or ""
                if not child_expires or current_effective < child_expires:
                    continue
                live_child = live_children.get(child_label)
                if live_child is not None and live_child != latest_child:
                    return True
            return False

        if latest is not None and latest.payload is not None and latest.payload.kind is IRNodeKind.SECTION:
            if latest.source is None:
                _account_unresolved_section_snapshot_source(
                    target_path=section_path,
                    snapshot=latest,
                    reason_code="latest_section_snapshot_source_missing",
                    consumer_rule_id="fi.section_snapshot_explicit_group_rebase.v1",
                )
                return None
            latest_expires = latest.source.expires or ""
            if latest_expires and op_source.effective and op_source.effective >= latest_expires:
                prior_resolution = _prior_non_temporary_section_snapshot_payload(
                    section_path=section_path,
                    replay_history_ops=lo_ops_out,
                    current_effective=op_source.effective,
                    base_ir=base_ir,
                    section_node_cache=base_section_node_cache,
                )
                if prior_resolution.unresolved_snapshot is not None:
                    _account_unresolved_section_snapshot_source(
                        target_path=section_path,
                        snapshot=prior_resolution.unresolved_snapshot,
                        reason_code="prior_section_snapshot_source_missing",
                        consumer_rule_id="fi.section_snapshot_explicit_group_rebase.v1",
                    )
                    return None
                base_section = (
                    prior_resolution.payload
                    if prior_resolution.payload is not None
                    else latest.payload
                )
                rebased_from_expired_temporary_snapshot = (
                    prior_resolution.payload is not None
                )
            else:
                base_section = latest.payload
            if single_sparse_whole_subsection_replace and latest_expires == "" and section_payload != latest.payload:
                live_path = state.find_section_path(
                    normalized_target_norm,
                    target_chapter,
                    target_part,
                )
                live_payload = _tops.resolve(state.ir, live_path) if live_path is not None else None
                if (
                    live_payload is not None
                    and live_payload.kind is IRNodeKind.SECTION
                    and not any(child.kind is IRNodeKind.OMISSION for child in live_payload.children)
                    and _live_section_is_safe_sparse_merge_base(
                        latest.payload,
                        live_payload,
                    )
                ):
                    base_section = live_payload
        else:
            base_section = _section_node_from_base_ir(
                base_ir,
                section_path,
                base_section_node_cache,
                base_provision_index,
            )
        if base_section is None or base_section.kind is not IRNodeKind.SECTION:
            return None

        current_children = list(section_payload.children)
        first_current_subsection = next(
            (idx for idx, child in enumerate(current_children) if child.kind is IRNodeKind.SUBSECTION),
            len(current_children),
        )
        if any(
            child.kind not in {IRNodeKind.SUBSECTION, IRNodeKind.OMISSION}
            for child in current_children[first_current_subsection:]
        ):
            return None
        current_prefix_children = [
            child for child in current_children[:first_current_subsection] if child.kind is not IRNodeKind.OMISSION
        ]

        def _subsection_covers_item_payloads(
            current_subsection: IRNode,
            item_payloads: dict[str, IRNode],
        ) -> bool:
            if not item_payloads:
                return False
            current_items = {
                _normalize_snapshot_item_label(child.label): child
                for child in current_subsection.children
                if child.kind is IRNodeKind.PARAGRAPH and child.label
            }
            for item_label, payload_item in item_payloads.items():
                current_item = current_items.get(item_label)
                if current_item is None:
                    return False
                payload_subitems = {
                    _normalize_snapshot_item_label(child.label): child
                    for child in payload_item.children
                    if child.kind is IRNodeKind.SUBPARAGRAPH and child.label
                }
                if not payload_subitems:
                    if payload_item != current_item:
                        return False
                    continue
                current_subitems = {
                    _normalize_snapshot_item_label(child.label): child
                    for child in current_item.children
                    if child.kind is IRNodeKind.SUBPARAGRAPH and child.label
                }
                for subitem_label, payload_subitem in payload_subitems.items():
                    if current_subitems.get(subitem_label) != payload_subitem:
                        return False
            return True

        base_by_label: dict[str, IRNode] = {}
        for child in base_section.children:
            if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                continue
            source_label = _norm_num_token(child.label)
            if source_label in whole_repealed_source_labels:
                continue
            destination_label = renumber_destinations.get(source_label, source_label)
            base_by_label[destination_label] = _relabel_subsection_payload(child, destination_label)
        final_payloads: dict[str, IRNode] = {}
        used_flattened_item_payload = False
        flattened_item_payload_count = 0
        touched_labels = sorted(
            set(subsection_payloads) | set(repealed_item_labels_by_subsection),
            key=default_label_sort_key,
        )
        for label in touched_labels:
            subsection_payload = subsection_payloads.get(label)
            if subsection_payload is not None and label in whole_subsection_targets:
                final_payloads[label] = subsection_payload
                continue
            base_subsection = base_by_label.get(label)
            if base_subsection is None:
                if subsection_payload is not None:
                    final_payloads[label] = subsection_payload
                continue
            payload_items: dict[str, IRNode] = {}
            if subsection_payload is not None:
                payload_items = {
                    _normalize_snapshot_item_label(child.label): child
                    for child in subsection_payload.children
                    if child.kind is IRNodeKind.PARAGRAPH and child.label
                }
            if not payload_items:
                item_labels = {
                    _normalize_snapshot_item_label(str(rop.resolved_target_item_label or "").strip())
                    for rop in section_group_rops
                    if _norm_num_token(str(rop.resolved_target_subsection_label or "").strip()) == label
                    and rop.resolved_target_item_label
                }
                for item_label in item_labels:
                    flattened_item = _find_amend_paragraph(item_label, subsection_payload, None)
                    if flattened_item is None or not flattened_item.label:
                        continue
                    payload_items[_normalize_snapshot_item_label(flattened_item.label)] = flattened_item
                    used_flattened_item_payload = True
                    flattened_item_payload_count += 1
            repealed_items = (repealed_item_labels_by_subsection[label] if label in repealed_item_labels_by_subsection else set())
            if not payload_items and not repealed_items:
                assert subsection_payload is not None
                final_payloads[label] = subsection_payload
                continue
            if not repealed_items and label in item_target_labels_by_subsection and label in current_by_label:
                current_subsection = current_by_label[label]
                if _subsection_covers_item_payloads(current_subsection, payload_items):
                    final_payloads[label] = current_subsection
                    if source_pathologies_out is not None:
                        source_pathologies_out.append(
                            build_destructive_shape_loss_risk_pathology(
                                source_statute=op_source.statute_id,
                                target_unit_kind="section",
                                target_label=normalized_target_norm,
                                recovery_kind=RecoveryKind.SECTION_SNAPSHOT_ITEM_PAYLOAD_FOLD_MERGE,
                                live_sibling_count=sum(
                                    1 for child in current_subsection.children if child.kind is IRNodeKind.PARAGRAPH
                                ),
                                payload_sibling_count=len(payload_items),
                            )
                        )
                    continue
            first_base_item = next(
                (idx for idx, child in enumerate(base_subsection.children) if child.kind is IRNodeKind.PARAGRAPH),
                len(base_subsection.children),
            )
            base_prefix = list(base_subsection.children[:first_base_item])
            base_tail = [
                child
                for child in base_subsection.children[first_base_item:]
                if child.kind is not IRNodeKind.PARAGRAPH
            ]
            base_items = {
                _norm_num_token(child.label): child
                for child in base_subsection.children
                if child.kind is IRNodeKind.PARAGRAPH and child.label
            }
            merged_item_labels = sorted(
                (set(base_items) | set(payload_items)) - repealed_items,
                key=default_label_sort_key,
            )
            final_payloads[label] = IRNode(
                kind=base_subsection.kind,
                label=base_subsection.label,
                text=base_subsection.text,
                attrs=dict(base_subsection.attrs),
                children=tuple(
                    base_prefix
                    + [payload_items.get(item_label) or base_items[item_label] for item_label in merged_item_labels]
                    + base_tail
                ),
            )
        merged_labels = sorted(set(base_by_label) | set(subsection_payloads), key=default_label_sort_key)
        merged_subsections = [final_payloads.get(label) or base_by_label[label] for label in merged_labels]
        if used_flattened_item_payload and source_pathologies_out is not None:
            source_pathologies_out.append(
                build_destructive_shape_loss_risk_pathology(
                    source_statute=op_source.statute_id,
                    target_unit_kind="section",
                    target_label=normalized_target_norm,
                    recovery_kind=RecoveryKind.SECTION_SNAPSHOT_FLATTENED_ITEM_PAYLOAD_MERGE,
                    live_sibling_count=sum(
                        1
                        for child in base_section.children
                        if child.kind is IRNodeKind.SUBSECTION
                        for grandchild in child.children
                        if grandchild.kind is IRNodeKind.PARAGRAPH
                    ),
                    payload_sibling_count=sum(
                        1
                        for subsection_payload in subsection_payloads.values()
                        for child in subsection_payload.children
                        if child.kind is IRNodeKind.PARAGRAPH
                    )
                    + flattened_item_payload_count,
                )
            )
        if single_sparse_whole_subsection_replace and source_pathologies_out is not None:
            source_pathologies_out.append(
                build_destructive_shape_loss_risk_pathology(
                    source_statute=op_source.statute_id,
                    target_unit_kind="section",
                    target_label=normalized_target_norm,
                    recovery_kind=RecoveryKind.SECTION_SNAPSHOT_SINGLE_SUBSECTION_SPARSE_MERGE,
                    live_sibling_count=sum(1 for child in base_section.children if child.kind is IRNodeKind.SUBSECTION),
                    payload_sibling_count=len(subsection_payloads),
                )
            )
        merged_section = IRNode(
            kind=section_payload.kind,
            label=section_payload.label,
            text=section_payload.text,
            attrs=dict(section_payload.attrs),
            children=tuple(current_prefix_children + merged_subsections),
        )
        if single_sparse_whole_subsection_replace and rebased_from_expired_temporary_snapshot:
            payload_is_complete_owner = True
        _account_shifted_expired_temporary_subsection_candidates(
            section_path,
            merged_section,
        )
        return merged_section

    def _whole_target_renumber_without_payload() -> bool:
        if payload is not None:
            return False
        if target_unit_kind not in {"section", "chapter", "part"}:
            return False
        return any(rop.is_renumber_action and rop.targets_whole_unit(target_unit_kind) for rop in group_rops)

    def _all_group_ops_are_repeal() -> bool:
        return bool(group_rops) and all(rop.is_repeal_action for rop in group_rops)

    def _moved_from_chapter() -> str | None:
        seen: list[str] = []
        for rop in group_rops:
            typed_chapter = str(rop.body_chapter_move_from or "").strip()
            if typed_chapter and typed_chapter not in seen:
                seen.append(typed_chapter)
        return seen[0] if len(seen) == 1 else None

    def _empty_container_insert_without_payload() -> bool:
        return (
            payload is None
            and target_unit_kind in {"chapter", "part"}
            and bool(group_rops)
            and all(rop.is_insert_action for rop in group_rops)
        )

    def _bind_container_path_in_tree(tree: IRNode, kind_name: str) -> _ContainerSnapshotBinding:
        """Bind one chapter or part, applying ``target_part`` and refusing duplicates.

        Snapshot labels are not identities: two containers may carry the same
        label under different parents. ``tree_ops.find`` would keep whichever
        container is first in DFS order. This census does not.
        """

        kind_enum = _container_kind_for_name(kind_name)
        label_keys = {
            normalized_label_key(label)
            for label in _candidate_lookup_labels()
            if label
        }
        found: list[Path] = []

        def walk(node: IRNode, prefix: Path) -> None:
            for child in node.children:
                child_path = prefix + ((_kind_str(child.kind), child.label or ""),)
                kind_matches = (
                    kind_enum is not None
                    and child.kind is kind_enum
                    or kind_enum is None
                    and _kind_str(child.kind) == kind_name
                )
                label = child.label or ""
                if kind_matches and label and (
                    normalized_label_key(label) in label_keys
                    or _norm_num_token(label) == normalized_target_norm
                ):
                    # Identical address tuples are still distinct nodes.
                    # ``resolve`` would return the first of them.
                    found.append(child_path)
                walk(child, child_path)

        walk(tree, ())
        scoped = tuple(found)
        if target_part:
            scoped = tuple(
                path for path in scoped if path_matches_part_scope(path, target_part)
            )
        if len(scoped) == 1:
            return _ContainerSnapshotBinding(binding_status="unique", path=scoped[0])
        if len(scoped) > 1:
            return _ContainerSnapshotBinding(binding_status="ambiguous")
        if target_part and found:
            return _ContainerSnapshotBinding(binding_status="part_mismatch")
        return _ContainerSnapshotBinding(binding_status="missing")

    def _lookup_container_path_in_tree(tree: IRNode, kind_name: str) -> Path | None:
        binding = _bind_container_path_in_tree(tree, kind_name)
        return binding.path if binding.binding_status == "unique" else None

    def _refuse_container_snapshot(binding_status: str) -> None:
        nonlocal container_snapshot_refusal
        if binding_status in {"ambiguous", "part_mismatch"}:
            container_snapshot_refusal = binding_status

    base_resolved_path_cache: tuple[bool, Path | None] = (False, None)

    def _base_resolved_path() -> Path | None:
        nonlocal base_resolved_path_cache
        if base_resolved_path_cache[0]:
            return base_resolved_path_cache[1]
        if base_ir is None:
            base_resolved_path_cache = (True, None)
            return None
        if hinted_path is not None:
            hinted_node = _tops.resolve(base_ir, hinted_path)
            expected_kind = (
                IRNodeKind.SECTION
                if target_unit_kind == "section"
                else IRNodeKind.CHAPTER
                if target_unit_kind == "chapter"
                else IRNodeKind.PART
                if target_unit_kind == "part"
                else None
            )
            if hinted_node is not None and (expected_kind is None or hinted_node.kind is expected_kind):
                base_resolved_path_cache = (True, _timeline_path(hinted_path))
                return base_resolved_path_cache[1]
        if target_unit_kind == "section":
            if target_part:
                part_path = _tops.find(base_ir, "part", target_part)
                part_node = _tops.resolve(base_ir, part_path) if part_path is not None else None
                if part_path is not None and part_node is not None:
                    if target_chapter:
                        chapter_path = _tops.find(part_node, "chapter", target_chapter)
                        chapter_node = _tops.resolve(part_node, chapter_path) if chapter_path is not None else None
                        if chapter_path is not None and chapter_node is not None:
                            section_path = _tops.find(chapter_node, "section", normalized_target_norm)
                            raw_path = (
                                _tops._as_path(part_path) + _tops._as_path(chapter_path) + _tops._as_path(section_path)
                                if section_path is not None
                                else None
                            )
                        else:
                            raw_path = None
                    else:
                        section_path = _tops.find(part_node, "section", normalized_target_norm)
                        raw_path = (
                            _tops._as_path(part_path) + _tops._as_path(section_path)
                            if section_path is not None
                            else None
                        )
                else:
                    raw_path = None
            else:
                raw_path = _tops.find(
                    base_ir,
                    "section",
                    normalized_target_norm,
                    scope_kind="chapter" if target_chapter else None,
                    scope_label=target_chapter,
                    label_index=base_provision_index,
                )
        elif target_unit_kind == "chapter":
            raw_path = _lookup_container_path_in_tree(base_ir, "chapter")
        elif target_unit_kind == "part":
            raw_path = _lookup_container_path_in_tree(base_ir, "part")
        else:
            raw_path = None
        base_resolved_path_cache = (
            True,
            _timeline_path(_tops._as_path(raw_path)) if raw_path else None,
        )
        return base_resolved_path_cache[1]

    def _base_section_payload_for_complete_replacement() -> IRNode | None:
        if base_ir is None or target_unit_kind != "section":
            return None
        if base_provision_index is None:
            return None
        base_path = _base_resolved_path()
        base_node = _tops.resolve(base_ir, base_path) if base_path is not None else None
        if base_node is not None and base_node.kind is IRNodeKind.SECTION:
            return base_node
        base_matches = (base_provision_index[("section", normalized_label_key(normalized_target_norm))] if ("section", normalized_label_key(normalized_target_norm)) in base_provision_index else [])
        if len(base_matches) != 1:
            return None
        unique_base_node = _tops.resolve(base_ir, base_matches[0])
        return (
            unique_base_node if unique_base_node is not None and unique_base_node.kind is IRNodeKind.SECTION else None
        )

    def _latest_scoped_section_snapshot_path() -> Path | None:
        if target_unit_kind != "section" or not target_chapter:
            return None
        candidates: list[Path] = []
        for lo in reversed(lo_ops_out):
            if lo.target.special is not None:
                continue
            path = lo.target.path
            if not path or path[-1][0] != "section":
                continue
            labels = {kind: label for kind, label in path if label}
            if _norm_num_token(labels.get("section", "")) != normalized_target_norm:
                continue
            if _norm_num_token(labels.get("chapter", "")) != _norm_num_token(target_chapter):
                continue
            if target_part and _norm_num_token(labels.get("part", "")) != _norm_num_token(target_part):
                continue
            if path not in candidates:
                candidates.append(path)
        if not candidates:
            return None
        if target_part:
            return candidates[0]
        candidate_parts = {next((label for kind, label in candidate if kind == "part"), "") for candidate in candidates}
        return candidates[0] if len(candidate_parts) == 1 else None

    def _unique_prior_section_snapshot_path() -> Path | None:
        if target_unit_kind != "section" or target_chapter or target_part:
            return None
        if not _group_has_descendant_scoped_snapshot_mutations(group_rops):
            return None
        candidates: list[Path] = []
        for lo in reversed(lo_ops_out):
            if lo.target.special is not None:
                continue
            path = lo.target.path
            if not path or path[-1][0] != "section":
                continue
            if _norm_num_token(path[-1][1]) != normalized_target_norm:
                continue
            if path not in candidates:
                candidates.append(path)
        if len(candidates) != 1:
            return None
        return candidates[0]

    def _base_container_payload() -> IRNode | None:
        if base_ir is None or target_unit_kind not in {"chapter", "part"}:
            return None
        kind_name = "chapter" if target_unit_kind == "chapter" else "part"
        raw_path = _lookup_container_path_in_tree(base_ir, kind_name)
        if raw_path is None:
            return None
        return _tops.resolve(base_ir, raw_path)

    def _current_container_payload() -> IRNode | None:
        if target_unit_kind not in {"chapter", "part"}:
            return None
        kind_name = "chapter" if target_unit_kind == "chapter" else "part"
        raw_path = _lookup_container_path_in_tree(state.ir, kind_name)
        if raw_path is None:
            return None
        return _tops.resolve(state.ir, raw_path)

    def _scoped_commencement_replay_owned_address() -> bool:
        """True when a scoped commencement updates a replay-introduced address.

        Finland scoped section commencements rewrite the effective date on the
        emitted snapshot op to the section-specific start date while the
        amendment itself still has an earlier statute-level effective date.
        When such an update targets a section/subsection that does not exist in
        the original base statute but does already exist in replay history,
        timeline compilation must keep the snapshot on the INSERT rail. A
        REPLACE at an address introduced only by earlier replay snapshots can be
        dropped from the exact-address timeline lane.
        """
        if target_unit_kind != "section":
            return False
        if source_effective_date is None:
            return False
        effective_iso = source_effective_date.isoformat()
        if not op_source.effective or op_source.effective == effective_iso:
            return False
        if not resolved_path:
            return False
        return _base_resolved_path() is None and _timeline_target_exists_for_snapshot(
            tuple(resolved_path),
            replay_history_ops=lo_ops_out,
            base_ir=base_ir,
            before_effective=op_source.effective,
        )

    hinted_path = _valid_target_group_path_hint(
        state,
        target_unit_kind,
        target_norm,
        target_chapter,
        target_part,
        path_hint,
    )
    prior_timeline_path = _unique_prior_section_snapshot_path()
    raw_path_from_timeline = False
    if hinted_path is not None:
        emitted_path = prior_timeline_path or _project_snapshot_path(hinted_path)
        if emitted_path is None:
            emitted_path = path_hint
        if emitted_path is not None:
            payload = _tops.resolve(state.ir, emitted_path)
            if payload is None:
                payload = _tops.resolve(state.ir, hinted_path)
        else:
            payload = None
        if payload is not None and emitted_path is not None:
            resolved_path = _timeline_path(emitted_path)
    elif target_unit_kind == "section":
        raw_path = _prefer_unique_substantive_section_path_over_placeholder(
            state,
            target_norm=normalized_target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            raw_path=state.find_section_path(
                normalized_target_norm, target_chapter, target_part
            ),
        )
        if prior_timeline_path is not None:
            raw_path = prior_timeline_path
            raw_path_from_timeline = True
        if not raw_path and _whole_target_repeal():
            # The REPEAL op already removed the section from the IR before this
            # snapshot is called.  Scan the accumulated lo_ops_out in reverse to
            # find the most-recent snapshot for this section in the correct
            # chapter scope — that path IS the canonical timeline address for
            # the tombstone.  Avoids misrouting to a homonymous section in a
            # different chapter (e.g. part:6/chapter:21/section:8a when the
            # repeal targets part:1/chapter:1/section:8a).
            for _prev_lo in reversed(lo_ops_out):
                if _prev_lo.target.special is not None:
                    continue
                if not _prev_lo.target.path or _prev_lo.target.path[-1][0] != "section":
                    continue
                if _norm_num_token(_prev_lo.target.path[-1][1]) != normalized_target_norm:
                    continue
                if target_chapter:
                    _prev_chapters = [seg[1] for seg in _prev_lo.target.path if seg[0] == "chapter"]
                    if _prev_chapters and _prev_chapters[-1] != target_chapter:
                        continue
                raw_path = _prev_lo.target.path
                break
        if not raw_path and not target_chapter:
            raw_path = _unique_global_section_path(normalized_target_norm)
        if not raw_path and target_chapter and not target_part:
            raw_path = _latest_scoped_section_snapshot_path()
            raw_path_from_timeline = raw_path is not None
        if not raw_path and target_chapter and not target_part:
            # Explicit chapter scope outranks homonymous global fallback.  The
            # mutable replay fold can lose a base section before a later
            # source-direct subsection replacement, but the timeline address is
            # still the scoped base address, not an unrelated unique live section.
            _is_non_insert = group_rops and all(not rop.is_insert_action for rop in group_rops)
            if _is_non_insert:
                raw_path = _base_resolved_path()
                raw_path_from_timeline = False
        if not raw_path and resolved_path is None and target_chapter and not target_part:
            # Cross-chapter/root-level unique global fallback: Finnish amendments
            # sometimes group sections under a chapter heading (e.g. "5 luku") that
            # differs from where the section actually lives in the live statute
            # (e.g. root hcontainer level). For REPLACE/REPEAL ops, apply the same
            # cross-chapter fallback as apply_policy.py.
            # Guard: skip if target_part is set — a part mismatch is an authoritative
            # scoping signal that must not be bypassed.
            _is_non_insert = group_rops and all(not rop.is_insert_action for rop in group_rops)
            if _is_non_insert:
                raw_path = _unique_global_section_path(normalized_target_norm)
                raw_path_from_timeline = False
        if raw_path:
            emitted_path = raw_path if raw_path_from_timeline else (_project_snapshot_path(raw_path) or raw_path)
            payload = _tops.resolve(state.ir, emitted_path)
            if payload is None:
                payload = _tops.resolve(state.ir, raw_path)
            if payload is not None or raw_path_from_timeline:
                resolved_path = _timeline_path(emitted_path)
            elif _whole_target_repeal():
                # Section was already removed from the IR by the REPEAL op.
                # Anchor the tombstone to the path where the section previously
                # lived, even though payload cannot be resolved from current IR.
                resolved_path = _timeline_path(emitted_path)
        if resolved_path is None and target_chapter and not target_part:
            raw_path = _latest_scoped_section_snapshot_path()
            raw_path_from_timeline = raw_path is not None
            if raw_path:
                emitted_path = raw_path
                payload = _tops.resolve(state.ir, emitted_path)
                if payload is None:
                    payload = _tops.resolve(state.ir, raw_path)
                if payload is None and base_ir is not None:
                    payload = _tops.resolve(base_ir, raw_path)
                if payload is not None or raw_path_from_timeline:
                    resolved_path = _timeline_path(emitted_path)
    elif target_unit_kind == "chapter":
        chapter_binding = _bind_container_path_in_tree(state.ir, "chapter")
        _refuse_container_snapshot(chapter_binding.binding_status)
        raw_path = chapter_binding.path if chapter_binding.binding_status == "unique" else None
        if raw_path:
            emitted_path = _project_snapshot_path(raw_path) or raw_path
            payload = _tops.resolve(state.ir, emitted_path)
            if payload is None:
                payload = _tops.resolve(state.ir, raw_path)
            if payload is not None:
                resolved_path = _timeline_path(emitted_path)
    elif target_unit_kind == "part":
        part_binding = _bind_container_path_in_tree(state.ir, "part")
        _refuse_container_snapshot(part_binding.binding_status)
        raw_path = part_binding.path if part_binding.binding_status == "unique" else None
        if raw_path:
            emitted_path = _project_snapshot_path(raw_path) or raw_path
            payload = _tops.resolve(state.ir, emitted_path)
            if payload is None:
                payload = _tops.resolve(state.ir, raw_path)
            if payload is not None:
                resolved_path = _timeline_path(emitted_path)

    if payload is None and not _all_group_ops_are_repeal():
        if target_unit_kind == "section" and _group_has_descendant_scoped_snapshot_mutations(group_rops):
            live_raw_path = state.find_section_path(
                normalized_target_norm,
                target_chapter,
                target_part,
            )
            if payload is None and live_raw_path is not None:
                live_payload = _tops.resolve(state.ir, live_raw_path)
                if live_payload is not None:
                    payload = live_payload
                    if resolved_path is None:
                        emitted_path = _project_snapshot_path(live_raw_path) or live_raw_path
                        resolved_path = _timeline_path(emitted_path)
            if payload is None and resolved_path is not None:
                for rop in group_rops:
                    source_payload = rop.muutos_ir
                    if source_payload is None or source_payload.kind is not IRNodeKind.SECTION:
                        continue
                    if source_payload.label and _norm_num_token(source_payload.label) != normalized_target_norm:
                        continue
                    payload = source_payload
                    payload_from_muutos_ir = True
                    break
        if payload is None:
            expected_kind = _group_payload_kind()
            if expected_kind is not None:
                for rop in group_rops:
                    if rop.muutos_ir is None or _kind_str(rop.muutos_ir.kind) != expected_kind:
                        continue
                    if rop.muutos_ir.label and _norm_num_token(rop.muutos_ir.label) != normalized_target_norm:
                        continue
                    if _group_has_descendant_scoped_snapshot_mutations(group_rops):
                        continue
                    payload = rop.muutos_ir
                    payload_from_muutos_ir = True
                    break

    if resolved_path is None:
        if target_unit_kind == "section":
            raw_candidates = [normalized_target_norm]
            if target_norm not in raw_candidates:
                raw_candidates.insert(0, target_norm)
            for label in raw_candidates:
                raw_path_from_timeline = False
                raw_path = state.find_section_path(label, target_chapter, target_part)
                prior_timeline_path = _unique_prior_section_snapshot_path()
                if prior_timeline_path is not None:
                    raw_path = prior_timeline_path
                    raw_path_from_timeline = True
                if not raw_path and not target_chapter:
                    raw_path = _unique_global_section_path(label)
                if not raw_path and target_chapter and not target_part:
                    raw_path = _latest_scoped_section_snapshot_path()
                    raw_path_from_timeline = raw_path is not None
                if not raw_path and target_chapter and not target_part:
                    _is_non_insert = group_rops and all(not rop.is_insert_action for rop in group_rops)
                    if _is_non_insert:
                        raw_path = _base_resolved_path()
                        raw_path_from_timeline = False
                if not raw_path and target_chapter and not target_part:
                    _is_non_insert = group_rops and all(not rop.is_insert_action for rop in group_rops)
                    if _is_non_insert:
                        raw_path = _unique_global_section_path(label)
                        raw_path_from_timeline = False
                if raw_path:
                    emitted_path = (
                        raw_path if raw_path_from_timeline else (_project_snapshot_path(raw_path) or raw_path)
                    )
                    payload = _tops.resolve(state.ir, emitted_path)
                    if payload is None:
                        payload = _tops.resolve(state.ir, raw_path)
                    if payload is not None or raw_path_from_timeline:
                        resolved_path = _timeline_path(emitted_path)
                        break
            if resolved_path is None and target_chapter and not target_part:
                raw_path = _latest_scoped_section_snapshot_path()
                raw_path_from_timeline = raw_path is not None
                if raw_path:
                    emitted_path = raw_path
                    payload = _tops.resolve(state.ir, emitted_path)
                    if payload is None:
                        payload = _tops.resolve(state.ir, raw_path)
                    if payload is None and base_ir is not None:
                        payload = _tops.resolve(base_ir, raw_path)
                    if payload is not None or raw_path_from_timeline:
                        resolved_path = _timeline_path(emitted_path)
        elif container_snapshot_refusal is not None:
            pass
        else:
            kind_name = "chapter" if target_unit_kind == "chapter" else "part"
            fallback_binding = _bind_container_path_in_tree(state.ir, kind_name)
            _refuse_container_snapshot(fallback_binding.binding_status)
            raw_path = fallback_binding.path if fallback_binding.binding_status == "unique" else None
            if raw_path:
                emitted_path = _project_snapshot_path(raw_path) or raw_path
                payload = _tops.resolve(state.ir, emitted_path)
                if payload is None:
                    payload = _tops.resolve(state.ir, raw_path)
                if payload is not None:
                    resolved_path = _timeline_path(emitted_path)
            if resolved_path is None and container_snapshot_refusal is None:
                resolved_path = _base_resolved_path()

    if resolved_path is None:
        if (
            payload is not None
            and payload_from_muutos_ir
            and target_unit_kind == "section"
            and action is StructuralAction.REPLACE
            and group_rops
            and all(rop.is_replace_action for rop in group_rops)
            and not _whole_target_repeal()
        ):
            return
        resolved_path = ()
        if target_unit_kind == "section":
            snapshot_chapter = target_chapter
            if snapshot_chapter is None:
                unique_chapter = _unique_section_chapter(
                    state,
                    normalized_target_norm,
                    part_label=target_part,
                )
                if (
                    unique_chapter is not None
                    and state.find_section_path(
                        normalized_target_norm,
                        unique_chapter,
                        target_part,
                    )
                    is not None
                ):
                    snapshot_chapter = unique_chapter
                if snapshot_chapter is None:
                    snapshot_chapter = infer_letter_suffix_section_chapter_from_stem_host(
                        state,
                        normalized_target_norm,
                        part_label=target_part,
                    )
            if target_part:
                resolved_path = resolved_path + (("part", target_part),)
            if snapshot_chapter and not _use_root_address_for_pseudo_chapter_section():
                resolved_path = resolved_path + (("chapter", snapshot_chapter),)
            resolved_path = resolved_path + (("section", normalized_target_norm),)
        elif target_unit_kind == "chapter":
            resolved_path = resolved_path + (("chapter", normalized_target_norm),)
        elif target_unit_kind == "part":
            resolved_path = resolved_path + (("part", normalized_target_norm),)
        else:
            return

    if target_unit_kind in {"chapter", "part"}:
        # A destination path or path hint can already have resolved to the
        # first DFS container. Re-bind here so that result is not emitted.
        container_binding = _bind_container_path_in_tree(state.ir, target_unit_kind)
        if container_binding.binding_status in {"ambiguous", "part_mismatch"}:
            _refuse_container_snapshot(container_binding.binding_status)
            resolved_path = None
            payload = None
        elif container_binding.binding_status == "unique" and container_binding.path is not None:
            bound_matches_scope = resolved_path is not None and (
                not target_part or path_matches_part_scope(resolved_path, target_part)
            )
            if not bound_matches_scope:
                bound_payload = _tops.resolve(state.ir, container_binding.path)
                if bound_payload is not None:
                    payload = bound_payload
                    resolved_path = _timeline_path(container_binding.path)

    if container_snapshot_refusal is not None and target_unit_kind in {"chapter", "part"}:
        reason_code = (
            _CONTAINER_SNAPSHOT_AMBIGUOUS_RULE_ID
            if container_snapshot_refusal == "ambiguous"
            else _CONTAINER_SNAPSHOT_PART_MISMATCH_RULE_ID
        )
        if findings_out is not None:
            findings_out.append(
                Finding(
                    kind="APPLY.OP_SKIPPED_WITNESSED",
                    role="observation",
                    stage="apply",
                    blocking=False,
                    source_statute=op_source.statute_id,
                    detail={
                        "message": (
                            "Chapter or part snapshot refused an ambiguous or "
                            "part-mismatched container instead of binding the "
                            "first same-label container."
                        ),
                        "rule_id": reason_code,
                        "reason_code": reason_code,
                        "failure_reason": (
                            f"{target_unit_kind}:{target_norm} snapshot target "
                            f"refused ({reason_code})"
                        ),
                        "target_unit_kind": target_unit_kind,
                        "target_norm": target_norm,
                        "target_part": target_part or "",
                        "op_id": _snapshot_op_id(target_unit_kind, target_norm),
                    },
                )
            )
        return

    # Only a refused container binding clears the path; that refusal returned
    # above, so every later read sees the bound or constructed path.
    assert resolved_path is not None

    if payload is None and _whole_target_repeal():
        if target_unit_kind == "section":
            sec1_fallback_repeal = any(rop.uses_sec1_body_johto_fallback for rop in group_rops)
            base_path = None
            if base_ir is not None:
                base_path = _tops.find(
                    base_ir,
                    "section",
                    target_norm,
                    scope_kind="chapter" if target_chapter else None,
                    scope_label=target_chapter,
                )
            if base_path is not None:
                resolved_path = _timeline_path(_tops._as_path(base_path))
                payload = _build_repeal_placeholder_from_label_ir(
                    target_norm,
                    op_source.statute_id,
                    source_issue_date,
                    op_source.title,
                )
            elif sec1_fallback_repeal:
                action = StructuralAction.REPEAL
            else:
                payload = _build_repeal_placeholder_from_label_ir(
                    target_norm,
                    op_source.statute_id,
                    source_issue_date,
                    op_source.title,
                )
        elif target_unit_kind in {"chapter", "part"}:
            action = StructuralAction.REPEAL

    if payload is None and _whole_target_renumber_without_payload():
        action = StructuralAction.REPEAL

    if payload is None and _all_group_ops_are_repeal():
        action = StructuralAction.REPEAL

    if _empty_container_insert_without_payload():
        if resolved_path:
            payload = _tops.resolve(state.ir, resolved_path)
            if payload is None and base_ir is not None:
                payload = _tops.resolve(base_ir, resolved_path)
        if payload is None:
            return

    if payload is None and action == StructuralAction.REPLACE and target_unit_kind in {"chapter", "part"}:
        _base_path = _base_resolved_path()
        if _base_path is None:
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_container_replace_target_absent_pathology(
                        source_statute=op_source.statute_id,
                        target_unit_kind=target_unit_kind,
                        target_section=target_norm,
                        target_chapter=target_chapter or "",
                        has_payload=False,
                    )
                )
            return

    # When a chapter/part snapshot is creating a brand-new container relative
    # to the base statute, timeline compilation must see an INSERT so the
    # container becomes a real executable address instead of being dropped by
    # the "replace target must already exist" guard.
    #
    # Guard: if replay history already owns this container address, keep the
    # snapshot as REPLACE. Historically-added chapters can later be wholly
    # replaced, and downgrading those waves to INSERT suppresses the child
    # repeal snapshots needed to retire stale descendants from PIT products.
    if (
        payload is not None
        and action is StructuralAction.REPLACE
        and target_unit_kind in {"chapter", "part"}
        and _base_resolved_path() is None
        and not _timeline_target_exists_for_snapshot(
            tuple(resolved_path),
            replay_history_ops=lo_ops_out,
            base_ir=base_ir,
        )
    ):
        action = StructuralAction.INSERT

    if (
        target_unit_kind == "section"
        and target_chapter
        and len(state.provision_index[("section", normalized_label_key(normalized_target_norm))] if ("section", normalized_label_key(normalized_target_norm)) in state.provision_index else []) == 1
    ):
        current_path = tuple(resolved_path)
        prior_path: tuple[tuple[str, str], ...] | None = None
        for lo in reversed(lo_ops_out):
            if lo.target.special is not None:
                continue
            if not lo.target.path or lo.target.path[-1] != ("section", target_norm):
                continue
            if lo.target.path == current_path:
                continue
            prior_path = lo.target.path
            break
        if prior_path is None and base_ir is not None:
            base_raw_path = _tops.find(
                base_ir,
                "section",
                target_norm,
                label_index=base_provision_index,
            )
            if base_raw_path is not None:
                base_path = tuple(_timeline_path(base_raw_path))
                if base_path != current_path:
                    prior_path = base_path
        if prior_path is not None and _tops.resolve(state.ir, prior_path) is not None:
            prior_path = None
        prior_is_root = prior_path is not None and not any(kind == "chapter" for kind, _label in prior_path)
        should_emit_move_repeal = prior_path is not None and (
            prior_is_root or not (group_rops and all(rop.is_insert_action for rop in group_rops))
        )
        if should_emit_move_repeal:
            assert prior_path is not None
            candidate_ops_out.append(
                _LegalOperation(
                    op_id=_unique_candidate_op_id(
                        f"snapshot_move_repeal_{target_norm}",
                        prior_path,
                    ),
                    sequence=0,
                    action=StructuralAction.REPEAL,
                    target=LegalAddress(path=prior_path),
                    payload=_build_repeal_placeholder_from_label_ir(
                        target_norm,
                        op_source.statute_id,
                        source_issue_date,
                        op_source.title,
                    ),
                    source=op_source,
                    group_id=f"finland-johto:{amendment_id or 'unknown'}",
                )
            )

    _is_repeal_snapshot = action == StructuralAction.REPEAL or (
        payload is not None and payload.attrs.get("lawvm_repeal_placeholder") == "1"
    )
    if _is_repeal_snapshot and op_source.expires:
        op_source = OperationSource(
            statute_id=op_source.statute_id,
            title=op_source.title,
            enacted=op_source.enacted,
            effective=op_source.effective,
            expires="",
            raw_text=op_source.raw_text,
            corrected_by=op_source.corrected_by,
            commencement_source=op_source.commencement_source,
            commencement_title=op_source.commencement_title,
        )

    base_path = _base_resolved_path()
    if (
        action is StructuralAction.REPLACE
        and payload is not None
        and base_path is None
        and _timeline_target_exists_for_snapshot(
            tuple(resolved_path),
            replay_history_ops=lo_ops_out,
            base_ir=base_ir,
        )
    ):
        base_path = tuple(resolved_path)
    if action is StructuralAction.REPLACE and payload is not None and _scoped_commencement_replay_owned_address():
        action = StructuralAction.INSERT
    complete_section_replacement_missing_subsections: dict[str, str] = {}
    complete_source_section_payload = _complete_whole_section_source_payload()
    if (
        action in {StructuralAction.REPLACE, StructuralAction.INSERT}
        and resolved_path is not None
        and complete_source_section_payload is not None
    ):
        if (
            action is StructuralAction.REPLACE
            and payload is not None
            and payload.kind is IRNodeKind.SECTION
            and complete_source_section_payload.kind is IRNodeKind.SECTION
        ):
            authoritative_subsection_labels = {
                _norm_num_token(child.label)
                for child in complete_source_section_payload.children
                if child.kind is IRNodeKind.SUBSECTION and child.label
            }
            prior_section_payloads = [payload]
            base_section_payload = None if op_source.expires else _base_section_payload_for_complete_replacement()
            if base_section_payload is not None and base_section_payload is not payload:
                prior_section_payloads.append(base_section_payload)
            for prior_section_payload in prior_section_payloads:
                for child in prior_section_payload.children:
                    if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                        continue
                    child_norm = _norm_num_token(child.label)
                    if child_norm in authoritative_subsection_labels:
                        continue
                    complete_section_replacement_missing_subsections.setdefault(child_norm, child.label)
            if complete_section_replacement_missing_subsections and source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_destructive_shape_loss_risk_pathology(
                        source_statute=op_source.statute_id,
                        target_unit_kind="section",
                        target_label=target_norm,
                        recovery_kind=RecoveryKind.SECTION_SNAPSHOT_REPEAL_ABSENT_COMPLETE_REPLACEMENT_SUBSECTION,
                        live_sibling_count=len(
                            {
                                _norm_num_token(child.label)
                                for prior_section_payload in prior_section_payloads
                                for child in prior_section_payload.children
                                if child.kind is IRNodeKind.SUBSECTION and child.label
                            }
                        ),
                        payload_sibling_count=len(authoritative_subsection_labels),
                    )
                )
        payload = complete_source_section_payload
        payload_from_muutos_ir = not complete_payload_is_live_fold
        if not complete_payload_is_live_fold:
            payload_is_complete_owner = True
    elif (
        action is StructuralAction.REPLACE
        and resolved_path is not None
        and target_unit_kind == "section"
        and payload is not None
        and payload.kind is IRNodeKind.SECTION
    ):
        rebased_payload = _rebase_section_payload_on_latest_exact_snapshot(tuple(resolved_path), payload)
        if rebased_payload is not None:
            payload = rebased_payload
            payload_is_complete_owner = True
        _account_shifted_expired_temporary_subsection_candidates(
            tuple(resolved_path),
            payload,
        )
        expired_child_pruned_payload = _drop_expired_temporary_subsection_children(tuple(resolved_path), payload)
        if expired_child_pruned_payload is not None:
            payload = expired_child_pruned_payload
        _account_absent_carried_snapshot_subsections(
            tuple(resolved_path),
            payload,
        )
        _account_section_subsection_payload_origins(tuple(resolved_path), payload)
        _account_carried_target_subsection_text_in_siblings(
            tuple(resolved_path), payload
        )
        explicit_group_payload = _explicit_subsection_group_snapshot_payload(tuple(resolved_path), payload)
        if explicit_group_payload is not None:
            payload = explicit_group_payload
    if action is StructuralAction.REPLACE and payload is not None and base_path is None:
        # A snapshot with real payload but no base path is a newly introduced
        # structural node. Emit it as INSERT so timeline materialization can
        # seed a version for the node instead of silently dropping it.
        action = StructuralAction.INSERT
    if (
        action is StructuralAction.REPLACE
        and payload is not None
        and target_unit_kind == "section"
        and payload.kind is IRNodeKind.SECTION
        and not payload_from_muutos_ir
        and (
            payload_is_complete_owner
            or _is_rebased_sparse_subsection_surface_exact(payload, group_rops)
        )
    ):
        payload_is_complete_owner = True
    payload, payload_from_muutos_ir = _prefer_live_fold_section_snapshot_for_descendant_scoped_group(
        state=state,
        authorized_live_path=_unique_authorized_live_section_path(),
        payload=payload,
        payload_from_muutos_ir=payload_from_muutos_ir,
        payload_is_complete_owner=payload_is_complete_owner,
        group_rops=group_rops,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        source_pathologies_out=source_pathologies_out,
        source_statute=op_source.statute_id,
    )
    if (
        action in {StructuralAction.REPLACE, StructuralAction.INSERT}
        and resolved_path is not None
        and target_unit_kind == "section"
        and payload is not None
        and payload.kind is IRNodeKind.SECTION
    ):
        _account_carried_target_subsection_text_in_siblings(
            tuple(resolved_path),
            payload,
            include_content_prefix=False,
        )
    if (
        action in {StructuralAction.REPLACE, StructuralAction.INSERT}
        and resolved_path is not None
        and target_unit_kind == "section"
        and payload is not None
        and payload.kind is IRNodeKind.SECTION
    ):
        _account_shifted_expired_temporary_subsection_candidates(
            tuple(resolved_path),
            payload,
        )

    def _source_repealed_subsection_labels_for_snapshot() -> set[str]:
        return {
            _norm_num_token(_snapshot_subsection_target_label(rop))
            for rop in group_rops
            if rop.is_repeal_action
            and _snapshot_targets_subsection_only(rop)
            and _snapshot_subsection_target_label(rop)
        }

    def _renumber_destination_subsection_labels_for_snapshot() -> set[str]:
        return {
            _norm_num_token(destination_path[-1][1])
            for rop in group_rops
            if (destination_path := _resolved_destination_path_for_rop(rop)) and destination_path[-1][0] == "subsection"
        }

    def _explicitly_repealed_subsection_labels_for_snapshot() -> set[str]:
        if _whole_section_insert_replaces_explicit_child_repeal():
            # A section-level insert can be the source's "in place of the
            # repealed section/subsection" replacement. In that shape a same
            # label in the new source payload is fresh text, not stale carried
            # text to prune or tombstone after insertion.
            return set()
        source_repealed = _source_repealed_subsection_labels_for_snapshot()
        renumber_destinations = _renumber_destination_subsection_labels_for_snapshot()
        return source_repealed - renumber_destinations

    def _shifted_repealed_subsection_labels_for_snapshot() -> set[str]:
        source_repealed = _source_repealed_subsection_labels_for_snapshot()
        if payload_from_muutos_ir:
            return set()
        explicitly_repealed = _explicitly_repealed_subsection_labels_for_snapshot()
        inserted_subsection_labels = sorted(
            {
                int(insert_label)
                for rop in group_rops
                if rop.is_insert_action
                and _snapshot_targets_subsection_only(rop)
                and (insert_label := _norm_num_token(_snapshot_subsection_target_label(rop))).isdigit()
            }
        )
        shifted_repealed: set[str] = set()
        for repealed_label in source_repealed:
            if not repealed_label.isdigit():
                continue
            repealed_num = int(repealed_label)
            shift = sum(1 for insert_num in inserted_subsection_labels if insert_num <= repealed_num)
            if shift:
                shifted_repealed.add(str(repealed_num + shift))
        return shifted_repealed - explicitly_repealed

    def _carried_repealed_subsection_labels_for_snapshot() -> set[str]:
        return (
            _explicitly_repealed_subsection_labels_for_snapshot() | _shifted_repealed_subsection_labels_for_snapshot()
        )

    def _payload_pruned_repealed_subsection_labels_for_snapshot() -> set[str]:
        pruned = set(_shifted_repealed_subsection_labels_for_snapshot())
        if payload_from_muutos_ir:
            pruned.update(_explicitly_repealed_subsection_labels_for_snapshot())
        return pruned

    def _drop_carried_repealed_subsections_from_snapshot_payload(
        section_payload: IRNode,
    ) -> IRNode | None:
        carried_repealed = _payload_pruned_repealed_subsection_labels_for_snapshot()
        if not carried_repealed:
            return None
        children: list[IRNode] = []
        changed = False
        for child in section_payload.children:
            if child.kind is IRNodeKind.SUBSECTION and child.label and _norm_num_token(child.label) in carried_repealed:
                changed = True
                continue
            children.append(child)
        if not changed:
            return None
        return IRNode(
            kind=section_payload.kind,
            label=section_payload.label,
            text=section_payload.text,
            attrs=dict(section_payload.attrs),
            children=tuple(children),
        )

    if (
        payload is not None
        and target_unit_kind == "section"
        and action != StructuralAction.REPEAL
        and payload.kind is IRNodeKind.SECTION
    ):
        carried_pruned_payload = _drop_carried_repealed_subsections_from_snapshot_payload(payload)
        if carried_pruned_payload is not None:
            payload = carried_pruned_payload

    def _restore_renumber_destination_subsections_in_snapshot_payload(
        section_payload: IRNode,
    ) -> IRNode | None:
        if resolved_path is None or section_payload.kind is not IRNodeKind.SECTION:
            return None
        renumber_pairs: dict[str, str] = {}
        for rop in group_rops:
            if not rop.is_renumber_action or not rop.targets_subsection_only():
                continue
            source_label = _norm_num_token(str(rop.resolved_target_subsection_label or "").strip())
            destination_path = _resolved_destination_path_for_rop(rop)
            if not source_label or not destination_path or destination_path[-1][0] != "subsection":
                continue
            destination_label = _norm_num_token(destination_path[-1][1])
            if destination_label:
                renumber_pairs[destination_label] = source_label
        if not renumber_pairs:
            return None
        section_path = tuple(resolved_path)
        latest = _latest_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=lo_ops_out,
        )
        source_section = (
            latest.payload
            if latest is not None and latest.payload is not None and latest.payload.kind is IRNodeKind.SECTION
            else _section_node_from_base_ir(
                base_ir,
                section_path,
                base_section_node_cache,
                base_provision_index,
            )
        )
        if source_section is None or source_section.kind is not IRNodeKind.SECTION:
            return None
        source_by_label = {
            _norm_num_token(child.label): child
            for child in source_section.children
            if child.kind is IRNodeKind.SUBSECTION and child.label
        }
        children: list[IRNode] = []
        changed = False
        for child in section_payload.children:
            if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                children.append(child)
                continue
            destination_label = _norm_num_token(child.label)
            source_label = renumber_pairs.get(destination_label)
            if not source_label:
                children.append(child)
                continue
            child_is_empty_or_placeholder = (
                not irnode_to_text(child).strip() or child.attrs.get("lawvm_repeal_placeholder") == "1"
            )
            if not child_is_empty_or_placeholder:
                children.append(child)
                continue
            source_child = source_by_label.get(source_label)
            if source_child is None:
                children.append(child)
                continue
            children.append(_relabel_subsection_ir(source_child, destination_label))
            changed = True
        if not changed:
            return None
        return IRNode(
            kind=section_payload.kind,
            label=section_payload.label,
            text=section_payload.text,
            attrs=dict(section_payload.attrs),
            children=tuple(children),
        )

    if (
        payload is not None
        and target_unit_kind == "section"
        and action != StructuralAction.REPEAL
        and payload.kind is IRNodeKind.SECTION
    ):
        restored_payload = _restore_renumber_destination_subsections_in_snapshot_payload(payload)
        if restored_payload is not None:
            payload = restored_payload
    if payload is not None and target_unit_kind == "section" and payload.kind is IRNodeKind.SECTION:
        typed_item_shift_rops = [
            candidate
            for candidate in group_rops
            if _has_exact_post_repeal_item_shift(candidate)
        ]
        if typed_item_shift_rops:
            shifted_children: list[IRNode] = []
            shifted = False
            for child in payload.children:
                if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                    shifted_children.append(child)
                    continue
                next_child = child
                child_label = _norm_num_token(child.label)
                for shift_op in typed_item_shift_rops:
                    if _norm_num_token(shift_op.target_norm) != normalized_target_norm:
                        continue
                    if _norm_num_token(shift_op.resolved_target_subsection_label or "") != child_label:
                        continue
                    next_child = _shift_lettered_item_labels_after_repeal(
                        next_child,
                        shift_op.resolved_post_repeal_item_shift_label or "",
                    )
                shifted = shifted or next_child is not child
                shifted_children.append(next_child)
            if shifted:
                payload = IRNode(
                    kind=payload.kind,
                    label=payload.label,
                    text=payload.text,
                    attrs=dict(payload.attrs),
                    children=tuple(shifted_children),
                )
    if (
        action is StructuralAction.REPLACE
        and payload is not None
        and target_unit_kind in {"chapter", "part"}
        and _complete_whole_container_source_child_labels() is not None
    ):
        payload_is_complete_owner = True
    sparse_scoped_rops = [
        rop for rop in group_rops if rop.is_replace_action or rop.is_insert_action or rop.is_repeal_action
    ]
    sparse_scoped_labels = {
        _norm_num_token(_snapshot_subsection_target_label(rop))
        for rop in sparse_scoped_rops
        if _snapshot_subsection_target_label(rop)
    }
    sparse_scoped_reasons = {
        str(reason)
        for rop in sparse_scoped_rops
        if rop.payload_completeness is not None
        for reason in rop.payload_completeness.reasons
    }
    has_empty_unowned_subsection_shell = (
        payload is not None
        and payload.kind is IRNodeKind.SECTION
        and bool(sparse_scoped_labels)
        and any(
            child.kind is IRNodeKind.SUBSECTION
            and child.label
            and _norm_num_token(child.label) not in sparse_scoped_labels
            and child.attrs.get("lawvm_repeal_placeholder") != "1"
            and not irnode_to_text(child).strip()
            for child in payload.children
        )
    )
    has_trailing_empty_unowned_subsection_shell = False
    has_preceding_unowned_subsection_sibling = False
    if payload is not None and payload.kind is IRNodeKind.SECTION and sparse_scoped_labels:
        claimed_positions = [
            idx
            for idx, child in enumerate(payload.children)
            if (
                child.kind is IRNodeKind.SUBSECTION
                and child.label
                and _norm_num_token(child.label) in sparse_scoped_labels
            )
        ]
        if claimed_positions:
            first_claimed = min(claimed_positions)
            last_claimed = max(claimed_positions)
            has_preceding_unowned_subsection_sibling = any(
                child.kind is IRNodeKind.SUBSECTION
                and child.label
                and _norm_num_token(child.label) not in sparse_scoped_labels
                and child.attrs.get("lawvm_repeal_placeholder") != "1"
                and bool(irnode_to_text(child).strip())
                for child in payload.children[:first_claimed]
            )
            has_trailing_empty_unowned_subsection_shell = any(
                child.kind is IRNodeKind.SUBSECTION
                and child.label
                and _norm_num_token(child.label) not in sparse_scoped_labels
                and child.attrs.get("lawvm_repeal_placeholder") != "1"
                and not irnode_to_text(child).strip()
                for child in payload.children[last_claimed + 1 :]
            )
    if (
        action is StructuralAction.REPLACE
        and payload is not None
        and target_unit_kind == "section"
        and payload.kind is IRNodeKind.SECTION
        and not payload_is_complete_owner
        and sparse_scoped_rops
        and len(sparse_scoped_labels) == 1
        and all(_snapshot_targets_subsection_only(rop) for rop in sparse_scoped_rops)
        and "mapped_tail_omission" not in sparse_scoped_reasons
        and has_empty_unowned_subsection_shell
        and has_preceding_unowned_subsection_sibling
        and has_trailing_empty_unowned_subsection_shell
        and resolved_path is not None
    ):
        section_path = tuple(resolved_path)
        latest_snapshot = _latest_section_snapshot_payload(
            section_path=section_path,
            replay_history_ops=lo_ops_out,
        )
        candidates: dict[
            tuple[Path, str, str, str],
            _UnresolvedSnapshotChildCandidate,
        ] = {}
        for child in payload.children:
            if (
                child.kind is not IRNodeKind.SUBSECTION
                or not child.label
                or _norm_num_token(child.label) in sparse_scoped_labels
            ):
                continue
            child_path = section_path + (("subsection", child.label),)
            _record_unresolved_snapshot_child_candidate(
                candidates,
                target_path=child_path,
                child_payload=child,
                snapshot=latest_snapshot,
                prior_owner=_latest_target_op_for_path(lo_ops_out, child_path),
            )
        for candidate in candidates.values():
            _account_unresolved_snapshot_candidate(
                target_path=candidate.target_path,
                child_payload=candidate.child_payload,
                snapshot=candidate.snapshot,
                prior_owner=candidate.prior_owner,
                reason_code="sparse_shell_surface_authority_unproved",
                consumer_rule_id="fi.section_snapshot_sparse_shell_surface_scan.v1",
                candidate_count=candidate.candidate_count,
            )
    if payload is not None and target_unit_kind == "section" and payload.kind is IRNodeKind.SECTION:
        scoped_item_payloads_by_subsection: dict[str, dict[str, IRNode]] = {}
        for rop in group_rops:
            subsection_label = _norm_num_token(_snapshot_subsection_target_label(rop))
            item_label = _normalize_snapshot_item_label(
                str(rop.resolved_target_item_label or "").strip()
            )
            if not subsection_label or not item_label:
                continue
            if rop.muutos_ir is None or rop.muutos_ir.kind is not IRNodeKind.SECTION:
                continue
            scoped_subsection = next(
                (
                    candidate
                    for candidate in rop.muutos_ir.children
                    if candidate.kind is IRNodeKind.SUBSECTION
                    and candidate.label
                    and _norm_num_token(candidate.label) == subsection_label
                ),
                None,
            )
            if scoped_subsection is None:
                continue
            scoped_item = _find_amend_paragraph(item_label, scoped_subsection, None)
            if scoped_item is None:
                continue
            scoped_item_payloads_by_subsection.setdefault(subsection_label, {})[item_label] = scoped_item
        if scoped_item_payloads_by_subsection:
            rebound_count = 0
            rebound_subsection_count = 0
            rebound_children: list[IRNode] = []
            for child in payload.children:
                if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                    rebound_children.append(child)
                    continue
                scoped_items = scoped_item_payloads_by_subsection.get(_norm_num_token(child.label))
                if not scoped_items:
                    rebound_children.append(child)
                    continue
                subsection_changed = False
                subsection_children: list[IRNode] = []
                for grandchild in child.children:
                    if grandchild.kind is not IRNodeKind.PARAGRAPH or not grandchild.label:
                        subsection_children.append(grandchild)
                        continue
                    scoped_item = scoped_items.get(_normalize_snapshot_item_label(grandchild.label))
                    if scoped_item is not None and irnode_to_text(scoped_item) != irnode_to_text(grandchild):
                        subsection_changed = True
                        rebound_count += 1
                        subsection_children.append(scoped_item)
                    else:
                        subsection_children.append(grandchild)
                if subsection_changed:
                    rebound_subsection_count += 1
                    rebound_children.append(
                        IRNode(
                            kind=child.kind,
                            label=child.label,
                            text=child.text,
                            attrs=dict(child.attrs),
                            children=tuple(subsection_children),
                        )
                    )
                else:
                    rebound_children.append(child)
            if rebound_count:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=op_source.statute_id,
                            target_unit_kind="section",
                            target_label=f"{normalized_target_norm} §",
                            recovery_kind=RecoveryKind.SECTION_SNAPSHOT_SCOPED_ITEM_PAYLOAD_BIND,
                            live_sibling_count=rebound_subsection_count,
                            payload_sibling_count=rebound_count,
                        )
                    )
                payload = IRNode(
                    kind=payload.kind,
                    label=payload.label,
                    text=payload.text,
                    attrs=dict(payload.attrs),
                    children=tuple(rebound_children),
                )
    parent_snapshot_ownership = (
        "complete_subtree" if payload is not None and payload_is_complete_owner else "unresolved"
    )
    if parent_snapshot_ownership != "complete_subtree":
        for rop in group_rops:
            named_ownership = _named_snapshot_ownership_from_completeness(
                payload,
                rop.payload_completeness,
            )
            if named_ownership == "sparse_overlay":
                parent_snapshot_ownership = "sparse_overlay"
                break
    emitted_parent_snapshot = _LegalOperation(
        op_id=_unique_candidate_op_id(
            _snapshot_op_id(target_unit_kind, target_norm),
            tuple(resolved_path),
        ),
        sequence=0,
        action=action,
        target=LegalAddress(path=tuple(resolved_path)),
        payload=payload,
        source=op_source,
        group_id=f"finland-johto:{amendment_id or 'unknown'}",
        snapshot_ownership=parent_snapshot_ownership,
    )
    candidate_ops_out.append(emitted_parent_snapshot)

    moved_from_chapter = _moved_from_chapter()
    if (
        payload is not None
        and target_unit_kind == "section"
        and action is StructuralAction.INSERT
        and moved_from_chapter
    ):
        old_raw_path = (
            _tops.find(
                base_ir,
                "section",
                normalized_target_norm,
                scope_kind="chapter",
                scope_label=moved_from_chapter,
            )
            if base_ir is not None
            else None
        )
        old_path = _timeline_path(_tops._as_path(old_raw_path)) if old_raw_path else None
        if old_path is None:
            # The relocated section was introduced into the source chapter by an
            # intermediate amendment, so it is absent from the original base
            # tree. Its live history is still keyed at the source chapter
            # address, which the explicit insert at the new chapter does not
            # tombstone. Build the source-chapter address directly so the move
            # still leaves a tombstone instead of an orphan copy.
            old_path = (("chapter", moved_from_chapter), ("section", normalized_target_norm))
        candidate_ops_out.append(
            _LegalOperation(
                op_id=_unique_candidate_op_id(
                    f"snapshot_repeal_old_section_{normalized_target_norm}_from_{moved_from_chapter}",
                    old_path,
                ),
                sequence=0,
                action=StructuralAction.REPEAL,
                target=LegalAddress(path=old_path),
                source=op_source,
                group_id=f"finland-johto:{amendment_id or 'unknown'}",
            )
        )

    if (
        payload is not None
        and target_unit_kind == "section"
        and action != StructuralAction.REPEAL
        and payload.kind is IRNodeKind.SECTION
        and not (payload_from_muutos_ir and _payload_has_heading_body_subsection_split(payload))
    ):
        section_path = tuple(resolved_path)
        carried_repealed_subsection_labels = _carried_repealed_subsection_labels_for_snapshot()
        explicitly_repealed_paragraph_labels_by_subsection: dict[str, set[str]] = {}
        explicitly_targeted_paragraph_labels_by_subsection = _explicitly_targeted_paragraph_labels_by_subsection()
        for rop in group_rops:
            subsection_label = str(rop.resolved_target_subsection_label or "").strip()
            item_label = str(rop.resolved_target_item_label or "").strip()
            if not rop.is_repeal_action:
                continue
            if _has_exact_post_repeal_item_shift(rop):
                continue
            if not subsection_label or not item_label:
                continue
            explicitly_repealed_paragraph_labels_by_subsection.setdefault(
                _norm_num_token(subsection_label),
                set(),
            ).add(_normalize_snapshot_item_label(item_label))
        payload_subsection_labels = {
            _norm_num_token(child.label)
            for child in payload.children
            if child.kind is IRNodeKind.SUBSECTION
            and child.label
            and _norm_num_token(child.label) not in carried_repealed_subsection_labels
        }
        current_group_subsection_targets = {
            _norm_num_token(_snapshot_subsection_target_label(rop))
            for rop in group_rops
            if _snapshot_targets_subsection_only(rop) and _snapshot_subsection_target_label(rop)
        }
        parent_owns_child_surface = payload_is_complete_owner
        prior_paragraph_labels_by_path = _prior_paragraph_labels_for_subsection_paths(
            child_paths={
                section_path + (("subsection", child.label),)
                for child in payload.children
                if child.kind is IRNodeKind.SUBSECTION
                and child.label
            },
            replay_history_ops=lo_ops_out,
            base_ir=base_ir,
            before_effective=op_source.effective,
            subsection_node_cache=base_subsection_node_cache,
            section_node_cache=base_section_node_cache,
            base_provision_index=base_provision_index,
        )

        def _latest_prior_exact_target_is_repeal_placeholder(child_path: Path) -> bool:
            normalized_child_path = tuple(child_path)
            candidates: list[tuple[int, _LegalOperation]] | None = None
            cache: dict[tuple[Path, int, str], bool] | None = None
            if isinstance(lo_ops_out, ReplayLegalOperationCaptureList):
                cur_len = len(lo_ops_out)
                index = cast(
                    _TimelineTargetOpsByPathIndex | None,
                    lo_ops_out.timeline_latest_repeal_placeholder_index,
                )
                if index is None or index.indexed_len > cur_len:
                    ops_by_path: dict[Path, list[tuple[int, _LegalOperation]]] = {}
                    result_cache: dict[tuple[Path, int, str], bool] = {}
                    start = 0
                else:
                    ops_by_path = index.ops_by_path
                    result_cache = index.result_cache
                    start = index.indexed_len
                if start < cur_len:
                    for prior_index in range(start, cur_len):
                        prior = lo_ops_out[prior_index]
                        if prior.target.special is not None:
                            continue
                        ops_by_path.setdefault(prior.target.path, []).append((prior_index, prior))
                    lo_ops_out.timeline_latest_repeal_placeholder_index = _TimelineTargetOpsByPathIndex(
                        ops_by_path=ops_by_path,
                        result_cache=result_cache,
                        indexed_len=cur_len,
                    )
                candidates = (ops_by_path[normalized_child_path] if normalized_child_path in ops_by_path else [])
                cache = result_cache
                cache_key = (normalized_child_path, len(lo_ops_out), op_source.effective)
                cached = cache.get(cache_key)
                if cached is not None:
                    return cached
            else:
                cache_key = ((), 0, "")
            latest_key: tuple[str, str, int] | None = None
            latest_is_placeholder = False
            if candidates is None:
                candidates = [
                    (index, prior)
                    for index, prior in enumerate(lo_ops_out)
                    if prior.target.special is None and prior.target.path == normalized_child_path
                ]
            for index, prior in candidates:
                prior_source = prior.source
                prior_effective = ""
                prior_enacted = ""
                if prior_source is not None:
                    prior_effective = prior_source.effective or prior_source.enacted or ""
                    prior_enacted = prior_source.enacted or ""
                if op_source.effective and prior_effective and prior_effective >= op_source.effective:
                    continue
                key = (prior_effective, prior_enacted, index)
                if latest_key is not None and key <= latest_key:
                    continue
                latest_key = key
                payload_attrs = prior.payload.attrs if prior.payload is not None else {}
                latest_is_placeholder = (
                    prior.action is StructuralAction.REPEAL
                    or payload_attrs.get("lawvm_repeal_placeholder") == "1"
                )
            if cache is not None:
                cache[cache_key] = latest_is_placeholder
            return latest_is_placeholder

        def _scoped_item_payloads_for_subsection(child_norm_label: str) -> dict[str, IRNode]:
            item_payloads: dict[str, IRNode] = {}
            for rop in group_rops:
                rop_subsection = _norm_num_token(_snapshot_subsection_target_label(rop))
                if rop_subsection != child_norm_label:
                    continue
                item_label = _normalize_snapshot_item_label(
                    str(rop.resolved_target_item_label or "").strip()
                )
                if not item_label or rop.muutos_ir is None or rop.muutos_ir.kind is not IRNodeKind.SECTION:
                    continue
                scoped_subsection = next(
                    (
                        candidate
                        for candidate in rop.muutos_ir.children
                        if candidate.kind is IRNodeKind.SUBSECTION
                        and candidate.label
                        and _norm_num_token(candidate.label) == child_norm_label
                    ),
                    None,
                )
                if scoped_subsection is None:
                    continue
                scoped_item = _find_amend_paragraph(item_label, scoped_subsection, None)
                if scoped_item is not None:
                    item_payloads[item_label] = scoped_item
            return item_payloads

        def _bind_scoped_item_payloads(child_payload: IRNode, child_norm_label: str) -> IRNode:
            item_payloads = _scoped_item_payloads_for_subsection(child_norm_label)
            if not item_payloads:
                return child_payload
            changed = False
            rebound_count = 0
            children: list[IRNode] = []
            for grandchild in child_payload.children:
                if grandchild.kind is not IRNodeKind.PARAGRAPH or not grandchild.label:
                    children.append(grandchild)
                    continue
                item_label = _normalize_snapshot_item_label(grandchild.label)
                scoped_item = item_payloads.get(item_label)
                if scoped_item is None:
                    children.append(grandchild)
                    continue
                if irnode_to_text(scoped_item) != irnode_to_text(grandchild):
                    changed = True
                    rebound_count += 1
                    children.append(scoped_item)
                else:
                    children.append(grandchild)
            if not changed:
                return child_payload
            if source_pathologies_out is not None:
                source_pathologies_out.append(
                    build_destructive_shape_loss_risk_pathology(
                        source_statute=op_source.statute_id,
                        target_unit_kind="section",
                        target_label=f"{normalized_target_norm} § {child_norm_label} mom",
                        recovery_kind=RecoveryKind.SECTION_SNAPSHOT_SCOPED_ITEM_PAYLOAD_BIND,
                        live_sibling_count=sum(
                            1 for child in child_payload.children if child.kind is IRNodeKind.PARAGRAPH
                        ),
                        payload_sibling_count=rebound_count,
                    )
                )
            return IRNode(
                kind=child_payload.kind,
                label=child_payload.label,
                text=child_payload.text,
                attrs=dict(child_payload.attrs),
                children=tuple(children),
            )

        unresolved_child_source_candidates: dict[
            tuple[Path, str, str, str],
            _UnresolvedSnapshotChildCandidate,
        ] = {}
        for child in payload.children:
            if child.kind is not IRNodeKind.SUBSECTION or not child.label:
                continue
            child_norm_label = _norm_num_token(child.label)
            if child_norm_label in carried_repealed_subsection_labels:
                continue
            if (
                child_norm_label not in current_group_subsection_targets
                and not payload_is_complete_owner
                and child.attrs.get("lawvm_repeal_placeholder") != "1"
                and not irnode_to_text(child).strip()
            ):
                child_path = section_path + (("subsection", child.label),)
                prior_child_snapshot = _latest_snapshot_for_path(child_path)
                _record_unresolved_snapshot_child_candidate(
                    unresolved_child_source_candidates,
                    target_path=child_path,
                    child_payload=child,
                    snapshot=prior_child_snapshot or emitted_parent_snapshot,
                    prior_owner=prior_child_snapshot,
                )
                continue
            child_path = section_path + (("subsection", child.label),)
            assert child.label is not None
            if (
                child_norm_label not in current_group_subsection_targets
                and not payload_is_complete_owner
                and child.attrs.get("lawvm_repeal_placeholder") != "1"
                and _latest_prior_exact_target_is_repeal_placeholder(child_path)
            ):
                prior_child_snapshot = _latest_snapshot_for_path(child_path)
                _record_unresolved_snapshot_child_candidate(
                    unresolved_child_source_candidates,
                    target_path=child_path,
                    child_payload=child,
                    snapshot=prior_child_snapshot or emitted_parent_snapshot,
                    prior_owner=prior_child_snapshot,
                )
                continue
            _account_unresolved_temporary_paragraph_children(
                child_path,
                child,
                preserve_paragraph_labels=(explicitly_targeted_paragraph_labels_by_subsection[child_norm_label] if child_norm_label in explicitly_targeted_paragraph_labels_by_subsection else set()),
            )
            child_payload = child
            child_payload = _bind_scoped_item_payloads(child_payload, child_norm_label)
            child_payload_is_native_complete_owner = False
            child_owned_by_current_source = (
                parent_owns_child_surface
                or child_norm_label in current_group_subsection_targets
            )
            child_source = op_source
            prior_paragraph_labels: set[str] = set()
            latest_prior_child_preserves_unstated_tail = False
            if parent_owns_child_surface:
                # Capture the pre-child-snapshot paragraph surface before the
                # subsection snapshot below is appended to replay history. The
                # child snapshot carries the new paragraph set; counting it as
                # prior would turn genuinely new inserted paragraphs into
                # absent-target REPLACE ops that timeline compilation rejects.
                prior_paragraph_labels = (prior_paragraph_labels_by_path[child_path] if child_path in prior_paragraph_labels_by_path else set())
                # Also capture whether the *pre-existing* latest snapshot of this
                # subsection was a sparse ``preserve_unstated_tail`` payload. This
                # must be read before the append below overwrites the latest op
                # for this path with the current (complete) snapshot.
                latest_prior_child_snapshot = _latest_snapshot_for_path(child_path)
                latest_prior_child_preserves_unstated_tail = (
                    _legal_operation_is_sparse_overlay_snapshot(
                        latest_prior_child_snapshot
                    )
                )
            if not child_owned_by_current_source:
                prior_child_snapshot = _latest_snapshot_for_path(child_path)
                _record_unresolved_snapshot_child_candidate(
                    unresolved_child_source_candidates,
                    target_path=child_path,
                    child_payload=child_payload,
                    snapshot=prior_child_snapshot or emitted_parent_snapshot,
                    prior_owner=prior_child_snapshot,
                )
                continue
            for rop in group_rops:
                rop_subsection = _norm_num_token(
                    _snapshot_subsection_target_label(rop)
                )
                if rop_subsection != child_norm_label:
                    continue
                rop_source = rop.resolved_op_source
                if rop_source is not None:
                    child_source = rop_source
                    break
            child_base_exists = _timeline_target_exists_for_snapshot(
                child_path,
                replay_history_ops=[],
                base_ir=base_ir,
            )
            child_replay_exists = (
                _timeline_target_exists_for_snapshot(
                    child_path,
                    replay_history_ops=lo_ops_out,
                    base_ir=base_ir,
                    before_effective=op_source.effective,
                )
                or child_norm_label in _renumber_destination_subsection_labels_for_snapshot()
            )
            candidate_ops_out.append(
                _LegalOperation(
                    op_id=_unique_candidate_op_id(
                        _section_child_snapshot_op_id(
                            child.label,
                            parent_norm=target_norm,
                        ),
                        child_path,
                    ),
                    sequence=0,
                    action=(
                        StructuralAction.INSERT
                        if (action is StructuralAction.INSERT and not child_base_exists and child_replay_exists)
                        else (StructuralAction.REPLACE if child_replay_exists else StructuralAction.INSERT)
                    ),
                    target=LegalAddress(path=child_path),
                    payload=child_payload,
                    source=child_source,
                    group_id=f"finland-johto:{amendment_id or 'unknown'}",
                    snapshot_ownership=(
                        "complete_subtree"
                        if parent_owns_child_surface
                        else _named_snapshot_ownership_from_completeness(
                            child_payload,
                            next(
                                (
                                    rop.payload_completeness
                                    for rop in group_rops
                                    if _norm_num_token(
                                        _snapshot_subsection_target_label(rop)
                                    )
                                    == child_norm_label
                                ),
                                None,
                            ),
                        )
                    ),
                )
            )
            if (
                child_owned_by_current_source
                and parent_owns_child_surface
            ):
                payload_paragraphs = [
                    grandchild
                    for grandchild in child_payload.children
                    if grandchild.kind is IRNodeKind.PARAGRAPH and grandchild.label
                ]
                payload_paragraph_labels = {
                    _normalize_snapshot_item_label(grandchild.label) for grandchild in payload_paragraphs
                }
                explicitly_repealed_paragraph_labels = (explicitly_repealed_paragraph_labels_by_subsection[child_norm_label] if child_norm_label in explicitly_repealed_paragraph_labels_by_subsection else set())
                payload_paragraph_labels -= explicitly_repealed_paragraph_labels
                if payload_paragraphs:
                    for paragraph in payload_paragraphs:
                        assert paragraph.label is not None
                        paragraph_label = _normalize_snapshot_item_label(paragraph.label)
                        if paragraph_label in explicitly_repealed_paragraph_labels:
                            continue
                        candidate_ops_out.append(
                            _LegalOperation(
                                op_id=_unique_candidate_op_id(
                                    (
                                        "snapshot_paragraph_"
                                        f"{paragraph_label}_from_subsection_{child.label}_section_{target_norm}"
                                    ),
                                    child_path + (("paragraph", paragraph.label),),
                                ),
                                sequence=0,
                                action=(
                                    StructuralAction.REPLACE
                                    if paragraph_label in prior_paragraph_labels
                                    else StructuralAction.INSERT
                                ),
                                target=LegalAddress(path=child_path + (("paragraph", paragraph.label),)),
                                payload=paragraph,
                                source=child_source,
                                group_id=f"finland-johto:{amendment_id or 'unknown'}",
                            )
                        )
                    # A complete-owner subsection replacement supersedes the prior
                    # paragraph surface, so prior paragraphs it omits must be
                    # repealed rather than left to rehydrate (1989/819 §15: the
                    # pre-1995 ten-item §15(1) collapses to two items). The one
                    # exception is when the child only *inherited* completeness
                    # from its parent section snapshot and the latest prior
                    # snapshot of this very subsection was a sparse
                    # ``preserve_unstated_tail`` payload: that prior sparse snapshot
                    # legitimately introduced out-of-scope tail paragraphs the
                    # complete replacement never addressed, so they are preserved,
                    # not repealed (see
                    # test_emit_section_snapshot_does_not_prune_complete_child_from_prior_sparse_child_snapshot).
                    repealable_prior_paragraph_labels = (
                        prior_paragraph_labels
                        if (
                            child_payload_is_native_complete_owner
                            or not latest_prior_child_preserves_unstated_tail
                        )
                        else set()
                    )
                    for paragraph_label in sorted(
                        repealable_prior_paragraph_labels - payload_paragraph_labels,
                        key=default_label_sort_key,
                    ):
                        candidate_ops_out.append(
                            _LegalOperation(
                                op_id=_unique_candidate_op_id(
                                    (
                                        "snapshot_repeal_paragraph_"
                                        f"{paragraph_label}_from_subsection_{child.label}_section_{target_norm}"
                                    ),
                                    child_path + (("paragraph", paragraph_label),),
                                ),
                                sequence=0,
                                action=StructuralAction.REPEAL,
                                target=LegalAddress(path=child_path + (("paragraph", paragraph_label),)),
                                payload=None,
                                source=child_source,
                                group_id=f"finland-johto:{amendment_id or 'unknown'}",
                            )
                        )
        for candidate in unresolved_child_source_candidates.values():
            _account_unresolved_snapshot_candidate(
                target_path=candidate.target_path,
                child_payload=candidate.child_payload,
                snapshot=candidate.snapshot,
                prior_owner=candidate.prior_owner,
                reason_code="carried_child_snapshot_row_omitted_unproved_origin",
                consumer_rule_id="fi.section_child_snapshot_source_binding.v1",
                candidate_count=candidate.candidate_count,
            )
        missing_repealed_subsections: list[str] = []
        for rop in group_rops:
            if not rop.is_repeal_action or not rop.targets_subsection_only():
                continue
            target_label = rop.resolved_target_subsection_label
            if not target_label:
                continue
            if _norm_num_token(target_label) in payload_subsection_labels:
                continue
            child_path = section_path + (("subsection", target_label),)
            if not _timeline_target_exists_for_snapshot(
                child_path,
                replay_history_ops=lo_ops_out,
                base_ir=base_ir,
                before_effective=op_source.effective,
            ):
                continue
            if target_label not in missing_repealed_subsections:
                missing_repealed_subsections.append(target_label)
        for child_norm, child_label in complete_section_replacement_missing_subsections.items():
            if child_norm in payload_subsection_labels or child_norm in carried_repealed_subsection_labels:
                continue
            if child_label not in missing_repealed_subsections:
                missing_repealed_subsections.append(child_label)
        for target_label in missing_repealed_subsections:
            repeal_path = section_path + (("subsection", target_label),)
            candidate_ops_out.append(
                _LegalOperation(
                    op_id=_unique_candidate_op_id(
                        f"snapshot_repeal_subsection_{target_label}_from_section_{target_norm}",
                        repeal_path,
                    ),
                    sequence=0,
                    action=StructuralAction.REPEAL,
                    target=LegalAddress(path=repeal_path),
                    payload=None,
                    source=op_source,
                    group_id=f"finland-johto:{amendment_id or 'unknown'}",
                )
            )

    if payload is not None and target_unit_kind in {"chapter", "part"} and action != StructuralAction.REPEAL:
        heading_only_container_group = bool(group_rops) and all(
            rop.effective_target_special in {"otsikko", "otsikko_edella"} for rop in group_rops
        )
        if heading_only_container_group:
            return
        container_path = tuple(resolved_path)
        target_container_chapter = next((lbl for kind, lbl in container_path if kind == "chapter"), None)
        current_container_payload = _current_container_payload()
        base_container_payload = _base_container_payload()
        direct_child_kind = _container_direct_child_kind()
        if direct_child_kind is None:
            return
        payload_child_labels = {
            _norm_num_token(child.label)
            for child in payload.children
            if child.kind is direct_child_kind and child.label
        }
        # A whole-container REPLACE whose source payload owns its full child
        # surface makes the replacement container's direct-child set
        # authoritative: children present in the post-apply live tree but absent
        # from the source payload are stale orphans that an earlier merge-style
        # apply failed to drop, and must NOT be snapshotted forward.
        authoritative_child_labels = _complete_whole_container_source_child_labels()
        # Decide up-front which post-apply direct children are stale orphans the
        # whole-container REPLACE retires, so the snapshot-emission loop below
        # skips exactly those.
        orphan_child_labels_to_drop = _container_replace_orphan_child_labels(
            authoritative_child_labels=authoritative_child_labels,
            payload=payload,
            container_path=tuple(resolved_path),
            base_container_payload=base_container_payload,
            action=action,
        )
        for child in payload.children:
            if child.kind is IRNodeKind.SECTION and child.label:
                if _norm_num_token(child.label) in orphan_child_labels_to_drop:
                    continue
                container_has_child_here = any(
                    candidate.kind is IRNodeKind.SECTION
                    and candidate.label
                    and _norm_num_token(candidate.label) == _norm_num_token(child.label)
                    for candidate in (
                        current_container_payload.children if current_container_payload is not None else ()
                    )
                )
                if not container_has_child_here and base_container_payload is not None:
                    container_has_child_here = any(
                        candidate.kind is IRNodeKind.SECTION
                        and candidate.label
                        and _norm_num_token(candidate.label) == _norm_num_token(child.label)
                        for candidate in base_container_payload.children
                    )

                if not container_has_child_here:
                    unique_elsewhere_path = _tops.find(state.ir, "section", child.label)
                    if unique_elsewhere_path is None and base_ir is not None:
                        unique_elsewhere_path = _tops.find(base_ir, "section", child.label)
                    if unique_elsewhere_path is not None:
                        unique_elsewhere_path = _tops._as_path(unique_elsewhere_path)
                        existing_chapter = next((lbl for kind, lbl in unique_elsewhere_path if kind == "chapter"), None)
                        if (
                            existing_chapter
                            and target_container_chapter
                            and normalized_label_key(existing_chapter) != normalized_label_key(target_container_chapter)
                        ):
                            continue
                sec_path = container_path + (("section", child.label),)
                snapshot_authority = _container_child_snapshot_authority(
                    target_path=sec_path,
                    source_statute=op_source.statute_id,
                    source_pathologies=source_pathologies,
                    replay_history_ops=lo_ops_out,
                )
                if snapshot_authority is not None:
                    if snapshot_authority.owner_op_ids and findings_out is not None:
                        findings_out.append(
                            Finding(
                                kind=(
                                    "APPLY.CONTAINER_CHILD_SNAPSHOT_OWNED_BY_RENUMBER"
                                ),
                                role="observation",
                                stage="apply_op",
                                blocking=False,
                                source_statute=op_source.statute_id,
                                detail={
                                    "message": (
                                        "Omission-only container child was not "
                                        "emitted as an exact section snapshot "
                                        "because a same-source canonical RENUMBER "
                                        "owns its destination."
                                    ),
                                    "reason_code": (
                                        "omission_shell_owned_by_exact_renumber"
                                    ),
                                    "witness_rule_id": (
                                        FI_CONTAINER_CHILD_SNAPSHOT_OWNED_BY_RENUMBER_RULE_ID
                                    ),
                                    "target": str(LegalAddress(path=sec_path)),
                                    "candidate_op_id": (
                                        _container_child_snapshot_op_id(
                                            child.label,
                                            parent_unit_kind=target_unit_kind,
                                            parent_norm=target_norm,
                                        )
                                    ),
                                    "owner_op_ids": snapshot_authority.owner_op_ids,
                                    "source_pathology_code": (
                                        snapshot_authority.pathology_code
                                    ),
                                },
                            )
                        )
                    continue
                prior_resolution = _prior_non_temporary_section_snapshot_payload(
                    section_path=sec_path,
                    replay_history_ops=lo_ops_out,
                    current_effective=op_source.effective or op_source.enacted or "",
                    base_ir=base_ir,
                    section_node_cache=base_section_node_cache,
                )
                if prior_resolution.unresolved_snapshot is not None:
                    _account_unresolved_section_snapshot_source(
                        target_path=sec_path,
                        snapshot=prior_resolution.unresolved_snapshot,
                        reason_code="prior_section_snapshot_source_missing",
                        consumer_rule_id="fi.container_child_snapshot_rebase.v1",
                    )
                child_payload = prior_resolution.payload or child
                candidate_ops_out.append(
                    _LegalOperation(
                        op_id=_unique_candidate_op_id(
                            _container_child_snapshot_op_id(
                                child.label,
                                parent_unit_kind=target_unit_kind,
                                parent_norm=target_norm,
                            ),
                            sec_path,
                        ),
                        sequence=0,
                        action=StructuralAction.REPLACE,
                        target=LegalAddress(path=sec_path),
                        payload=child_payload,
                        source=op_source,
                        group_id=f"finland-johto:{amendment_id or 'unknown'}",
                        snapshot_ownership=(
                            "complete_subtree"
                            if action is StructuralAction.REPLACE
                            else "unresolved"
                        ),
                    )
                )
        if action is StructuralAction.REPLACE:
            # PART-level missing-child repeal requires an authoritative child-label
            # set (a genuine single complete part REPLACE). Without one, the
            # payload_child_labels fallback below misclassifies live chapters that
            # Finnish part payloads wrap in crossHeading/heading nodes as "missing"
            # and spuriously repeals them; the resulting content=None chapter
            # snapshot then masks its own same-wave child sections (regression:
            # 1929/234 part_5 repealed live chapters 1/2, dropping sections
            # 110-113). The chapter-target path keeps its payload fallback (no
            # wrapper interposition) and is additionally sparse-guarded below.
            if target_unit_kind == "part" and authoritative_child_labels is None:
                return
            prior_child_paths = _container_replace_prior_child_paths(
                container_path=container_path,
                base_container_payload=base_container_payload,
                replay_history_ops=lo_ops_out,
                child_kind=direct_child_kind,
            )
            # When the source payload is a complete whole-container replacement,
            # its direct-child labels — not the (possibly merge-polluted)
            # post-apply live tree — define which children the new container
            # contains. Drop logic below must repeal prior children absent from
            # that authoritative set.
            effective_child_labels = (
                authoritative_child_labels if authoritative_child_labels is not None else payload_child_labels
            )
            sparse_fragmentary_container_replace = target_unit_kind == "chapter" and _whole_chapter_replace_is_sparse(
                effective_labels=set(effective_child_labels) if effective_child_labels else set(),
                payload=payload,
                container_path=container_path,
                base_container_payload=base_container_payload,
            )
            if sparse_fragmentary_container_replace:
                # Genuinely sparse/fragmentary chapter amendment: the payload merged
                # into the live chapter, so prior sections absent from the (often
                # misclassified-small) authoritative set are preserved, not retired.
                # Sparseness is now measured against prior-only siblings, so a
                # complete whole-chapter REPLACE whose authoritative section set is
                # smaller than a merge-polluted live tree (chapter ranges,
                # re-heading combos) is NOT treated as sparse and reaches the repeal
                # loop below instead.
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_destructive_shape_loss_risk_pathology(
                            source_statute=op_source.statute_id,
                            target_unit_kind=target_unit_kind,
                            target_label=target_norm,
                            recovery_kind=RecoveryKind.CONTAINER_SNAPSHOT_SPARSE_MISSING_CHILD_REPEAL_SKIP,
                            live_sibling_count=len(prior_child_paths),
                            payload_sibling_count=len(effective_child_labels),
                        )
                    )
                return
            for child_norm, child_path in prior_child_paths.items():
                if child_norm in effective_child_labels:
                    continue
                candidate_ops_out.append(
                    _LegalOperation(
                        op_id=_unique_candidate_op_id(
                            (
                                f"snapshot_repeal_missing_{direct_child_kind.value}_"
                                f"{child_norm}_from_{target_unit_kind}_{target_norm}"
                            ),
                            child_path,
                        ),
                        sequence=0,
                        action=StructuralAction.REPEAL,
                        target=LegalAddress(path=child_path),
                        source=op_source,
                        group_id=f"finland-johto:{amendment_id or 'unknown'}",
                    )
                )


def _valid_target_group_path_hint(
    state: "ReplayState",
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
    path_hint: Path | None,
) -> Path | None:
    if not path_hint:
        return None
    node = _tops.resolve(state.ir, path_hint)
    if node is None:
        return None
    if not node.label or _norm_num_token(node.label) != _norm_num_token(target_norm):
        return None
    if (
        (target_unit_kind == "section" and node.kind is not IRNodeKind.SECTION)
        or (target_unit_kind == "chapter" and node.kind is not IRNodeKind.CHAPTER)
        or (target_unit_kind == "part" and node.kind is not IRNodeKind.PART)
    ):
        return None
    if target_unit_kind == "section" and target_chapter:
        chapters = [step for step in path_hint if step[0] == "chapter" and step[1]]
        if not chapters or normalized_label_key(chapters[-1][1]) != normalized_label_key(target_chapter):
            return None
    if target_unit_kind == "section" and target_part:
        parts = [step for step in path_hint if step[0] == "part" and step[1]]
        if not parts or _norm_num_token(parts[-1][1]) != _norm_num_token(target_part):
            return None
    if target_unit_kind == "section":
        return _prefer_unique_substantive_section_path_over_placeholder(
            state,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
            raw_path=path_hint,
        )
    return path_hint


def _valid_target_path_hint(
    state: "ReplayState",
    *,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
    path_hint: Path | None,
) -> Path | None:
    return _valid_target_group_path_hint(
        state=state,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
        path_hint=path_hint,
    )


def _with_preserved_provision_index(state: "ReplayState", new_ir: IRNode) -> "ReplayState":
    """Reuse the provision-path index when section/chapter/part paths stay stable."""
    return state.with_ir(new_ir, preserve_provision_index=True)


def _with_replaced_provision_subtree_index(
    state: "ReplayState",
    new_ir: IRNode,
    *,
    path: Path,
    old_subtree: IRNode,
    new_subtree: IRNode,
) -> "ReplayState":
    """Reuse the provision-path index after same-path subtree replacement."""
    return state.with_replaced_provision_subtree_index(
        new_ir,
        path=path,
        old_subtree=old_subtree,
        new_subtree=new_subtree,
    )


def _same_norm_label(lhs: str | None, rhs: str | None) -> bool:
    return bool(lhs) and bool(rhs) and normalized_label_key(lhs) == normalized_label_key(rhs)


def _parent_has_direct_child_with_same_label(
    master_ir: IRNode,
    parent_path: Path,
    *,
    kind: IRNodeKind,
    label: str,
) -> bool:
    return (
        _parent_direct_child_path_with_same_label(
            master_ir,
            parent_path,
            kind=kind,
            label=label,
        )
        is not None
    )


def _parent_direct_child_path_with_same_label(
    master_ir: IRNode,
    parent_path: Path,
    *,
    kind: IRNodeKind,
    label: str,
) -> Path | None:
    parent = _tops.resolve(master_ir, parent_path)
    if parent is None:
        return None
    target_label = _norm_num_token(label)
    for child in parent.children:
        if child.kind is not kind or not child.label:
            continue
        if _norm_num_token(child.label) == target_label:
            return parent_path + ((_kind_str(child.kind), child.label),)
    return None


def _resolve_parallel_container_path(
    live_ir: IRNode,
    base_ir: IRNode,
    container_path: Path,
) -> Path | None:
    """Resolve a base-XML container path against the live replay tree."""
    if not container_path:
        return ()

    current_live = live_ir
    current_path: Path = ()
    for kind, label in container_path:
        matched: IRNode | None = None
        for child in current_live.children:
            child_kind = _kind_str(child.kind)
            if child_kind != kind:
                continue
            if not label or _same_norm_label(child.label or "", label):
                matched = child
                break
        if matched is None and kind == "hcontainer":
            for child in current_live.children:
                if child.kind is IRNodeKind.HCONTAINER:
                    matched = child
                    break
        if matched is None:
            return None
        current_path = current_path + ((_kind_str(matched.kind), matched.label or ""),)
        current_live = matched
    return _tops._as_path(current_path)


def _find_insert_parent_path(
    master_ir: IRNode, chapter_label: str | None, label_index: _tops.LabelIndex | None = None
) -> Path:
    """Find the parent path for inserting a section or container."""
    if chapter_label:
        path = _tops.find(master_ir, "chapter", chapter_label, label_index=label_index)
        if path is None:
            normalized_chapter = _norm_num_token(chapter_label).removesuffix("luku")
            if normalized_chapter and normalized_chapter != chapter_label:
                path = _tops.find(master_ir, "chapter", f"{normalized_chapter}luku", label_index=label_index)
        if path is None:
            normalized_chapter = _norm_num_token(chapter_label).removesuffix("luku")
            if normalized_chapter:

                def _search(node: IRNode, prefix: Path) -> Path | None:
                    for child in node.children:
                        child_path = prefix + ((_kind_str(child.kind), child.label or ""),)
                        if (
                            child.kind is IRNodeKind.CHAPTER
                            and child.label
                            and _norm_num_token(child.label).removesuffix("luku") == normalized_chapter
                        ):
                            return child_path
                        found = _search(child, child_path)
                        if found is not None:
                            return found
                    return None

                path = _search(master_ir, ())
        if path is not None:
            return _tops._as_path(path)
    pp = _tops.find_provisions_parent(master_ir)
    return _tops._as_path(pp) if pp else ()


def _find_chapter_insert_parent_path(master_ir: IRNode, chapter_label: str, part_hint: str | None = None) -> Path:
    """Find the parent path for inserting a new chapter in a part-structured statute.

    ``part_hint``, when provided, is the source-local target part label as
    recorded in the amendment body (e.g. "IV A OSA" / "iva" / "4a").  It is
    normalized to the canonical Arabic-plus-suffix address label before it
    overrides the positional heuristic, so letter-suffix chapters that cross a
    part boundary route to the correct part.
    """
    provisions_parent_path = _tops.find_provisions_parent(master_ir) or ()
    parent_node = _tops.resolve(master_ir, provisions_parent_path) if provisions_parent_path else master_ir
    if parent_node is None:
        parent_node = master_ir

    parts = [c for c in parent_node.children if c.kind is IRNodeKind.PART]
    if not parts:
        return provisions_parent_path

    # If the amendment body explicitly placed this chapter in a named part,
    # use that as the authoritative routing target.
    if part_hint is not None:
        part_hint = _norm_num_token(part_hint).removesuffix("osasto").removesuffix("osa") or part_hint
        for part in parts:
            if part.label == part_hint:
                return provisions_parent_path + (("part", part_hint),)

    fam_path = _tops.find_family(master_ir, "chapter", chapter_label)
    if fam_path is not None and len(fam_path) >= 2:
        return _tops._as_path(fam_path[:-1])

    new_key = default_label_sort_key(chapter_label)
    best_part_path: Path | None = None
    best_chapter_key = (-1, "", 0)

    # Track first part (by lowest chapter key) for fallback when new chapter
    # is lower than all existing chapters.
    first_part_path: Path | None = None
    first_part_min_key = (999999, "", 0)

    for part in parts:
        part_path = provisions_parent_path + (("part", part.label or ""),)
        part_min_key = (999999, "", 0)
        for ch in part.children:
            if ch.kind is not IRNodeKind.CHAPTER or not ch.label:
                continue
            ch_key = default_label_sort_key(ch.label)
            if ch_key < part_min_key:
                part_min_key = ch_key
            if ch_key < new_key and ch_key > best_chapter_key:
                best_chapter_key = ch_key
                best_part_path = part_path
        if part_min_key < first_part_min_key:
            first_part_min_key = part_min_key
            first_part_path = part_path

    if best_part_path is not None:
        return best_part_path

    # New chapter is lower than all existing → insert into first part
    if first_part_path is not None:
        return first_part_path

    return provisions_parent_path


def _build_subsection_override_map(
    muutos_ir: IRNode | None,
    group_ops: list[AmendmentOp],
) -> "SubsectionSlotMap":
    """DEPRECATED: backward-compat wrapper. No production callers remain."""
    from lawvm.finland.payload_normalize import _build_subsection_override_map as _impl

    return _impl(muutos_ir, group_ops)


def _build_subsection_slot_assignment(
    muutos_ir: IRNode | None,
    group_ops: list[AmendmentOp],
):
    """Backward-compat wrapper for the typed payload-normalization assignment builder."""
    from lawvm.finland.payload_normalize import _build_subsection_slot_assignment as _impl

    return _impl(muutos_ir, group_ops)
