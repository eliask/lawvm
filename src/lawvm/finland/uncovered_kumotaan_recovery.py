"""Uncovered ``kumotaan`` repeal recovery for Finland replay."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, List, Optional, Sequence, Set, cast

from lawvm.core import tree_ops as _tops
from lawvm.core.compile_result import SourcePathology, StrictProfile
from lawvm.core.elaboration_context import TargetUnitKind
from lawvm.core.ir import LegalAddress, OperationSource
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import normalized_label_key
from lawvm.finland.apply_ir_ops import _build_repeal_placeholder_ir
from lawvm.finland.fallback_op_ids import mint_addressed_recovery_op_id
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.kumotaan import (
    _extract_kumotaan_chapter_section_map,
    _extract_kumotaan_container_refs,
)
from lawvm.finland.ops import AmendmentOp, OpType
from lawvm.finland.replay_capture import ReplayLegalOperationCaptureList
from lawvm.finland.replay_notices import replay_print as _replay_print
from lawvm.finland.scoped_section_resolver import section_paths_for_label
from lawvm.finland.source_pathology import build_same_effective_container_repeal_shadowed_pathology
from lawvm.finland.uncovered_recovery_findings import KumotaanRecoveryFindingEmitter

if TYPE_CHECKING:
    from lawvm.finland.apply_loop_state import PrimaryTimelineOwnership
    from lawvm.finland.statute import ReplayState, StatuteContext

FI_RECOVERY_UNCOVERED_KUMOTAAN_RULE_ID = "fi.recovery.uncovered_kumotaan"


@dataclass(frozen=True, slots=True)
class CoveredContainerKey:
    """Container already owned by a parsed repeal operation."""

    target_unit_kind: str
    label: str


@dataclass(frozen=True, slots=True)
class CoveredSectionKey:
    """Declared section owner, retaining its source chapter scope."""

    chapter: str | None
    label: str


@dataclass(frozen=True, slots=True)
class KumotaanRecoveryRequest:
    """Semantic inputs for uncovered ``kumotaan`` recovery."""

    state: "ReplayState"
    ctx: "StatuteContext"
    ops: List[AmendmentOp]
    johto: str
    amendment_id: str
    op_source: Optional[OperationSource] = None
    primary_timeline_ownership: tuple["PrimaryTimelineOwnership", ...] = ()
    strict_profile: StrictProfile | None = None
    replay_history_ops: (
        tuple[_LegalOperation, ...] | ReplayLegalOperationCaptureList | None
    ) = None


@dataclass(frozen=True, slots=True)
class KumotaanRecoverySinks:
    """Mutable evidence/output channels for uncovered ``kumotaan`` recovery."""

    lo_ops_out: Optional[List[_LegalOperation]] = None
    findings_out: Optional[List[Finding]] = None
    source_pathologies_out: Optional[List[SourcePathology]] = None


@dataclass(frozen=True, slots=True)
class KumotaanRecoveryResult:
    """Result of uncovered ``kumotaan`` recovery."""

    state: "ReplayState"


@dataclass(frozen=True, slots=True)
class _KumotaanTargetView:
    """Typed target fields used by uncovered-repeal ownership checks."""

    target_unit_kind: TargetUnitKind
    target_label: str
    target_chapter: str | None
    target_paragraph: int | None
    target_item: str | None
    target_special: str | None


def _kumotaan_target_view(op: AmendmentOp) -> _KumotaanTargetView:
    selector = op.target_selector
    focus = selector.relative_path[0]
    target_unit_kind = cast(TargetUnitKind, focus.kind)
    target_chapter = next(
        (segment.label for segment in selector.scope.path if segment.kind == "chapter"),
        None,
    )
    target_paragraph_label = next(
        (segment.label for segment in selector.relative_path if segment.kind == "subsection"),
        None,
    )
    target_paragraph = (
        int(target_paragraph_label) if target_paragraph_label is not None else None
    )
    target_item = next(
        (segment.label for segment in selector.relative_path if segment.kind == "item"),
        None,
    )
    return _KumotaanTargetView(
        target_unit_kind=target_unit_kind,
        target_label=focus.label,
        target_chapter=target_chapter,
        target_paragraph=target_paragraph,
        target_item=target_item,
        target_special=selector.special_raw,
    )


def _section_root_path(
    path: tuple[tuple[str, str], ...],
) -> tuple[tuple[str, str], ...] | None:
    normalized: list[tuple[str, str]] = []
    for kind, label in path:
        if not label:
            continue
        normalized.append((kind, _norm_num_token(label)))
        if kind == "section":
            return tuple(normalized)
    return None


def _same_amendment_non_repeal_section_paths(
    *,
    primary_timeline_ownership: tuple[
        "PrimaryTimelineOwnership", ...
    ],
) -> Set[tuple[tuple[str, str], ...]]:
    paths: Set[tuple[tuple[str, str], ...]] = set()
    for owner in primary_timeline_ownership:
        if owner.action is OpType.REPEAL or owner.target is None:
            continue
        section_path = _section_root_path(tuple(owner.target.path))
        if section_path is not None:
            paths.add(section_path)
    return paths


def _primary_ownership_blocks_section(
    candidate_path: tuple[tuple[str, str], ...],
    ownership: tuple["PrimaryTimelineOwnership", ...],
) -> bool:
    candidate_section = _section_root_path(candidate_path)
    if candidate_section is None:
        return False
    return any(
        owner.target is not None
        and _section_root_path(tuple(owner.target.path)) == candidate_section
        for owner in ownership
    )


def _prior_same_effective_container_replacement(
    *,
    lo_ops_out: Optional[Sequence[_LegalOperation]],
    op_source: Optional[OperationSource],
    amendment_id: str,
    target_path: tuple[tuple[str, str], ...],
) -> _LegalOperation | None:
    if lo_ops_out is None or op_source is None or not op_source.effective:
        return None
    for prior in reversed(lo_ops_out):
        if prior.action not in (StructuralAction.INSERT, StructuralAction.REPLACE):
            continue
        if prior.target is None or tuple(prior.target.path) != target_path:
            continue
        prior_source = prior.source
        if prior_source is None:
            continue
        if prior_source.effective != op_source.effective:
            continue
        if prior_source.statute_id == amendment_id:
            continue
        return prior
    return None


def _apply_uncovered_kumotaan_typed(
    request: KumotaanRecoveryRequest,
    sinks: Optional[KumotaanRecoverySinks] = None,
) -> KumotaanRecoveryResult:
    """Apply uncovered repeals from kumotaan clauses."""
    sinks = sinks or KumotaanRecoverySinks()
    state = request.state
    ctx = request.ctx
    ops = request.ops
    johto = request.johto
    amendment_id = request.amendment_id
    lo_ops_out = sinks.lo_ops_out
    op_source = request.op_source
    findings_out = sinks.findings_out
    source_pathologies_out = sinks.source_pathologies_out

    op_views = tuple((op, _kumotaan_target_view(op)) for op in ops)
    vts_section_targets = [
        (
            _norm_num_token(view.target_chapter)
            if view.target_chapter
            else None,
            _norm_num_token(view.target_label),
        )
        for op, view in op_views
        if (
            op.voimaantulo_repeal
            and view.target_unit_kind == "section"
            and view.target_label
            and not view.target_paragraph
            and not view.target_item
            and not view.target_special
        )
    ]
    vts_granular_section_targets = {
        (
            _norm_num_token(view.target_chapter)
            if view.target_chapter
            else None,
            _norm_num_token(view.target_label),
        )
        for op, view in op_views
        if (
            op.voimaantulo_repeal
            and view.target_unit_kind == "section"
            and view.target_label
            and (
                view.target_paragraph
                or view.target_item
                or view.target_special
            )
        )
    }
    vts_container_refs: dict[TargetUnitKind, list[str]] = {"chapter": [], "part": []}
    for op, view in op_views:
        if not op.voimaantulo_repeal or not view.target_label:
            continue
        if view.target_unit_kind in ("chapter", "part"):
            vts_container_refs[view.target_unit_kind].append(_norm_num_token(view.target_label))

    if not johto or "kumotaan" not in johto.lower():
        if not vts_section_targets and not vts_container_refs["chapter"] and not vts_container_refs["part"]:
            return KumotaanRecoveryResult(state=state)

    has_peg_repeals = any(op.op_type == OpType.REPEAL for op in ops)
    has_vts_repeals = bool(vts_section_targets or vts_container_refs["chapter"] or vts_container_refs["part"])
    # lawvm-regex: prefilter cheap presence GATE (does this johto mention kumotaan?); actual targets come from typed _extract_kumotaan_* maps + VTS ops, every injected op witnessed
    if not has_peg_repeals and not has_vts_repeals and not re.search(r"\bkumotaan\b", johto, re.IGNORECASE):
        return KumotaanRecoveryResult(state=state)

    declared_section_owners: Set[CoveredSectionKey] = set()
    covered_containers: Set[CoveredContainerKey] = set()
    for op, view in op_views:
        if op.voimaantulo_repeal:
            continue
        if view.target_unit_kind == "section" and view.target_label:
            if view.target_special in {"otsikko", "otsikko_edella"}:
                continue
            declared_section_owners.add(
                CoveredSectionKey(
                    chapter=(
                        _norm_num_token(view.target_chapter)
                        if view.target_chapter
                        else None
                    ),
                    label=_norm_num_token(view.target_label),
                )
            )
        elif view.target_unit_kind in ("chapter", "part") and view.target_label:
            covered_containers.add(
                CoveredContainerKey(
                    target_unit_kind=view.target_unit_kind,
                    label=_norm_num_token(view.target_label),
                )
            )
    covered_section_paths = _same_amendment_non_repeal_section_paths(
        primary_timeline_ownership=(
            request.primary_timeline_ownership
        ),
    )

    kumotaan_chap_map = _extract_kumotaan_chapter_section_map(johto)
    kumotaan_section_targets: List[tuple[Optional[str], str]] = []
    seen_section_targets: Set[tuple[Optional[str], str]] = set()
    for chapter_label, labels in kumotaan_chap_map.items():
        for label in labels:
            target = (chapter_label, label)
            if label and target not in seen_section_targets:
                kumotaan_section_targets.append(target)
                seen_section_targets.add(target)
    for target in vts_section_targets:
        _chapter, label = target
        if label and target not in seen_section_targets:
            kumotaan_section_targets.append(target)
            seen_section_targets.add(target)
    kumotaan_containers = _extract_kumotaan_container_refs(johto)
    for kind_name, labels in vts_container_refs.items():
        if labels:
            kumotaan_containers.setdefault(kind_name, [])
            for label in labels:
                if label and label not in kumotaan_containers[kind_name]:
                    kumotaan_containers[kind_name].append(label)

    repealed: List[str] = []
    finding_emitter = KumotaanRecoveryFindingEmitter(
        amendment_id=amendment_id,
        findings_out=findings_out,
    )

    for chapter_label, ref in kumotaan_section_targets:
        label = _norm_num_token(ref)
        if not label:
            finding_emitter.append_skip(target_norm=str(ref), reason="kumotaan_empty_section_ref")
            continue
        declared_key = CoveredSectionKey(
            chapter=_norm_num_token(chapter_label) if chapter_label else None,
            label=label,
        )
        if (
            declared_key in vts_granular_section_targets
            and declared_key not in vts_section_targets
        ):
            finding_emitter.append_skip(
                target_norm=label,
                target_chapter=chapter_label,
                reason="kumotaan_granular_vts_repeal",
            )
            continue

        if chapter_label is None:
            candidate_paths = tuple(
                dict.fromkeys(
                    section_paths_for_label(
                        state.provision_index,
                        label,
                    )
                )
            )
            if len(candidate_paths) != 1:
                finding_emitter.append_skip(
                    target_norm=label,
                    reason=(
                        "kumotaan_ambiguous_unscoped_section_target"
                        if candidate_paths
                        else "kumotaan_missing_section_target"
                    ),
                )
                continue
            sec_path = candidate_paths[0]
            exact_live_address = LegalAddress(
                path=tuple(
                    (kind, value)
                    for kind, value in sec_path
                    if value
                )
            )
            if findings_out is not None:
                findings_out.append(
                    Finding(
                        kind=(
                            "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE_STRICT_REJECTED"
                            if request.strict_profile is not None
                            else "APPLY.KUMOTAAN_LIVE_UNIQUE_SCOPE"
                        ),
                        role=(
                            "obligation"
                            if request.strict_profile is not None
                            else "observation"
                        ),
                        stage="replay_apply",
                        source_statute=amendment_id,
                        blocking=request.strict_profile is not None,
                        detail={
                            "rule_id": (
                                "fi.kumotaan.scope."
                                "inferred_from_live_unique"
                            ),
                            "message": (
                                "An unscoped kumotaan selector resolved "
                                "through one live section-label match."
                            ),
                            "scope_confidence": (
                                "inferred_from_live_unique"
                            ),
                            "target_section": label,
                            "candidate_paths": (
                                str(exact_live_address),
                            ),
                        },
                    )
                )
            if request.strict_profile is not None:
                continue
        else:
            sec_path = state.find_section_path(label, chapter_label)
        if sec_path is None:
            finding_emitter.append_skip(
                target_norm=label,
                target_chapter=chapter_label,
                reason="kumotaan_missing_section_target",
            )
            continue
        exact_section_path = _section_root_path(
            tuple((kind, value) for kind, value in sec_path if value)
        )
        if exact_section_path is None:
            finding_emitter.append_skip(
                target_norm=label,
                target_chapter=chapter_label,
                reason="kumotaan_missing_section_target",
            )
            continue
        if (
            declared_key in declared_section_owners
            or CoveredSectionKey(None, label) in declared_section_owners
            or exact_section_path in covered_section_paths
            or _primary_ownership_blocks_section(
                exact_section_path,
                request.primary_timeline_ownership,
            )
        ):
            finding_emitter.append_skip(
                target_norm=label,
                target_chapter=chapter_label,
                reason="kumotaan_section_already_covered",
            )
            continue
        covered_section_paths.add(exact_section_path)

        sec_node = _tops.resolve(state.ir, sec_path)
        assert sec_node is not None, f"resolve failed for {sec_path}"
        base_path = _tops.find(
            ctx.base_ir,
            "section",
            label,
            scope_kind=IRNodeKind.CHAPTER.value if chapter_label else None,
            scope_label=chapter_label,
        )
        base_sec = _tops.resolve(ctx.base_ir, base_path) if base_path is not None else None
        if base_sec is not None:
            issue = None
            if op_source and op_source.enacted:
                try:
                    issue = dt.date.fromisoformat(op_source.enacted)
                except ValueError:
                    if findings_out is not None:
                        findings_out.append(
                            Finding(
                                kind=(
                                    "APPLY.KUMOTAAN_SOURCE_DATE_INVALID"
                                ),
                                role="obligation",
                                stage="replay_apply",
                                source_statute=amendment_id,
                                blocking=True,
                                detail={
                                    "rule_id": (
                                        "fi.kumotaan.source_date."
                                        "invalid_iso"
                                    ),
                                    "message": (
                                        "Uncovered kumotaan recovery "
                                        "withheld a repeal because its "
                                        "enactment date is not ISO-formatted."
                                    ),
                                    "offending_enacted": (
                                        op_source.enacted
                                    ),
                                    "target": str(
                                        LegalAddress(
                                            path=exact_section_path
                                        )
                                    ),
                                },
                            )
                        )
                    continue
            title = op_source.title if op_source else ""
            placeholder = _build_repeal_placeholder_ir(sec_node, label, amendment_id, issue, title)
            state = state.with_ir(
                _tops.replace_at(state.ir, sec_path, placeholder),
                preserve_provision_index=True,
            )
            repealed.append(label)
            op_payload = placeholder
            op_action = StructuralAction.REPLACE
        else:
            state = state.with_ir(_tops.remove_at(state.ir, sec_path))
            repealed.append(f"{label} (drop)")
            op_payload = None
            op_action = StructuralAction.REPEAL

        target_address = LegalAddress(path=exact_section_path)
        op_id = mint_addressed_recovery_op_id(
            scope_id=amendment_id,
            action=op_action,
            target=target_address,
            construction=FI_RECOVERY_UNCOVERED_KUMOTAAN_RULE_ID,
        )
        if lo_ops_out is not None:
            lo_ops_out.append(
                _LegalOperation(
                    op_id=op_id,
                    sequence=0,
                    action=op_action,
                    target=target_address,
                    payload=op_payload,
                    source=op_source,
                    group_id=f"finland-johto:{amendment_id}",
                    witness_rule_id=FI_RECOVERY_UNCOVERED_KUMOTAAN_RULE_ID,
                )
            )
        finding_emitter.append(
            op_id=op_id,
            target_unit_kind="section",
            target_norm=label,
            target_chapter=chapter_label,
        )

    repealed_containers: List[str] = []

    for target_unit_kind, refs in kumotaan_containers.items():
        kind_name = "luku" if target_unit_kind == "chapter" else "osa"
        node_kind = "chapter" if target_unit_kind == "chapter" else "part"
        for ref in refs:
            label = _norm_num_token(ref)
            if not label:
                finding_emitter.append_skip(
                    target_norm=str(ref),
                    reason=f"kumotaan_empty_{target_unit_kind}_ref",
                )
                continue
            candidate_paths = tuple(
                dict.fromkeys(
                    state.provision_index.get(
                        (node_kind, normalized_label_key(label)),
                        (),
                    )
                )
            )
            existing_path = (
                candidate_paths[0]
                if len(candidate_paths) == 1
                else None
            )
            covered_key = CoveredContainerKey(target_unit_kind=target_unit_kind, label=label)
            if covered_key in covered_containers and existing_path is None:
                finding_emitter.append_skip(
                    target_norm=label,
                    reason=(
                        f"kumotaan_ambiguous_{target_unit_kind}_target"
                        if candidate_paths
                        else f"kumotaan_{target_unit_kind}_covered_absent"
                    ),
                )
                continue
            covered_containers.add(covered_key)

            if existing_path is None:
                finding_emitter.append_skip(
                    target_norm=label,
                    reason=(
                        f"kumotaan_ambiguous_{target_unit_kind}_target"
                        if candidate_paths
                        else f"kumotaan_missing_{target_unit_kind}_target"
                    ),
                )
                continue

            tl_path = tuple((k, v) for k, v in existing_path if v)
            shadow = _prior_same_effective_container_replacement(
                lo_ops_out=request.replay_history_ops,
                op_source=op_source,
                amendment_id=amendment_id,
                target_path=tl_path,
            )
            if shadow is not None:
                if source_pathologies_out is not None:
                    source_pathologies_out.append(
                        build_same_effective_container_repeal_shadowed_pathology(
                            source_statute=amendment_id,
                            target_unit_kind=target_unit_kind,
                            target_label=f"{label} {kind_name}",
                            prior_source_statute=shadow.source.statute_id if shadow.source else "",
                            effective=op_source.effective if op_source is not None else "",
                        )
                    )
                continue

            state = state.with_ir(_tops.remove_at(state.ir, existing_path))
            repealed_containers.append(f"{label} {kind_name}")

            target_address = LegalAddress(path=tl_path)
            op_id = mint_addressed_recovery_op_id(
                scope_id=amendment_id,
                action=StructuralAction.REPEAL,
                target=target_address,
                construction=FI_RECOVERY_UNCOVERED_KUMOTAAN_RULE_ID,
            )
            if lo_ops_out is not None:
                lo_ops_out.append(
                    _LegalOperation(
                        op_id=op_id,
                        sequence=0,
                        action=StructuralAction.REPEAL,
                        target=target_address,
                        payload=None,
                        source=op_source,
                        group_id=f"finland-johto:{amendment_id}",
                        witness_rule_id=FI_RECOVERY_UNCOVERED_KUMOTAAN_RULE_ID,
                    )
                )
            finding_emitter.append(
                op_id=op_id,
                target_unit_kind=target_unit_kind,
                target_norm=label,
            )

    if repealed:
        _replay_print(f"  [{amendment_id}] uncovered kumotaan: {repealed}")
    if repealed_containers:
        _replay_print(f"  [{amendment_id}] uncovered kumotaan containers: {repealed_containers}")
    return KumotaanRecoveryResult(state=state)
