"""Path-resolution and occupancy-policy helpers for Finland apply flows."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import replace as dc_replace
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, Protocol

from lawvm.core import tree_ops as _tops
from lawvm.core.effect_lifecycle import legal_address_wire
from lawvm.core.tree_ops import Path, normalized_label_key
from lawvm.core.ir import LegalAddress
from lawvm.core.occupancy import (
    InvalidOccupancyTransition,
    OccupancyAction,
    OccupancyClass,
    validate_transition,
)
from lawvm.core.phase_result import Finding
from lawvm.core.resolver_binding import (
    RUNG_MIGRATION_LEDGER_FOLLOW,
    RUNG_PATH_HINT_VALIDATED,
    RUNG_PLACEHOLDER_SHADOW_FALLBACK,
    RUNG_SCOPED_FIND,
    RUNG_UNCOVERED_BODY_AMBIGUITY,
    RUNG_UNIQUE_GLOBAL_FALLBACK,
    WIDENING_RUNG_IDS,
    ResolverCandidateSet,
    ResolverBinding,
    binding_id_for,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.statute_tree_paths import rooted_tree_path_from_legal_address

from lawvm.finland.op_provenance import RecognizerId, has_recognizer
from lawvm.finland.ops import (
    AmendmentOp,
    ContainerPathResolution,
    ResolvedOp,
    SectionPathResolution,
    SectionPathResolutionReason,
    runtime_scope_confidence_for_op,
)
from lawvm.finland.apply_runtime_support import _valid_target_path_hint
from lawvm.finland.migration_ledger import migration_lower_bound_for_op
from lawvm.finland.replay_notices import replay_verbose_enabled
from lawvm.finland.scoped_section_resolver import live_provision_paths, section_candidate_paths
from lawvm.substrate.canonical_json import nfc

if TYPE_CHECKING:
    from lawvm.core.ir import LegalOperation
    from lawvm.core.provenance import MigrationEvent
    from lawvm.finland.apply_resolved_op import ApplyResolvedOpResult
    from lawvm.finland.fi_section_apply_capture import FiSectionApplyObservation
    from lawvm.finland.statute import ReplayState
    from lawvm.core.canonical_intent import CanonicalIntent
    from lawvm.finland.standalone_targets import StandaloneSectionTarget

logger = logging.getLogger(__name__)

_OP_TYPE_TO_ACTION: dict[str, str] = {
    "REPLACE": "replace",
    "INSERT": "insert",
    "REPEAL": "repeal",
}

@dataclass(frozen=True, slots=True)
class _SectionOccupancyTargetView:
    """Selector-owned fields needed by the observational occupancy check."""

    target_unit_kind: str
    target_section: str | None
    target_paragraph: str | None
    target_item: str | None


def _section_occupancy_target_view(op: AmendmentOp) -> _SectionOccupancyTargetView:
    """Project only the occupancy fields from the stored typed selector."""

    target_section: str | None = None
    target_paragraph: str | None = None
    target_item: str | None = None
    target_subitem: str | None = None
    for segment in op.target_selector.relative_path:
        if segment.kind == "section":
            target_section = segment.label
        elif segment.kind == "subsection":
            target_paragraph = segment.label
        elif segment.kind == "item":
            target_item = segment.label
        elif segment.kind == "subitem":
            target_subitem = segment.label
    return _SectionOccupancyTargetView(
        target_unit_kind=op.target_selector.major_kind(),
        target_section=target_section,
        target_paragraph=target_paragraph,
        target_item=target_item or target_subitem,
    )


@dataclass(frozen=True, slots=True)
class FiSectionResolverAttempt:
    """One canonical resolver result and its single binding projection.

    The ladder result is retained as evidence. Section apply validates that it
    agrees with the binding and then consumes ``binding.target_path`` as the
    mutation-facing target.
    """

    resolution: SectionPathResolution
    binding: ResolverBinding | None
    rejection_diagnostic: str = ""

    def __post_init__(self) -> None:
        if type(self.resolution) is not SectionPathResolution:
            raise TypeError("resolution must be exactly SectionPathResolution")
        if (self.binding is None) == (not self.rejection_diagnostic):
            raise ValueError(
                "resolver attempt requires exactly one binding or rejection diagnostic"
            )
        if self.binding is not None and type(self.binding) is not ResolverBinding:
            raise TypeError("binding must be exactly ResolverBinding or None")
        if self.rejection_diagnostic:
            diagnostic = nfc(self.rejection_diagnostic.strip())[:400]
            if diagnostic != self.rejection_diagnostic:
                raise ValueError(
                    "rejection_diagnostic must be bounded canonical NFC text"
                )


@dataclass(frozen=True, slots=True)
class FiSectionResolutionPreparation:
    """One pre-write section resolution and its optional structural binding."""

    resolution: SectionPathResolution | None
    attempt: FiSectionResolverAttempt | None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.resolution is not None and type(
            self.resolution
        ) is not SectionPathResolution:
            raise TypeError(
                "resolution must be exactly SectionPathResolution or None"
            )
        if self.attempt is not None:
            if type(self.attempt) is not FiSectionResolverAttempt:
                raise TypeError(
                    "attempt must be exactly FiSectionResolverAttempt or None"
                )
            if self.resolution != self.attempt.resolution:
                raise ValueError(
                    "section preparation attempt differs from its resolution"
                )
        if self.resolution is None and self.attempt is not None:
            raise ValueError(
                "section preparation cannot carry an attempt without resolution"
            )


class FiSectionResolverAttemptRecorder(Protocol):
    """Output-only observer of the canonical section resolver attempt."""

    def record_environment(
        self,
        *,
        path_hint: tuple[tuple[str, str], ...] | None,
        standalone_section_targets: "frozenset[StandaloneSectionTarget]",
        atomic_subsection_wave_authorization_present: bool,
        atomic_subsection_wave_block_present: bool,
        migration_history_seed: "tuple[MigrationEvent, ...]",
        replay_history_seed: "tuple[LegalOperation, ...]",
    ) -> None: ...

    def record(
        self,
        state: "ReplayState",
        rop: ResolvedOp,
        attempt: FiSectionResolverAttempt,
    ) -> None: ...

    def record_prefetched_observation(
        self, observation: "FiSectionApplyObservation"
    ) -> None:
        """Append a detached capture observation without re-projecting."""
        ...

    def record_terminal(self, result: "ApplyResolvedOpResult") -> None:
        """Observe the typed terminal after apply has made every audit."""
        ...


def _chapter_from_section_path(path: Path) -> str | None:
    return next((lbl for kind, lbl in path if kind == "chapter"), None)


def _part_from_section_path(path: Path) -> str | None:
    return next((lbl for kind, lbl in path if kind == "part"), None)


def _resolve_explicit_chapter_unique_global_fallback(
    *,
    global_path: Path,
    global_chapter: str | None,
    target_chapter: str,
    global_part: str | None,
    target_part: str | None,
    ctx_label: str,
    is_special_insert: bool,
) -> tuple[Path | None, str | None]:
    if is_special_insert and global_chapter is None:
        logger.debug(
            "  %s → rejected root-level unique global fallback for chapter-scoped special insert",
            ctx_label,
        )
        return None, None
    if global_chapter == target_chapter:
        if target_part is not None and global_part != target_part:
            logger.debug(
                "  %s → rejected unique global fallback across part boundary (%s != %s)",
                ctx_label,
                global_part,
                target_part,
            )
            return None, None
        logger.debug("  %s → chapter fallback (unique global)", ctx_label)
        return global_path, "inferred_from_live_unique"
    if global_chapter is None:
        logger.debug(
            "  %s → rejected root-level unique global fallback for explicit chapter scope",
            ctx_label,
        )
        return None, None
    logger.debug(
        "  %s → rejected unique global fallback across chapter boundary (%s != %s)",
        ctx_label,
        global_chapter,
        target_chapter,
    )
    return None, None


def _resolve_carried_chapter_unique_global_fallback(
    *,
    global_path: Path,
    global_chapter: str | None,
    target_chapter: str,
    global_part: str | None,
    target_part: str | None,
    ctx_label: str,
    is_special_insert: bool,
    move_clause_target_unit_kind: str | None,
) -> tuple[Path | None, str | None]:
    if global_chapter == target_chapter:
        if target_part is not None and global_part != target_part:
            logger.debug(
                "  %s → rejected unique global fallback across part boundary (%s != %s)",
                ctx_label,
                global_part,
                target_part,
            )
            return None, None
        if move_clause_target_unit_kind is None:
            logger.debug("  %s → chapter fallback (unique global)", ctx_label)
        else:
            logger.debug("  %s → move-tail source fallback (unique global)", ctx_label)
        return global_path, "inferred_from_live_unique"
    if global_chapter is None:
        logger.debug(
            "  %s → rejected root-level unique global fallback for carried chapter scope",
            ctx_label,
        )
        return None, None
    logger.debug(
        "  %s → rejected unique global fallback across chapter boundary (%s != %s)",
        ctx_label,
        global_chapter,
        target_chapter,
    )
    return None, None


def observe_fi_section_occupancy(
    state: "ReplayState",
    sec_path: Path | None,
) -> OccupancyClass:
    """Observe one exact FI section slot without authorizing mutation."""
    if sec_path is None:
        return OccupancyClass.ABSENT
    node = _tops.resolve(state.ir, sec_path)
    if node is None:
        return OccupancyClass.ABSENT
    if node.attrs.get("lawvm_repeal_placeholder") == "1":
        return OccupancyClass.TOMBSTONE
    return OccupancyClass.SUBSTANTIVE


def _observe_occupancy_transition(
    op: AmendmentOp,
    sec_path: Path | None,
    state: "ReplayState",
    ctx_label: str,
) -> None:
    """Observational occupancy check: log a warning for invalid transitions."""
    action = _OP_TYPE_TO_ACTION.get(op.op_type or "")
    if action is None:
        return
    target = _section_occupancy_target_view(op)
    if target.target_unit_kind != "section" or target.target_paragraph or target.target_item:
        return

    current = observe_fi_section_occupancy(state, sec_path)
    try:
        validate_transition(OccupancyAction(action), current)
    except InvalidOccupancyTransition as exc:
        logger.debug(
            "  %s → occupancy violation: §%s is %s but action is %r — %s",
            ctx_label,
            target.target_section,
            current.value,
            action,
            exc,
        )


def _resolve_unscoped_placeholder_shadowed_by_unique_substantive(
    state: "ReplayState",
    target_norm: str,
) -> tuple[Path | None, SectionPathResolutionReason | None]:
    label_norm = normalized_label_key(target_norm)
    matches = [
        _tops._as_path(path)
        for path in (state.provision_index[("section", label_norm)] if ("section", label_norm) in state.provision_index else [])
    ]
    if len(matches) < 2:
        return None, None

    substantive_paths: list[Path] = []
    for path in matches:
        node = _tops.resolve(state.ir, path)
        if node is None:
            continue
        if node.attrs.get("lawvm_repeal_placeholder") == "1":
            continue
        substantive_paths.append(path)

    if len(substantive_paths) != 1:
        return None, None
    return substantive_paths[0], SectionPathResolutionReason.LIVE_UNIQUE_SUBSTANTIVE_OVER_PLACEHOLDER


def _resolve_section_path_with_fallbacks_core(
    state: "ReplayState",
    rop: ResolvedOp,
    muutos_ir,
    path_hint: Path | None,
    ctx_label: str,
    migration_ledger=None,
) -> SectionPathResolution:
    """Find section path in state using all fallback strategies.

    Returns:
        Typed resolution result. ``reason_code`` is populated when resolution
        fell back to a live-unique match after the scoped lookup failed.
    """
    lookup_scope = rop.resolved_section_lookup_scope_view
    target_norm = lookup_scope.target_norm
    _target_chapter = lookup_scope.target_chapter
    _target_part = lookup_scope.target_part
    _target_section = rop.resolved_target_label
    _move_clause_target_unit_kind = rop.move_clause_target_unit_kind
    taken_rung: str | None = None
    sec_path = _valid_target_path_hint(
        state,
        target_unit_kind=rop.target_unit_kind,
        target_norm=lookup_scope.target_norm,
        target_chapter=lookup_scope.target_chapter,
        target_part=lookup_scope.target_part,
        path_hint=path_hint,
    )
    if sec_path is not None:
        taken_rung = RUNG_PATH_HINT_VALIDATED
    else:
        sec_path = state.find_section_path(
            lookup_scope.target_norm,
            lookup_scope.target_chapter,
            lookup_scope.target_part,
        )
        if sec_path is not None:
            taken_rung = RUNG_SCOPED_FIND
    sec_path = _tops._as_path(sec_path) if sec_path is not None else None

    # Same-wave relabels can make later old-address section/subsection ops
    # resolvable only through the migration ledger. Use that exact lineage
    # evidence rather than widening lookup globally.
    target_address = rop.resolved_target_address
    if (
        sec_path is None
        and migration_ledger is not None
        and target_address is not None
        and same_wave_migration_follow_is_allowed(rop)
    ):
        op_effective = migration_lower_bound_for_op(rop)
        migrated = migration_ledger.current_address_with_prefix_migrations(
            target_address, not_before=op_effective
        )
        if migrated != target_address:
            migrated_labels = {kind: label for kind, label in migrated.path}
            migrated_section = migrated_labels.get("section")
            migrated_chapter = migrated_labels.get("chapter")
            migrated_part = migrated_labels.get("part")
            if migrated_section:
                migrated_path = state.find_section_path(
                    migrated_section,
                    migrated_chapter,
                    migrated_part,
                )
                migrated_path = _tops._as_path(migrated_path) if migrated_path is not None else None
                if migrated_path is not None:
                    logger.debug(
                        "  %s → same-wave migration follow (%s -> %s)",
                        ctx_label,
                        target_address,
                        LegalAddress(path=migrated_path),
                    )
                    return SectionPathResolution(
                        path=migrated_path,
                        reason_code=SectionPathResolutionReason.FOLLOW_SAME_WAVE_MIGRATION,
                        rung_id=RUNG_MIGRATION_LEDGER_FOLLOW,
                    )

    target_address_has_descendant = target_address is not None and any(
        kind in {"subsection", "item"} for kind, _label in target_address.path
    )
    if (
        sec_path is not None
        and not _target_chapter
        and not _target_part
        and rop.targets_whole_unit("section")
    ):
        sec_node = _tops.resolve(state.ir, sec_path)
        if sec_node is not None and sec_node.attrs.get("lawvm_repeal_placeholder") == "1":
            substantive_path, fallback_reason = _resolve_unscoped_placeholder_shadowed_by_unique_substantive(
                state,
                target_norm,
            )
            if substantive_path is not None:
                logger.debug(
                    "  %s → unscoped section fallback prefers unique substantive over repeal placeholder",
                    ctx_label,
                )
                return SectionPathResolution(
                    path=substantive_path,
                    reason_code=fallback_reason,
                    rung_id=RUNG_PLACEHOLDER_SHADOW_FALLBACK,
                    global_candidate_count=len(
                        state.provision_index[("section", normalized_label_key(target_norm))] if ("section", normalized_label_key(target_norm)) in state.provision_index else []
                    ),
                )

    if (
        sec_path is None
        and not _target_chapter
        and not _target_part
        and not target_address_has_descendant
        and rop.targets_whole_unit("section")
    ):
        substantive_path, fallback_reason = (
            _resolve_unscoped_placeholder_shadowed_by_unique_substantive(
                state,
                target_norm,
            )
        )
        if substantive_path is not None:
            return SectionPathResolution(
                path=substantive_path,
                reason_code=fallback_reason,
                rung_id=RUNG_PLACEHOLDER_SHADOW_FALLBACK,
                global_candidate_count=len(
                    state.provision_index[
                        ("section", normalized_label_key(target_norm))
                    ]
                    if ("section", normalized_label_key(target_norm))
                    in state.provision_index
                    else []
                ),
            )
    # Pattern E guard: when an UNCOVERED BODY RECOVERY op has no chapter
    # context but the section label is ambiguous (exists in multiple chapters),
    # the un-scoped lookup resolves to an arbitrary chapter.  Reject the path
    # to prevent applying one chapter's content to another chapter's
    # identically-numbered section.  PEG-compiled ops are exempt because they
    # are typically correct even without chapter context (the johtolause
    # usually targets the main section).
    _is_uncovered = rop.uses_uncovered_body_recovery
    if (
        sec_path is not None
        and not _target_chapter
        and _target_section
        and _is_uncovered
        and _target_section in state.duplicate_section_labels
    ):
        scoped_candidates = section_candidate_paths(
            state.ir,
            target_section=target_norm,
            target_chapter=None,
            target_part=_target_part,
            provision_index=state.provision_index,
        )
        if len(scoped_candidates) != 1:
            logger.debug(
                "  %s → rejecting ambiguous uncovered-body section %s "
                "(scoped duplicate census=%d)",
                ctx_label,
                target_norm,
                len(scoped_candidates),
            )
            sec_path = None
            taken_rung = RUNG_UNCOVERED_BODY_AMBIGUITY

    allow_unique_global_fallback = (
        rop.resolved_action_type != "INSERT"
        or rop.effective_target_special in {"otsikko", "otsikko_edella", "johd"}
        or (
            rop.resolved_action_type == "INSERT"
            and target_address is not None
            and any(kind in {"subsection", "item"} for kind, _label in target_address.path)
        )
    )
    scope_confidence = runtime_scope_confidence_for_op(rop)
    scope_is_explicit = scope_confidence is None or scope_confidence.is_explicit
    if sec_path is None and not _target_chapter and target_address_has_descendant:
        _idx = state.provision_index
        global_path = _tops.find(state.ir, "section", target_norm, label_index=_idx)
        if global_path is not None:
            label_norm = normalized_label_key(target_norm)
            n_matches = len(_idx[("section", label_norm)] if ("section", label_norm) in _idx else [])
            global_path = _tops._as_path(global_path)
            if n_matches == 1 and (
                _target_part is None
                or _part_from_section_path(global_path) == _target_part
            ):
                return SectionPathResolution(
                    path=global_path,
                    reason_code=SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK,
                    rung_id=RUNG_UNIQUE_GLOBAL_FALLBACK,
                    global_candidate_count=n_matches,
                )
    if sec_path is None and _target_chapter and allow_unique_global_fallback:
        _idx = state.provision_index
        global_path = _tops.find(state.ir, "section", target_norm, label_index=_idx)
        if global_path is not None:
            label_norm = normalized_label_key(target_norm)
            n_matches = len(_idx[("section", label_norm)] if ("section", label_norm) in _idx else [])
            if n_matches == 1:
                global_path = _tops._as_path(global_path)
                global_chapter = _chapter_from_section_path(global_path)
                global_part = _part_from_section_path(global_path)
                is_special_insert = (
                    rop.resolved_action_type == "INSERT"
                    and rop.effective_target_special in {"otsikko", "otsikko_edella", "johd"}
                )
                is_descendant_insert = rop.resolved_action_type == "INSERT" and target_address_has_descendant
                # A descendant-target op (subsection/momentti/item scope) edits
                # INSIDE an existing section; it never moves or re-creates the
                # section itself. When the carried chapter scope (e.g. a
                # johtolause "2 luvun" prefix that bled onto a later bare "N §"
                # citation) cannot bind but the section label is globally unique,
                # bind that section IN PLACE — including when it lives at root
                # level (no chapter). This mirrors the descendant-INSERT case and
                # is the counterpart, for non-INSERT descendant edits, of the
                # unscoped descendant fallback above (2004/629 §18 3 mom, whose
                # base section is chapter-less while the op carries "2 luku").
                is_descendant_edit = (
                    rop.resolved_action_type != "INSERT" and target_address_has_descendant
                )
                if (is_descendant_insert or is_descendant_edit) and (
                    _target_part is None or global_part == _target_part
                ):
                    return SectionPathResolution(
                        path=global_path,
                        reason_code=SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK,
                        rung_id=RUNG_UNIQUE_GLOBAL_FALLBACK,
                        global_candidate_count=n_matches,
                    )
                # Cross-chapter and root-level fallbacks are deferred to the
                # move+replace mechanism in _apply_whole_section_op.  Returning
                # a path here would cause the section to be modified in-place at
                # the wrong location instead of being properly moved/created in
                # the target chapter.
                if scope_is_explicit:
                    sec_path, scope_reason = _resolve_explicit_chapter_unique_global_fallback(
                        global_path=global_path,
                        global_chapter=global_chapter,
                        target_chapter=_target_chapter,
                        global_part=global_part,
                        target_part=_target_part,
                        ctx_label=ctx_label,
                        is_special_insert=is_special_insert,
                    )
                else:
                    sec_path, scope_reason = _resolve_carried_chapter_unique_global_fallback(
                        global_path=global_path,
                        global_chapter=global_chapter,
                        target_chapter=_target_chapter,
                        global_part=global_part,
                        target_part=_target_part,
                        ctx_label=ctx_label,
                        is_special_insert=is_special_insert,
                        move_clause_target_unit_kind=_move_clause_target_unit_kind,
                    )
                return SectionPathResolution(
                    path=sec_path,
                    reason_code=(
                        SectionPathResolutionReason.LIVE_UNIQUE_GLOBAL_FALLBACK
                        if scope_reason == "inferred_from_live_unique"
                        else None
                    ),
                    rung_id=RUNG_UNIQUE_GLOBAL_FALLBACK if sec_path is not None else taken_rung,
                    global_candidate_count=n_matches,
                )

    return SectionPathResolution(path=sec_path, rung_id=taken_rung)


def _resolve_section_path_with_fallbacks(
    state: "ReplayState",
    rop: ResolvedOp,
    muutos_ir,
    path_hint: Path | None,
    ctx_label: str,
    migration_ledger=None,
) -> SectionPathResolution:
    """Run the incumbent ladder and attach its candidate census as evidence."""

    resolution = _resolve_section_path_with_fallbacks_core(
        state,
        rop,
        muutos_ir,
        path_hint,
        ctx_label,
        migration_ledger=migration_ledger,
    )
    lookup_scope = rop.resolved_section_lookup_scope_view
    target_norm = lookup_scope.target_norm
    if not target_norm:
        return resolution
    candidates = section_candidate_paths(
        state.ir,
        target_section=target_norm,
        target_chapter=lookup_scope.target_chapter,
        target_part=lookup_scope.target_part,
        provision_index=state.provision_index,
    )
    complete = True
    if resolution.path is not None and resolution.path not in candidates:
        # A named migration/global fallback may intentionally bind outside the
        # declared scope. Keep that path visible, but mark the census partial
        # instead of presenting it as the complete scoped population.
        candidates = (*candidates, resolution.path)
        complete = False
    return dc_replace(
        resolution,
        candidate_set=ResolverCandidateSet(paths=candidates, complete=complete),
        candidate_occurrence_count=len(candidates),
    )


SECTION_LADDER_POLICY_ID = "fi.section_ladder.v0"


def same_wave_migration_follow_is_allowed(rop: ResolvedOp) -> bool:
    """Whether a later op may follow a same-wave relabel migration.

    Whole-section INSERTs are the counterexample: in phrases like
    ``lisätään uusi 24 e §, jolloin nykyinen 24 e § siirtyy 24 f §:ksi``,
    the relabel explicitly vacates ``24e`` so the inserted section can occupy
    that old label. Following the migration would insert the new payload at the
    destination and overwrite/mislabel the moved old section. Descendant INSERTs
    may still follow the moved section because they amend the continuing
    provision rather than claim the vacated whole-section slot.

    Replacement ops that have already been explicitly rebased from a same-wave
    renumber source to its destination are another counterexample: following the
    migration again targets the provision that moved away from that destination.
    """
    if (
        has_recognizer(rop.provenance, RecognizerId.REBASE_DUPLICATE_TARGET_SHIFTED_REPLACE)
        or has_recognizer(rop.provenance, RecognizerId.REBASE_REPLACED_RENUMBER_SOURCE)
    ):
        return False
    if rop.resolved_action_type != "INSERT":
        return True
    target_address = rop.resolved_target_address
    return target_address is not None and any(
        kind in {"subsection", "item"} for kind, _label in target_address.path
    )


def section_resolver_binding(
    rop: ResolvedOp,
    resolution: SectionPathResolution,
    ctx_label: str,
) -> ResolverBinding:
    """Project the section ladder outcome into the apply-facing binding.

    The binding records the rung and complete candidate evidence. Section
    apply checks its path against the retained ladder result and consumes this
    binding path for the write; this helper itself remains a pure projection
    and never authorizes mutation.
    """
    target_address = rop.resolved_target_address
    target_text = (
        str(target_address) if target_address is not None else (rop.target_norm or "")
    )
    rung_id = resolution.rung_id
    ambiguous_by_census = (
        resolution.path is None
        and (
            (
                resolution.candidate_set is not None
                and resolution.candidate_set.complete
                and resolution.candidate_set.candidate_count > 1
            )
            or (resolution.candidate_occurrence_count or 0) > 1
        )
    )
    if resolution.path is not None:
        status = "resolved"
    elif rung_id == RUNG_UNCOVERED_BODY_AMBIGUITY or ambiguous_by_census:
        status = "ambiguous"
    else:
        status = "not_found"
    widening = resolution.path is not None and rung_id in WIDENING_RUNG_IDS
    fallback_rule_id = (
        (resolution.reason_code or rung_id) if widening else None
    )
    candidate_set = resolution.candidate_set
    if candidate_set is not None and candidate_set.candidate_count <= 1 and candidate_set.complete:
        # A resolved singleton is already fully represented by target_path;
        # retain the explicit set only where it adds ambiguity/fallback
        # evidence and avoid changing established singleton account roots.
        candidate_set = None
    candidate_count = resolution.global_candidate_count
    if resolution.candidate_occurrence_count is not None:
        # ``ResolverCandidateSet`` canonicalizes duplicate paths, so its
        # ``candidate_count`` alone must not be used as the occurrence
        # population when the set was dropped. Keep the resolver's exact
        # occurrence count there; a proved-empty census therefore also binds
        # as count 0. A retained complete set keeps its canonical path count
        # so the core carrier's complete-set invariant stays exact; the
        # ambiguity status still carries the duplicate occurrence.
        occurrence_count = resolution.candidate_occurrence_count
        if candidate_set is None:
            candidate_count = max(candidate_count or 0, occurrence_count)
        else:
            candidate_count = max(
                candidate_count or 0,
                candidate_set.candidate_count,
                occurrence_count if not candidate_set.complete else 0,
            )
    if candidate_set is not None:
        candidate_count = max(candidate_count or 0, candidate_set.candidate_count)
    return ResolverBinding(
        binding_id=binding_id_for(
            op_label=ctx_label,
            target_text=target_text,
            rung_id=rung_id,
            target_path=resolution.path,
        ),
        op_label=ctx_label,
        target_text=target_text,
        target_path=resolution.path,
        binding_status=status,
        policy_id=SECTION_LADDER_POLICY_ID,
        rung_id=rung_id,
        candidate_count=candidate_count,
        fallback_used=widening,
        fallback_rule_id=fallback_rule_id,
        rejection_reasons=(
            ("duplicate_section_label_across_chapters",)
            if rung_id == RUNG_UNCOVERED_BODY_AMBIGUITY or ambiguous_by_census
            else ()
        ),
        candidate_set=candidate_set,
    )


CONTAINER_TARGET_POLICY_ID = "fi.container_target.v0"


def container_resolver_binding(
    *,
    kind: str,
    label: str,
    target_part: str | None,
    resolution: ContainerPathResolution,
    ctx_label: str,
) -> ResolverBinding:
    """Project a container (chapter/part) target resolution into its binding.

    Unlike the section ladder's passive projection, the container family
    CONSUMES this binding: ``_apply_container_op`` takes its target path from
    ``binding.target_path`` (apply contract §3 step 3). The container ladder
    has a single scoped-find rung — there is no widening fallback: a declared
    part scope either resolves within that part or the binding is not_found.
    """
    scope_prefix = f"part:{target_part}/" if target_part else ""
    target_text = f"{scope_prefix}{kind}:{label}"
    rung_id = resolution.rung_id
    status = "resolved" if resolution.path is not None else "not_found"
    return ResolverBinding(
        binding_id=binding_id_for(
            op_label=ctx_label,
            target_text=target_text,
            rung_id=rung_id,
            target_path=resolution.path,
        ),
        op_label=ctx_label,
        target_text=target_text,
        target_path=resolution.path,
        binding_status=status,
        policy_id=CONTAINER_TARGET_POLICY_ID,
        rung_id=rung_id,
        candidate_count=resolution.candidate_count,
        fallback_used=False,
        fallback_rule_id=None,
    )
def _move_rider_origin_path(
    state: "ReplayState",
    rop: ResolvedOp,
) -> Path | None:
    """Resolve a legacy destination-scoped move rider's unique ORIGIN slot.

    The canonical source-bound route is handled by
    ``_move_rider_landed_destination_path`` below. This path remains only for
    explicitly typed older producers whose target already names the
    destination; it is never a raw-text or document-order recovery.
    """
    lookup_scope = rop.resolved_section_lookup_scope_view
    if not lookup_scope.target_norm:
        return None
    label_norm = normalized_label_key(lookup_scope.target_norm)
    matches = [
        _tops._as_path(path)
        for path in (state.provision_index[("section", label_norm)] if ("section", label_norm) in state.provision_index else [])
    ]
    if len(matches) != 1:
        return None
    origin = matches[0]
    origin_chapter = _chapter_from_section_path(origin)
    origin_part = _part_from_section_path(origin)
    if rop.move_clause_target_unit_kind == "chapter":
        if not lookup_scope.target_chapter or origin_chapter == lookup_scope.target_chapter:
            return None
    elif rop.move_clause_target_unit_kind == "part":
        if not lookup_scope.target_part or origin_part == lookup_scope.target_part:
            return None
    else:
        return None
    return origin


def _move_rider_landed_destination_path(
    state: "ReplayState",
    rop: ResolvedOp,
) -> Path | None:
    """Resolve the exact destination after a source-bound move precreate.

    Canonical FI lowering keeps the source address on ``ResolvedOp`` and
    carries the move destination separately.  The precreate migration runs
    before the per-op occupancy closure, so the source slot is absent and the
    landed destination is the slot that the following whole-section replace
    consumes.  This helper only uses that typed destination plus an explicit
    source-part inheritance rule; it never falls back to document order.
    """
    address = rop.resolved_destination_address
    destination_labels = (
        {kind: label for kind, label in address.path}
        if address is not None
        else {}
    )
    destination_kind = rop.move_clause_target_unit_kind
    if destination_kind == "chapter":
        destination_chapter = normalized_label_key(
            destination_labels.get("chapter") or rop.move_clause_target_chapter or ""
        )
        if not destination_chapter:
            return None
    elif destination_kind == "part":
        destination_chapter = ""
    else:
        return None
    source_labels = (
        {kind: label for kind, label in rop.resolved_target_address.path}
        if rop.resolved_target_address is not None
        else {}
    )
    destination_part = normalized_label_key(
        destination_labels.get("part")
        or rop.move_clause_target_part
        or (
            source_labels.get("part")
            if destination_kind == "chapter"
            else ""
        )
        or ""
    )
    section_label = normalized_label_key(rop.resolved_target_section_label or "")
    if not section_label:
        return None
    candidates: list[Path] = []
    section_key = ("section", section_label)
    section_paths = live_provision_paths(state.provision_index, section_key)
    for raw_path in section_paths:
        path = _tops._as_path(raw_path)
        labels = {kind: label for kind, label in path}
        if destination_chapter and normalized_label_key(labels.get("chapter", "")) != destination_chapter:
            continue
        if destination_part and normalized_label_key(labels.get("part", "")) != destination_part:
            continue
        if destination_kind == "chapter" and not destination_part:
            source_chapter = normalized_label_key(source_labels.get("chapter", ""))
            if source_chapter and normalized_label_key(labels.get("chapter", "")) == source_chapter:
                continue
        elif destination_kind == "part":
            source_part = normalized_label_key(source_labels.get("part", ""))
            if source_part and normalized_label_key(labels.get("part", "")) == source_part:
                continue
        if _tops.resolve(state.ir, path) is not None:
            candidates.append(path)
    return candidates[0] if len(candidates) == 1 else None


def _occupant_slot_identity(
    address: LegalAddress,
) -> tuple[
    str | None,
    tuple[tuple[str, str], ...],
    tuple[tuple[int, int], ...],
]:
    """Root, normalized path, and ordinal frame of one section slot.

    Path text alone is not the slot. A different compartment root or ordinal
    is a different address, even when the normalized labels coincide.
    """

    return (
        address.root,
        tuple(
            (kind, normalized_label_key(label)) for kind, label in address.path
        ),
        address.ordinals,
    )


def _occupant_installer(
    replay_history_ops: "Sequence[LegalOperation] | None",
    target_address: LegalAddress | None,
) -> "LegalOperation | None":
    """Return the latest prior installation in the same apply slot.

    The fold can install a deferred twin before applying a temporary insert,
    or retain an expired version before a later re-insert. Preserve the
    installer itself so read-time scheduling can check the exact write.
    """
    if not replay_history_ops or target_address is None:
        return None
    target_key = _occupant_slot_identity(target_address)
    if not target_key[1] or target_key[1][-1][0] != "section":
        return None
    for lo in reversed(replay_history_ops):
        action = lo.action.value
        if action not in ("insert", "replace"):
            continue
        if lo.target is None or not lo.target.path:
            continue
        if lo.target.special is not None:
            continue
        if _occupant_slot_identity(lo.target) != target_key:
            continue
        source = lo.source
        if source is None or not source.effective:
            return None
        return lo
    return None


def _base_frame_substantive_child_kinds(rop: ResolvedOp) -> tuple[str, ...]:
    """Return the payload witness for an empty-frame whole-section REPLACE.

    Historical codes (e.g. 1734/4-000, 1868/31-000) carry sparse base text:
    a section the amendment REPLACE-targets simply does not exist in the base
    IR yet, so the slot resolves ABSENT and the apply turns the REPLACE into a
    create that installs the carried section body. That is the intended outcome
    for these codes, not a contradicted occupancy precondition — so it is not an
    occupancy violation. Recognised by: a whole-section REPLACE whose payload is
    a substantive section IR (carries more than a heading/num shell). A REPLACE
    that resolves ABSENT with no substantive payload (a genuine dropped-create)
    is NOT gated here and remains a violation.
    """
    if rop.resolved_action_type != "REPLACE":
        return ()
    if not rop.targets_whole_unit("section"):
        return ()
    if (
        rop.effective_target_paragraph is not None
        or rop.effective_target_item_label is not None
        or rop.effective_target_special is not None
    ):
        return ()
    muutos_ir = rop.muutos_ir
    if muutos_ir is None or muutos_ir.kind is not IRNodeKind.SECTION:
        return ()
    return tuple(
        child.kind.value
        for child in muutos_ir.children
        if child.kind not in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.OMISSION}
    )


class FiOccupancyPolicyEvaluationDisposition(StrEnum):
    CHECKABLE = "checkable"
    NOT_APPLICABLE = "not_applicable"
    NAMED_EXCEPTION = "named_exception"
    UNRESOLVED = "unresolved"


class FiTemporalOccupancyExceptionKind(StrEnum):
    """Closed FI temporal coexistence proofs for an occupied section slot."""

    FORWARD_TWIN = "forward_twin"
    BOUNDED_OVERLAY = "bounded_overlay"
    SERIAL_REENACTMENT = "serial_reenactment"


_FI_OCCUPANCY_CHECKABLE_RULES = frozenset(
    {
        "ordinary_typed_occupancy_contract",
        "section_move_replace_destination_rebind",
    }
)
_FI_OCCUPANCY_UNRESOLVED_RULES = frozenset(
    {
        "typed_intent_absent",
        "section_move_replace_destination_origin_unresolved",
        "temporal_insert_history_unavailable",
    }
)
_FI_OCCUPANCY_TEMPORAL_EXCEPTION_RULES = frozenset(
    {"temporally_bounded_overlay_insert", "temporally_disjoint_twin_insert"}
)
_FI_BASE_FRAME_SUBSTANTIVE_KIND_VALUES = frozenset(
    kind.value
    for kind in IRNodeKind
    if kind not in {IRNodeKind.NUM, IRNodeKind.HEADING, IRNodeKind.OMISSION}
)


@dataclass(frozen=True, slots=True)
class FiOccupancyPolicyEvaluation:
    """Typed FI owner result for one pre-apply occupancy observation.

    This is evidence only.  ``CHECKABLE`` says the ordinary typed occupancy
    contract can be evaluated at ``observed``.  Named drafting exceptions stay
    explicit; an independent promotion runner without the history needed to
    decide one receives ``UNRESOLVED`` rather than a false blocked result.
    """

    disposition: FiOccupancyPolicyEvaluationDisposition
    observed: OccupancyClass | None
    rule_id: str
    evaluated_path: Path | None
    incoming_effective: str = ""
    incoming_expires: str = ""
    occupant_effective: str = ""
    occupant_expires: str = ""
    occupant_statute: str = ""
    occupant_op_id: str = ""
    occupant_address: LegalAddress | None = None
    temporal_exception_kind: FiTemporalOccupancyExceptionKind | None = None
    base_frame_payload_kind: str = ""
    base_frame_substantive_child_kinds: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.disposition) is not FiOccupancyPolicyEvaluationDisposition:
            raise TypeError("disposition must be exactly FiOccupancyPolicyEvaluationDisposition")
        if self.observed is not None and type(self.observed) is not OccupancyClass:
            raise TypeError("observed must be exactly OccupancyClass or None")
        if (
            self.temporal_exception_kind is not None
            and type(self.temporal_exception_kind) is not FiTemporalOccupancyExceptionKind
        ):
            raise TypeError(
                "temporal_exception_kind must be exactly "
                "FiTemporalOccupancyExceptionKind or None"
            )
        if type(self.rule_id) is not str or not self.rule_id or self.rule_id != self.rule_id.strip():
            raise ValueError("rule_id must be non-empty canonical text")
        if type(self.base_frame_payload_kind) is not str:
            raise TypeError("base_frame_payload_kind must be exactly str")
        if type(self.base_frame_substantive_child_kinds) is not tuple or any(
            type(kind) is not str or kind not in _FI_BASE_FRAME_SUBSTANTIVE_KIND_VALUES
            for kind in self.base_frame_substantive_child_kinds
        ):
            raise TypeError(
                "base_frame_substantive_child_kinds must be an exact tuple of "
                "FI-substantive IRNodeKind values"
            )
        if self.rule_id != "replace_installs_base_frame_section" and (
            self.base_frame_payload_kind or self.base_frame_substantive_child_kinds
        ):
            raise ValueError("only the base-frame rule may carry payload witness metadata")
        if self.evaluated_path is not None:
            if type(self.evaluated_path) is not tuple:
                raise TypeError("evaluated_path must be exactly tuple or None")
            if not self.evaluated_path:
                raise ValueError("evaluated_path must be non-empty when present")
            for step in self.evaluated_path:
                if (
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or not step[0]
                    or type(step[1]) is not str
                ):
                    raise TypeError("evaluated_path steps must be exact (non-empty str, str) pairs")
        metadata = (
            self.incoming_effective,
            self.incoming_expires,
            self.occupant_effective,
            self.occupant_expires,
            self.occupant_statute,
            self.occupant_op_id,
        )
        if any(type(value) is not str or value != value.strip() for value in metadata):
            raise ValueError("occupancy evaluation metadata must be canonical text")
        if self.occupant_address is not None and (
            type(self.occupant_address) is not LegalAddress
            or self.temporal_exception_kind is None
        ):
            raise ValueError("only a temporal exception may carry a typed occupant address")
        if self.disposition is FiOccupancyPolicyEvaluationDisposition.NOT_APPLICABLE:
            if self.observed is not None or self.rule_id != "target_outside_section_slot_model":
                raise ValueError("not-applicable evaluation has an incoherent rule or occupancy")
            if any(metadata) or self.temporal_exception_kind is not None:
                raise ValueError("not-applicable evaluation must not carry temporal metadata")
            return
        if self.observed is None:
            raise ValueError("every applicable occupancy evaluation requires observed occupancy")
        if self.disposition is FiOccupancyPolicyEvaluationDisposition.CHECKABLE:
            if (
                self.rule_id not in _FI_OCCUPANCY_CHECKABLE_RULES
                or any(metadata)
                or self.temporal_exception_kind is not None
            ):
                raise ValueError("checkable evaluation has an incoherent rule or metadata")
            if self.rule_id == "section_move_replace_destination_rebind":
                if self.observed is OccupancyClass.ABSENT or self.evaluated_path is None:
                    raise ValueError(
                        "move-rider rebinding requires a present origin occupancy and path"
                    )
            return
        if self.disposition is FiOccupancyPolicyEvaluationDisposition.UNRESOLVED:
            if self.rule_id not in _FI_OCCUPANCY_UNRESOLVED_RULES:
                raise ValueError("unresolved evaluation has an incoherent rule")
            if self.rule_id == "section_move_replace_destination_origin_unresolved":
                if (
                    self.observed is not OccupancyClass.ABSENT
                    or any(metadata)
                    or self.temporal_exception_kind is not None
                ):
                    raise ValueError("unresolved move origin requires absent destination occupancy")
            elif self.rule_id == "typed_intent_absent":
                if any(metadata) or self.temporal_exception_kind is not None:
                    raise ValueError("missing-intent evaluation must not carry temporal metadata")
            elif (
                self.observed is not OccupancyClass.SUBSTANTIVE
                or self.evaluated_path is None
                or not self.incoming_effective
                or not self.incoming_expires
                or self.occupant_effective
                or self.occupant_expires
                or self.occupant_statute
                or self.temporal_exception_kind is not None
            ):
                raise ValueError(
                    "unresolved temporal insert requires its known incoming window, "
                    "a substantive slot/path, and no invented occupant metadata"
                )
            else:
                effective = _require_canonical_iso_date(
                    self.incoming_effective, "incoming_effective"
                )
                expires = _require_canonical_iso_date(
                    self.incoming_expires, "incoming_expires"
                )
                if effective >= expires:
                    raise ValueError(
                        "unresolved temporal insert requires effective < expires"
                    )
            return
        if self.rule_id == "replace_installs_base_frame_section":
            if (
                self.observed is not OccupancyClass.ABSENT
                or any(metadata)
                or self.temporal_exception_kind is not None
                or self.base_frame_payload_kind != "section"
                or not self.base_frame_substantive_child_kinds
            ):
                raise ValueError(
                    "base-frame exception requires absent occupancy and its payload witness"
                )
            return
        if (
            self.rule_id not in _FI_OCCUPANCY_TEMPORAL_EXCEPTION_RULES
            or self.observed is not OccupancyClass.SUBSTANTIVE
            or self.evaluated_path is None
            or not self.incoming_effective
            or not self.incoming_expires
            or not self.occupant_effective
            or not self.occupant_statute
            or self.temporal_exception_kind is None
        ):
            raise ValueError("named temporal exception requires its complete typed metadata")
        incoming_effective = _require_canonical_iso_date(
            self.incoming_effective, "incoming_effective"
        )
        incoming_expires = _require_canonical_iso_date(
            self.incoming_expires, "incoming_expires"
        )
        occupant_effective = _require_canonical_iso_date(
            self.occupant_effective, "occupant_effective"
        )
        occupant_expires = (
            _require_canonical_iso_date(self.occupant_expires, "occupant_expires")
            if self.occupant_expires
            else None
        )
        if incoming_effective >= incoming_expires:
            raise ValueError("named temporal exception requires incoming effective < expires")
        if self.temporal_exception_kind is FiTemporalOccupancyExceptionKind.BOUNDED_OVERLAY:
            if (
                self.rule_id != "temporally_bounded_overlay_insert"
                or occupant_expires is not None
                or incoming_effective != occupant_effective
            ):
                raise ValueError("bounded-overlay evidence requires equal start dates")
        elif self.temporal_exception_kind is FiTemporalOccupancyExceptionKind.FORWARD_TWIN:
            if (
                self.rule_id != "temporally_disjoint_twin_insert"
                or occupant_expires is not None
                or not incoming_effective < incoming_expires <= occupant_effective
            ):
                raise ValueError("forward-twin evidence requires incoming end <= occupant start")
        elif (
            self.temporal_exception_kind
            is FiTemporalOccupancyExceptionKind.SERIAL_REENACTMENT
        ):
            if (
                self.rule_id != "temporally_disjoint_twin_insert"
                or occupant_expires is None
                or not occupant_effective
                < occupant_expires
                <= incoming_effective
                < incoming_expires
            ):
                raise ValueError(
                    "serial-reenactment evidence requires occupant start < end "
                    "<= incoming start < end"
                )


def _require_canonical_iso_date(value: str, field_name: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{field_name} must be a canonical ISO date") from error
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} must be a canonical ISO date")
    return parsed


def _canonical_iso_date_or_none(value: str) -> date | None:
    """Return a canonical source date, or no temporal proof for this value."""

    try:
        return _require_canonical_iso_date(value, "source date")
    except ValueError:
        return None


def _temporal_exception_kind(
    incoming_effective: str,
    incoming_expires: str,
    occupant_effective: str,
    occupant_expires: str,
) -> FiTemporalOccupancyExceptionKind | None:
    """Return a named temporal kind only when its full constructor predicate holds.

    Empty ``occupant_expires`` is the checked non-expiry those predicates
    require. A finite canonical expiry stays on the serial predicate only.
    Any other observed expiry, including an unknown non-canonical value, is
    not blanked into non-expiry.
    """

    incoming_start = _canonical_iso_date_or_none(incoming_effective)
    incoming_end = _canonical_iso_date_or_none(incoming_expires)
    occupant_start = _canonical_iso_date_or_none(occupant_effective)
    if (
        incoming_start is None
        or incoming_end is None
        or occupant_start is None
        or not incoming_start < incoming_end
    ):
        return None
    if occupant_expires == "":
        if incoming_start == occupant_start:
            return FiTemporalOccupancyExceptionKind.BOUNDED_OVERLAY
        if incoming_end <= occupant_start:
            return FiTemporalOccupancyExceptionKind.FORWARD_TWIN
        return None
    occupant_end = _canonical_iso_date_or_none(occupant_expires)
    if (
        occupant_end is not None
        and occupant_start < occupant_end <= incoming_start < incoming_end
    ):
        return FiTemporalOccupancyExceptionKind.SERIAL_REENACTMENT
    return None


def evaluate_fi_occupancy_policy(
    state: "ReplayState",
    rop: ResolvedOp,
    intent: "CanonicalIntent | None",
    sec_path: Path | None,
    *,
    replay_history_ops=None,
    require_exception_closure: bool = False,
) -> FiOccupancyPolicyEvaluation:
    """Own FI slot selection and named exceptions for occupancy consumers."""

    if type(require_exception_closure) is not bool:
        raise TypeError("require_exception_closure must be exactly bool")

    from lawvm.core.canonical_intent import Insert, NodeTarget, Replace, Repeal

    if (
        rop.resolved_action_type not in {"REPLACE", "INSERT", "REPEAL"}
        or not rop.targets_whole_unit("section")
        or rop.effective_target_paragraph is not None
        or rop.effective_target_item_label is not None
        or rop.effective_target_special is not None
    ):
        return FiOccupancyPolicyEvaluation(
            FiOccupancyPolicyEvaluationDisposition.NOT_APPLICABLE,
            None,
            "target_outside_section_slot_model",
            sec_path,
        )
    if intent is None:
        return FiOccupancyPolicyEvaluation(
            FiOccupancyPolicyEvaluationDisposition.UNRESOLVED,
            observe_fi_section_occupancy(state, sec_path),
            "typed_intent_absent",
            sec_path,
        )

    match intent:
        case (
            Replace(target=NodeTarget(address=addr))
            | Insert(target=NodeTarget(address=addr))
            | Repeal(target=NodeTarget(address=addr))
        ):
            if addr.leaf_kind() != "section":
                return FiOccupancyPolicyEvaluation(
                    FiOccupancyPolicyEvaluationDisposition.NOT_APPLICABLE,
                    None,
                    "target_outside_section_slot_model",
                    sec_path,
                )
        case _:
            return FiOccupancyPolicyEvaluation(
                FiOccupancyPolicyEvaluationDisposition.NOT_APPLICABLE,
                None,
                "target_outside_section_slot_model",
                sec_path,
            )

    evaluated_path = sec_path
    current = observe_fi_section_occupancy(state, evaluated_path)
    if (
        current is OccupancyClass.ABSENT
        and (sec_path is None or require_exception_closure)
        and isinstance(intent, Replace)
        and rop.resolved_action_type == "REPLACE"
        and rop.move_clause_target_unit_kind in ("chapter", "part")
    ):
        landed_destination_path = _move_rider_landed_destination_path(state, rop)
        if landed_destination_path is not None:
            return FiOccupancyPolicyEvaluation(
                FiOccupancyPolicyEvaluationDisposition.CHECKABLE,
                observe_fi_section_occupancy(state, landed_destination_path),
                "section_move_replace_destination_rebind",
                landed_destination_path,
            )
        origin_path = _move_rider_origin_path(state, rop)
        if origin_path is not None:
            evaluated_path = origin_path
            current = observe_fi_section_occupancy(state, origin_path)
            return FiOccupancyPolicyEvaluation(
                FiOccupancyPolicyEvaluationDisposition.CHECKABLE,
                current,
                "section_move_replace_destination_rebind",
                evaluated_path,
            )
        if require_exception_closure:
            return FiOccupancyPolicyEvaluation(
                FiOccupancyPolicyEvaluationDisposition.UNRESOLVED,
                current,
                "section_move_replace_destination_origin_unresolved",
                evaluated_path,
            )
    base_frame_child_kinds = _base_frame_substantive_child_kinds(rop)
    if (
        current is OccupancyClass.ABSENT
        and (sec_path is None or require_exception_closure)
        and isinstance(intent, Replace)
        and base_frame_child_kinds
    ):
        return FiOccupancyPolicyEvaluation(
            FiOccupancyPolicyEvaluationDisposition.NAMED_EXCEPTION,
            current,
            "replace_installs_base_frame_section",
            evaluated_path,
            base_frame_payload_kind="section",
            base_frame_substantive_child_kinds=base_frame_child_kinds,
        )

    policy = intent.contract.occupancy
    if (
        current is OccupancyClass.SUBSTANTIVE
        and isinstance(intent, Insert)
        and rop.resolved_action_type == "INSERT"
        and current not in policy.allowed_from
    ):
        incoming = rop.resolved_op_source
        installer = _occupant_installer(
            replay_history_ops, rop.resolved_target_address
        )
        occupant = installer.source if installer is not None else None
        temporal_kind: FiTemporalOccupancyExceptionKind | None = None
        if incoming is not None and occupant is not None:
            temporal_kind = _temporal_exception_kind(
                incoming.effective,
                incoming.expires,
                occupant.effective,
                occupant.expires,
            )
        if (
            temporal_kind is not None and incoming is not None
            and occupant is not None and installer is not None
        ):
            rule_id = (
                "temporally_bounded_overlay_insert"
                if temporal_kind is FiTemporalOccupancyExceptionKind.BOUNDED_OVERLAY
                else "temporally_disjoint_twin_insert"
            )
            return FiOccupancyPolicyEvaluation(
                FiOccupancyPolicyEvaluationDisposition.NAMED_EXCEPTION,
                current,
                rule_id,
                evaluated_path,
                incoming_effective=incoming.effective,
                incoming_expires=incoming.expires,
                occupant_effective=occupant.effective,
                occupant_expires=occupant.expires,
                occupant_statute=occupant.statute_id,
                occupant_op_id=installer.op_id,
                occupant_address=installer.target,
                temporal_exception_kind=temporal_kind,
            )
        bounded_candidate = (
            incoming is not None
            and _canonical_iso_date_or_none(incoming.effective) is not None
            and _canonical_iso_date_or_none(incoming.expires) is not None
            and incoming.effective < incoming.expires
        )
        if (
            require_exception_closure
            and replay_history_ops is None
            and bounded_candidate
        ):
            return FiOccupancyPolicyEvaluation(
                FiOccupancyPolicyEvaluationDisposition.UNRESOLVED,
                current,
                "temporal_insert_history_unavailable",
                evaluated_path,
                incoming_effective=incoming.effective,
                incoming_expires=incoming.expires,
            )
    return FiOccupancyPolicyEvaluation(
        FiOccupancyPolicyEvaluationDisposition.CHECKABLE,
        current,
        "ordinary_typed_occupancy_contract",
        evaluated_path,
    )


def _observed_section_address(
    target: LegalAddress | None, path: Path | None,
) -> LegalAddress | None:
    if path is None:
        return target
    if target is not None:
        if path == target.path or path == rooted_tree_path_from_legal_address(target):
            return target
        if target.root is not None or target.ordinals or target.special is not None:
            # The plain landed path cannot transport qualifiers to a different slot.
            return None
    return LegalAddress(path=path)


def _check_occupancy_policy(
    state: "ReplayState",
    rop: ResolvedOp,
    intent: "CanonicalIntent",
    sec_path: Path | None,
    ctx_label: str,
    *,
    findings_out: list[Finding] | None = None,
    replay_history_ops=None,
) -> None:
    """Observational occupancy policy check against the typed contract."""
    evaluation = evaluate_fi_occupancy_policy(
        state,
        rop,
        intent,
        sec_path,
        replay_history_ops=replay_history_ops,
    )
    if evaluation.disposition is FiOccupancyPolicyEvaluationDisposition.NOT_APPLICABLE:
        return
    target_address = _observed_section_address(
        rop.resolved_target_address, evaluation.evaluated_path,
    )
    target_detail = (
        {"target_address": legal_address_wire(target_address)}
        if target_address is not None
        else {"target_label": rop.target_norm}
    )
    if evaluation.rule_id == "section_move_replace_destination_rebind":
        logger.debug(
            "  %s → occupancy evaluated at move-rider bound slot %s "
            "(rule: section_move_replace_destination_rebind)",
            ctx_label,
            LegalAddress(path=evaluation.evaluated_path or ()),
        )
    if evaluation.disposition is FiOccupancyPolicyEvaluationDisposition.NAMED_EXCEPTION:
        if evaluation.rule_id == "replace_installs_base_frame_section":
            logger.debug(
                "  %s → occupancy skipped: base-frame-empty whole-section REPLACE install "
                "(rule: replace_installs_base_frame_section)",
                ctx_label,
            )
            return
        logger.debug(
            "  %s → %s: window %s..%s coexists with occupant %s effective %s",
            ctx_label,
            evaluation.rule_id,
            evaluation.incoming_effective,
            evaluation.incoming_expires,
            evaluation.occupant_statute,
            evaluation.occupant_effective,
        )
        if findings_out is not None:
            findings_out.append(
                Finding(
                    kind="APPLY.OCCUPANCY_TEMPORALLY_DISJOINT_INSERT",
                    role="observation",
                    stage="apply",
                    source_statute=rop.resolved_source_statute,
                    detail={
                        "ctx_label": ctx_label,
                        "op_id": rop.op_id,
                        "incoming_source_statute": rop.resolved_source_statute,
                        "disposition": evaluation.disposition.value,
                        "legacy_action": rop.resolved_action_type,
                        **target_detail,
                        "observed_occupancy": (
                            evaluation.observed.value
                            if evaluation.observed is not None
                            else ""
                        ),
                        "evaluated_path": (
                            [list(step) for step in evaluation.evaluated_path]
                            if evaluation.evaluated_path is not None
                            else []
                        ),
                        "incoming_effective": evaluation.incoming_effective,
                        "incoming_expires": evaluation.incoming_expires,
                        "occupant_effective": evaluation.occupant_effective,
                        "occupant_expires": evaluation.occupant_expires,
                        "occupant_source_statute": evaluation.occupant_statute,
                        "occupant_op_id": evaluation.occupant_op_id,
                        "occupant_address": legal_address_wire(evaluation.occupant_address),
                        "rule_id": evaluation.rule_id,
                        "temporal_exception_kind": (
                            evaluation.temporal_exception_kind.value
                            if evaluation.temporal_exception_kind is not None
                            else ""
                        ),
                    },
                    blocking=False,
                )
            )
        return
    current = evaluation.observed
    if current is None:
        return
    policy = intent.contract.occupancy
    if current not in policy.allowed_from:
        allowed_from = sorted(c.value for c in policy.allowed_from)
        if replay_verbose_enabled():
            logger.warning(
                "  %s → occupancy policy violation: §%s is %s, not in allowed_from %s",
                ctx_label,
                rop.target_norm,
                current.value,
                set(allowed_from),
            )
        if findings_out is not None:
            source = rop.resolved_op_source
            findings_out.append(
                Finding(
                    kind="APPLY.OCCUPANCY_POLICY_VIOLATION",
                    role="observation",
                    stage="apply",
                    source_statute=rop.resolved_source_statute,
                    detail={
                        "ctx_label": ctx_label,
                        "op_id": rop.op_id,
                        "legacy_action": rop.resolved_action_type,
                        "incoming_source_statute": rop.resolved_source_statute,
                        "incoming_effective": (
                            source.effective
                            if source is not None and source.statute_id == rop.resolved_source_statute else ""
                        ),
                        **target_detail,
                        "current_occupancy": current.value,
                        "allowed_from": allowed_from,
                        "primary_expected_from": sorted(c.value for c in policy.primary_expected_from),
                        "strict_disposition": "record",
                    },
                    blocking=False,
                )
            )
    elif current not in policy.primary_expected_from:
        # Allowed but non-primary: e.g. a REPLACE landing on a tombstone
        # (the legitimate reenactment lane) or an INSERT/REPEAL touching a
        # slot that is not in its primary expected class. Recorded as an
        # observation for triage; it is not a rejection.
        logger.debug(
            "  %s → occupancy policy note: §%s is %s (allowed but not primary expected)",
            ctx_label,
            rop.target_norm,
            current.value,
        )
        if findings_out is not None:
            findings_out.append(
                Finding(
                    kind="APPLY.OCCUPANCY_POLICY_VIOLATION",
                    role="observation",
                    stage="apply",
                    source_statute=rop.resolved_source_statute,
                    detail={
                        "ctx_label": ctx_label,
                        "op_id": rop.op_id,
                        "legacy_action": rop.resolved_action_type,
                        **target_detail,
                        "current_occupancy": current.value,
                        "allowed_from": sorted(c.value for c in policy.allowed_from),
                        "primary_expected_from": sorted(
                            c.value for c in policy.primary_expected_from
                        ),
                        "strict_disposition": "record",
                        "allowed_non_primary": True,
                    },
                    blocking=False,
                )
            )
