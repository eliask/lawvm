"""lawvm uk-effects -- list/search UK effects-feed rows for one statute."""
from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple
from collections.abc import Iterable, Mapping

from lawvm.core.agreement_residual import AgreementResidual, AgreementResidualFamily
from lawvm.core.compile_records import CompileRecord, is_blocking_compile_record
from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.semantic_types import legacy_text_action_value
from lawvm.core.source_witness import (
    source_witness_digest_coverage,
    source_witness_role_key,
)
from lawvm.tools.uk_claim_templates import (
    UK_CLAIM_TEMPLATE_RULE_IDS as _UK_CLAIM_TEMPLATE_RULE_IDS,
    manual_compile_suggested_claim_template as _manual_compile_suggested_claim_template,
)
from lawvm.uk_legislation.compiled_effect_facts import uk_compiled_effect_facts
from lawvm.uk_legislation.phase_discipline import (
    uk_phase_owner_for_diagnostic,
    uk_phase_owner_for_manual_frontier,
)
from lawvm.uk_legislation.source_state import (
    uk_source_parse_observations_from_ir,
    uk_source_xml_parse_rejection,
    uk_source_state_wire_tuple as _source_state,
)
from lawvm.core.quirks_disposition import QuirksDisposition

if TYPE_CHECKING:
    import argparse

_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_DB = _REPO_ROOT / "data" / "uk_legislation.farchive"
_DEFAULT_APPLICABILITY_MODE = "effective_date_plus_feed_applied"
_DEFAULT_AFFECTING_SOURCE_CACHE_LIMIT = 8
UK_CLAIM_TEMPLATE_RULE_IDS = _UK_CLAIM_TEMPLATE_RULE_IDS


class _BoundedCacheLookup(NamedTuple):
    hit: bool
    value: Any


def _bounded_cache_lookup(cache: dict[Any, Any], key: Any) -> _BoundedCacheLookup:
    """Return cached value and refresh insertion order for cheap LRU eviction."""
    if key not in cache:
        return _BoundedCacheLookup(hit=False, value=None)
    value = cache.pop(key)
    cache[key] = value
    return _BoundedCacheLookup(hit=True, value=value)


def _bounded_cache_store(
    cache: dict[Any, Any],
    key: Any,
    value: Any,
    *,
    limit: int,
) -> None:
    if limit <= 0:
        return
    if key in cache:
        cache.pop(key)
    while len(cache) >= limit:
        cache.pop(next(iter(cache)))
    cache[key] = value


def _trim_cache(cache: dict[Any, Any], *, limit: int) -> None:
    if limit <= 0:
        cache.clear()
        return
    while len(cache) > limit:
        cache.pop(next(iter(cache)))


def _clear_context_resolver_lookup_caches(context: "_EffectSummaryContext") -> None:
    """Discard per-row oracle lookup caches during fast diagnostic scans."""
    resolver: Any = context.resolver
    if resolver is None:
        return
    resolver._eid_search_cache.clear()
    resolver._target_lookup_cache.clear()
    resolver._recursive_match_cache.clear()


@dataclass
class _EffectSummaryContext:
    statute_id: str
    enacted_ir: Any
    oracle_ir: Any
    base_eids: set[str]
    oracle_eids: set[str]
    base_text_map: dict[str, str]
    oracle_eid_map: dict[str, str]
    oracle_text_map: dict[str, str]
    resolver: object | None
    affecting_xml_cache: dict[str, bytes | None]
    archive_path: str = ""
    enacted_url: str = ""
    oracle_url: str = ""
    enacted_missing: bool = False
    oracle_missing: bool = False
    enacted_source_status: str = "absent"
    oracle_source_status: str = "absent"
    enacted_source_size: int = 0
    oracle_source_size: int = 0
    enacted_source_sha256: str = ""
    oracle_source_sha256: str = ""
    enacted_source_parse_failed: bool = False
    oracle_source_parse_failed: bool = False
    source_parse_observations: tuple[dict[str, Any], ...] = ()
    affecting_source_context_cache: dict[
        tuple[str, str],
        tuple[Any, BaseException | None],
    ] = field(default_factory=dict)
    affecting_enacted_context_cache: dict[str, Any] = field(default_factory=dict)
    affecting_source_cache_limit: int = _DEFAULT_AFFECTING_SOURCE_CACHE_LIMIT


@dataclass
class _EffectSummary:
    source_pathology: str
    compare_shape: str
    n_ops: int
    candidate: bool
    resolver_eids: tuple[str, ...]
    lowering_rejections: tuple[dict[str, Any], ...]
    source_acquisition_rejections: tuple[dict[str, Any], ...] = ()
    effect_id: str = ""
    effect_type: str = ""
    affected_provisions: str = ""
    affecting_act_id: str = ""
    affecting_provisions: str = ""
    effective_date: str = ""
    source_extracted: bool = False
    source_extracted_tag: str = ""
    source_extracted_text_preview: str = ""
    source_context: Mapping[str, Any] = field(default_factory=dict)
    affecting_source_status: str = "absent"
    affecting_source_size: int = 0
    affecting_source_sha256: str = ""
    replay_applicable: bool = False
    structural_for_replay: bool = False
    applicability_mode: str = _DEFAULT_APPLICABILITY_MODE
    manual_compile_status: str = ""
    manual_compile_rule_id: str = ""
    manual_compile_reason: str = ""
    manual_compile_owner_phase: str = ""
    manual_compile_lowering_rule_ids: tuple[str, ...] = ()
    manual_compile_blocking_lowering_rule_ids: tuple[str, ...] = ()
    text_patch_evidence: tuple[dict[str, Any], ...] = ()
    op_actions: tuple[str, ...] = ()
    base_target_hits: tuple[bool, ...] = ()
    oracle_target_hits: tuple[bool, ...] = ()
    base_descendant_hits: tuple[bool, ...] = ()
    oracle_descendant_hits: tuple[bool, ...] = ()


@dataclass(frozen=True)
class _EffectFilters:
    affected_contains: str = ""
    affecting_contains: str = ""
    effect_type_contains: str = ""
    source_pathology: str = ""
    lowering_rule: str = ""
    lowering_reason_code: str = ""
    blocking_only: bool = False
    source_acquisition_rule: str = ""
    manual_compile_status: str = ""
    manual_compile_rule: str = ""
    claim_template_status: str = ""
    applied_only: bool = False
    structural_only: bool = False
    candidate_only: bool = False
    non_candidate_only: bool = False
    limit: int | None = None
    fast_limit: bool = False
    applicability_mode: str = _DEFAULT_APPLICABILITY_MODE


@dataclass(frozen=True)
class _EffectReportRow:
    effect: Any
    summary: _EffectSummary


def build_uk_effect_summary_context(
    statute_id: str,
    *,
    archive,
) -> _EffectSummaryContext:
    from lawvm.uk_legislation.uk_amendment_replay import UKReplayExecutor
    from lawvm.uk_legislation.uk_grafter import (
        extract_eid_map_bytes,
        parse_uk_statute_ir_bytes,
    )
    from lawvm.tools.uk_effect import _collect_statute_eids
    from lawvm.tools.uk_replay import _archive_url_for_statute

    enacted_ir = None
    oracle_ir = None
    base_eids: set[str] = set()
    oracle_eids: set[str] = set()
    base_text_map: dict[str, str] = {}
    oracle_eid_map: dict[str, str] = {}
    oracle_text_map: dict[str, str] = {}
    resolver = None
    source_parse_observations: list[dict[str, Any]] = []
    enacted_source_parse_failed = False
    oracle_source_parse_failed = False

    enacted_url = _archive_url_for_statute(statute_id, pit_date=None, enacted=True)
    oracle_url = _archive_url_for_statute(statute_id, pit_date=None, enacted=False)
    enacted_bytes = archive.get(enacted_url)
    enacted_source_status, enacted_source_size = _source_state(enacted_bytes)
    enacted_source_sha256 = (
        hashlib.sha256(enacted_bytes).hexdigest() if enacted_bytes is not None else ""
    )
    if enacted_source_status == "available":
        assert enacted_bytes is not None
        try:
            enacted_maps = extract_eid_map_bytes(enacted_bytes)
            enacted_ir = parse_uk_statute_ir_bytes(
                enacted_bytes,
                statute_id=statute_id,
                version_label="enacted",
                pit_date=None,
                source_path=enacted_url,
            )
            source_parse_observations.extend(uk_source_parse_observations_from_ir(enacted_ir))
        except Exception as exc:  # lawvm-failloud: emits typed source parse rejection
            enacted_source_parse_failed = True
            source_parse_observations.append(
                uk_source_xml_parse_rejection(
                    statute_id=statute_id,
                    side="enacted",
                    source_url=enacted_url,
                    exc=exc,
                )
            )
        else:
            base_eids = _collect_statute_eids(enacted_ir)
            base_text_map = enacted_maps.get("text_map", {})

    oracle_bytes = archive.get(oracle_url)
    oracle_source_status, oracle_source_size = _source_state(oracle_bytes)
    oracle_source_sha256 = (
        hashlib.sha256(oracle_bytes).hexdigest() if oracle_bytes is not None else ""
    )
    if oracle_source_status == "available":
        assert oracle_bytes is not None
        try:
            oracle_ir = parse_uk_statute_ir_bytes(
                oracle_bytes,
                statute_id=statute_id,
                version_label="oracle",
                pit_date=None,
                source_path=oracle_url,
            )
            source_parse_observations.extend(uk_source_parse_observations_from_ir(oracle_ir))
            oracle_maps = extract_eid_map_bytes(oracle_bytes)
        except Exception as exc:  # lawvm-failloud: emits typed source parse rejection
            oracle_source_parse_failed = True
            source_parse_observations.append(
                uk_source_xml_parse_rejection(
                    statute_id=statute_id,
                    side="oracle",
                    source_url=oracle_url,
                    exc=exc,
                )
            )
        else:
            oracle_eids = _collect_statute_eids(oracle_ir)
            oracle_eid_map = oracle_maps.get("eid_map", {})
            oracle_text_map = oracle_maps.get("text_map", {})
            resolver = UKReplayExecutor(
                oracle_ir,
                eid_map=oracle_eid_map,
                text_map=oracle_text_map,
            )

    return _EffectSummaryContext(
        statute_id=statute_id,
        enacted_ir=enacted_ir,
        oracle_ir=oracle_ir,
        base_eids=base_eids,
        oracle_eids=oracle_eids,
        base_text_map=base_text_map,
        oracle_eid_map=oracle_eid_map,
        oracle_text_map=oracle_text_map,
        resolver=resolver,
        affecting_xml_cache={},
        archive_path=str(getattr(archive, "_db_path", "")),
        enacted_url=enacted_url,
        oracle_url=oracle_url,
        enacted_missing=enacted_source_status != "available" or enacted_source_parse_failed,
        oracle_missing=oracle_source_status != "available" or oracle_source_parse_failed,
        enacted_source_status=enacted_source_status,
        oracle_source_status=oracle_source_status,
        enacted_source_size=enacted_source_size,
        oracle_source_size=oracle_source_size,
        enacted_source_sha256=enacted_source_sha256,
        oracle_source_sha256=oracle_source_sha256,
        enacted_source_parse_failed=enacted_source_parse_failed,
        oracle_source_parse_failed=oracle_source_parse_failed,
        source_parse_observations=tuple(source_parse_observations),
    )


def summarize_uk_effect(
    effect,
    *,
    archive,
    context: _EffectSummaryContext,
    applicability_mode: str = _DEFAULT_APPLICABILITY_MODE,
) -> _EffectSummary:
    from lawvm.uk_legislation.source_adjudication import (
        classify_uk_effect_compare_shape,
        classify_uk_effect_source_pathology,
        classify_uk_manual_compile_frontier,
        is_core_uk_effect_compare_candidate,
        is_core_uk_effect_source_candidate,
    )
    from lawvm.uk_legislation.effects import (
        get_affecting_act_xml_from_archive,
        uk_effect_requires_affecting_source_for_replay,
    )
    from lawvm.uk_legislation.lowering_records import (
        mark_manual_frontier_nonreplay_lowering_rejections_nonblocking,
    )
    from lawvm.uk_legislation.uk_amendment_replay import (
        _build_affecting_source_context,
        _extract_from_affecting_source_context_with_observations,
        _select_enacted_source_for_current_shell,
        append_source_pathology_filter_lowering_rejections,
        append_no_ops_lowering_rejections,
        compile_effect_to_ir_ops,
        mark_nonreplay_lowering_rejections_nonblocking,
        mark_source_pathology_nonreplay_lowering_rejections_nonblocking,
    )
    from lawvm.tools.uk_effect import (
        _collect_target_shape,
        _resolve_descendant_presence,
        _resolve_parent_presence,
        _resolve_target_presence,
        _source_context_jsonable,
        affecting_act_xml_missing_rejection,
        affecting_act_xml_parse_rejection,
        affecting_act_xml_too_small_rejection,
        has_blocking_lowering_rejection,
    )

    source_required_for_replay = uk_effect_requires_affecting_source_for_replay(
        effect,
        applicability_mode=applicability_mode,
    )
    affecting_xml = None
    affecting_act_id = str(effect.affecting_act_id or "")
    if source_required_for_replay:
        xml_cache_lookup = _bounded_cache_lookup(
            context.affecting_xml_cache,
            affecting_act_id,
        )
        affecting_xml = xml_cache_lookup.value
        if not xml_cache_lookup.hit:
            affecting_xml = get_affecting_act_xml_from_archive(affecting_act_id, archive)
            _bounded_cache_store(
                context.affecting_xml_cache,
                affecting_act_id,
                affecting_xml,
                limit=context.affecting_source_cache_limit,
            )
    current_locator = (
        f"https://www.legislation.gov.uk/{affecting_act_id}/data.xml"
        if affecting_act_id
        else ""
    )
    authority_layer = "AFFECTING_ACT_TEXT" if source_required_for_replay else "EFFECT_FEED_INDEX"
    source_context_cache_key = (affecting_act_id, authority_layer)
    source_cache_lookup = _bounded_cache_lookup(
        context.affecting_source_context_cache,
        source_context_cache_key,
    )
    if not source_cache_lookup.hit:
        source_context, parse_error = _build_affecting_source_context(
            xml_bytes=affecting_xml,
            locator=current_locator,
            authority_layer=authority_layer,
        )
        _bounded_cache_store(
            context.affecting_source_context_cache,
            source_context_cache_key,
            (source_context, parse_error),
            limit=context.affecting_source_cache_limit,
        )
    else:
        source_context, parse_error = source_cache_lookup.value
    affecting_source_status = source_context.source_status
    affecting_source_size = source_context.source_size
    affecting_source_sha256 = (
        hashlib.sha256(affecting_xml).hexdigest() if affecting_xml else ""
    )
    source_acquisition_rejections: tuple[dict[str, Any], ...] = ()
    if source_required_for_replay and effect.affecting_act_id:
        if source_context.source_status == "absent":
            source_acquisition_rejections = (affecting_act_xml_missing_rejection(effect),)
        elif source_context.source_status == "too_small":
            source_acquisition_rejections = (
                affecting_act_xml_too_small_rejection(
                    effect,
                    source_size=source_context.source_size,
                ),
            )
        elif parse_error is not None:
            source_acquisition_rejections = (affecting_act_xml_parse_rejection(effect, parse_error),)

    extracted = None
    source_extraction_observations: tuple[dict[str, Any], ...] = ()
    if source_context.xml_bytes and source_context.root is not None:
        extracted, source_extraction_observations = _extract_from_affecting_source_context_with_observations(
            source_context,
            effect,
        )
    source_context, extracted, source_lane_observations = _select_enacted_source_for_current_shell(
        effect=effect,
        archive=archive,
        current_context=source_context,
        current_el=extracted,
        enacted_context_cache=context.affecting_enacted_context_cache,
    )
    _trim_cache(
        context.affecting_enacted_context_cache,
        limit=context.affecting_source_cache_limit,
    )
    source_acquisition_rejections = (
        *source_acquisition_rejections,
        *source_extraction_observations,
        *source_lane_observations,
    )
    affecting_source_status = source_context.source_status
    affecting_source_size = source_context.source_size
    affecting_source_sha256 = (
        hashlib.sha256(source_context.xml_bytes).hexdigest()
        if source_context.xml_bytes
        else ""
    )
    affecting_root = source_context.root
    lowering_rejections: list[dict[str, Any]] = []
    lowering_rejection_count_before = len(lowering_rejections)
    ops = compile_effect_to_ir_ops(
        effect,
        extracted,
        lowering_rejections_out=lowering_rejections,
        source_root=affecting_root,
        source_authority_layer=source_context.authority_layer,
    )
    structural_for_replay = effect.is_structural_for_replay(
        applicability_mode=applicability_mode
    )
    if not ops:
        append_no_ops_lowering_rejections(
            effect,
            structural_for_replay=structural_for_replay,
            lowering_rejections_out=lowering_rejections,
            compile_recorded_lowering_rejection=(
                len(lowering_rejections) > lowering_rejection_count_before
            ),
            applicability_mode=applicability_mode,
        )
    text_patch_evidence = _compiled_text_patch_evidence(ops)
    mark_nonreplay_lowering_rejections_nonblocking(
        effect,
        structural_for_replay=structural_for_replay,
        applicability_mode=applicability_mode,
        lowering_rejections=lowering_rejections,
        start_index=lowering_rejection_count_before,
    )
    extracted_tag = extracted.tag.rsplit("}", 1)[-1] if extracted is not None else None
    extracted_text = (
        " ".join(
            text.strip()
            for text in (str(part) for part in extracted.itertext())
            if text and text.strip()
        )
        if extracted is not None
        else ""
    )
    extracted_text_preview = (
        extracted_text if len(extracted_text) <= 500 else extracted_text[:497] + "..."
    )

    compiled_facts = uk_compiled_effect_facts(
        ops=ops,
        lowering_rejections=lowering_rejections,
        lowering_rejection_start_index=lowering_rejection_count_before,
    )
    source_pathology = classify_uk_effect_source_pathology(
        extracted_tag=extracted_tag,
        extracted_text=extracted_text,
        op_actions=compiled_facts.op_actions,
        payload_kinds=compiled_facts.payload_kinds,
        payload_texts=compiled_facts.payload_texts,
        target_paths=compiled_facts.target_paths,
        lowering_rule_ids=compiled_facts.lowering_rule_ids,
        effect_type=effect.effect_type,
        is_structural=structural_for_replay,
    )
    mark_source_pathology_nonreplay_lowering_rejections_nonblocking(
        source_pathology=source_pathology,
        lowering_rejections=lowering_rejections,
        start_index=lowering_rejection_count_before,
    )
    append_source_pathology_filter_lowering_rejections(
        effect,
        source_pathology=source_pathology,
        structural_for_replay=structural_for_replay,
        compiled_ops=ops,
        lowering_rejections_out=lowering_rejections,
    )

    op_actions: list[str] = []
    payload_texts: list[str] = []
    resolver_eids: list[str] = []
    base_target_hits: list[bool] = []
    oracle_target_hits: list[bool] = []
    base_descendant_hits: list[bool] = []
    oracle_descendant_hits: list[bool] = []
    base_parent_hits: list[bool] = []
    oracle_parent_hits: list[bool] = []
    base_target_texts: list[str] = []
    oracle_target_texts: list[str] = []
    base_parent_texts: list[str] = []
    oracle_parent_texts: list[str] = []
    text_patch_matches: list[str] = []
    text_patch_replacements: list[str] = []
    base_has_text = False
    base_has_children = False
    oracle_has_text = False
    oracle_has_children = False
    for op in ops:
        op_actions.append(legacy_text_action_value(op))
        if op.payload is not None and op.payload.text:
            payload_texts.append(op.payload.text)
        if op.text_patch is not None:
            text_patch_matches.append(op.text_patch.selector.match_text)
            text_patch_replacements.append(op.text_patch.replacement or "")
        target_presence = _resolve_target_presence(
            op.target,
            resolver=context.resolver,
            base_eids=context.base_eids,
            oracle_eids=context.oracle_eids,
        )
        if not target_presence.eid:
            continue
        resolver_eids.append(target_presence.eid)
        base_target_hits.append(target_presence.base_present)
        oracle_target_hits.append(target_presence.oracle_present)
        descendant_presence = _resolve_descendant_presence(
            target_presence.eid,
            base_eids=context.base_eids,
            oracle_eids=context.oracle_eids,
        )
        base_descendant_hit = descendant_presence.base_present
        oracle_descendant_hit = descendant_presence.oracle_present
        base_descendant_hits.append(base_descendant_hit)
        oracle_descendant_hits.append(oracle_descendant_hit)
        parent_presence = _resolve_parent_presence(
            target_presence.eid,
            base_eids=context.base_eids,
            oracle_eids=context.oracle_eids,
        )
        parent_eid = parent_presence.eid
        base_parent_hit = parent_presence.base_present
        oracle_parent_hit = parent_presence.oracle_present
        base_parent_hits.append(base_parent_hit)
        oracle_parent_hits.append(oracle_parent_hit)
        if target_presence.base_present:
            target_shape = _collect_target_shape(
                context.enacted_ir,
                eid=target_presence.eid,
                text_map=context.base_text_map,
                descendant_hit=base_descendant_hit,
                target=op.target,
            )
            base_has_text = base_has_text or target_shape.has_text
            base_has_children = base_has_children or target_shape.has_children
            base_target_texts.extend(target_shape.texts)
        if target_presence.oracle_present:
            target_shape = _collect_target_shape(
                context.oracle_ir,
                eid=target_presence.eid,
                text_map=context.oracle_text_map,
                descendant_hit=oracle_descendant_hit,
                target=op.target,
            )
            oracle_has_text = oracle_has_text or target_shape.has_text
            oracle_has_children = oracle_has_children or target_shape.has_children
            oracle_target_texts.extend(target_shape.texts)
        if base_parent_hit and context.base_text_map.get(parent_eid):
            base_parent_texts.append(context.base_text_map[parent_eid])
        if oracle_parent_hit and context.oracle_text_map.get(parent_eid):
            oracle_parent_texts.append(context.oracle_text_map[parent_eid])

    compare_shape = classify_uk_effect_compare_shape(
        affecting_title=effect.affecting_title,
        effect_type=effect.effect_type,
        op_actions=op_actions,
        payload_texts=payload_texts,
        resolver_eids=resolver_eids,
        base_target_hits=base_target_hits,
        oracle_target_hits=oracle_target_hits,
        base_descendant_hits=base_descendant_hits,
        oracle_descendant_hits=oracle_descendant_hits,
        base_parent_hits=base_parent_hits,
        oracle_parent_hits=oracle_parent_hits,
        base_target_texts=base_target_texts,
        oracle_target_texts=oracle_target_texts,
        base_parent_texts=base_parent_texts,
        oracle_parent_texts=oracle_parent_texts,
        text_patch_matches=text_patch_matches,
        text_patch_replacements=text_patch_replacements,
        lowering_rule_ids=[
            str(row.get("rule_id") or "")
            for row in lowering_rejections[lowering_rejection_count_before:]
        ],
        base_has_text=base_has_text,
        base_has_children=base_has_children,
        oracle_has_text=oracle_has_text,
        oracle_has_children=oracle_has_children,
    )
    manual_frontier = classify_uk_manual_compile_frontier(
        effect_type=effect.effect_type or "",
        affecting_provisions=effect.affecting_provisions or "",
        source_pathology=source_pathology,
        extracted_tag=extracted_tag or "",
        extracted_text=extracted_text,
        lowering_rejections=lowering_rejections,
        compiled_op_count=len(ops),
        replay_applicable=effect.is_applicable_for_replay(applicability_mode=applicability_mode),
        structural_for_replay=structural_for_replay,
        compare_shape=compare_shape,
    )
    mark_manual_frontier_nonreplay_lowering_rejections_nonblocking(
        manual_frontier=manual_frontier,
        lowering_rejections=lowering_rejections,
        start_index=lowering_rejection_count_before,
    )
    candidate = (
        manual_frontier["manual_frontier_status"] != "non_textual_or_out_of_scope"
        and is_core_uk_effect_source_candidate(source_pathology)
        and is_core_uk_effect_compare_candidate(compare_shape)
        and not has_blocking_lowering_rejection(lowering_rejections)
    )
    return _EffectSummary(
        source_pathology=source_pathology,
        compare_shape=compare_shape,
        n_ops=len(ops),
        candidate=candidate,
        resolver_eids=tuple(resolver_eids),
        lowering_rejections=tuple(dict(item) for item in lowering_rejections),
        source_acquisition_rejections=source_acquisition_rejections,
        effect_id=str(effect.effect_id or ""),
        effect_type=str(effect.effect_type or ""),
        affected_provisions=str(effect.affected_provisions or ""),
        affecting_act_id=str(effect.affecting_act_id or ""),
        affecting_provisions=str(effect.affecting_provisions or ""),
        effective_date=str(effect.effective_date or ""),
        source_extracted=extracted is not None,
        source_extracted_tag=extracted_tag or "",
        source_extracted_text_preview=extracted_text_preview,
        source_context=_source_context_jsonable(extracted),
        affecting_source_status=affecting_source_status,
        affecting_source_size=affecting_source_size,
        affecting_source_sha256=affecting_source_sha256,
        replay_applicable=effect.is_applicable_for_replay(applicability_mode=applicability_mode),
        structural_for_replay=structural_for_replay,
        applicability_mode=applicability_mode,
        manual_compile_status=manual_frontier["manual_frontier_status"],
        manual_compile_rule_id=manual_frontier["rule_id"],
        manual_compile_reason=manual_frontier["reason"],
        manual_compile_owner_phase=uk_phase_owner_for_manual_frontier(
            manual_compile_status=manual_frontier["manual_frontier_status"],
            manual_compile_rule_id=manual_frontier["rule_id"],
            source_pathology=source_pathology,
        ),
        manual_compile_lowering_rule_ids=tuple(
            sorted(
                {
                    str(row.get("rule_id") or "unknown")
                    for row in lowering_rejections
                }
            )
        ),
        manual_compile_blocking_lowering_rule_ids=tuple(
            sorted(
                {
                    str(row.get("rule_id") or "unknown")
                    for row in lowering_rejections
                    if is_blocking_compile_record(CompileRecord.from_mapping(row))
                }
            )
        ),
        text_patch_evidence=text_patch_evidence,
        op_actions=tuple(op_actions),
        base_target_hits=tuple(base_target_hits),
        oracle_target_hits=tuple(oracle_target_hits),
        base_descendant_hits=tuple(base_descendant_hits),
        oracle_descendant_hits=tuple(oracle_descendant_hits),
    )


def uk_effects_summary_counts(
    rows: tuple[_EffectReportRow, ...],
    *,
    statute_id: str = "",
    matched_effect_count_before_limit: int | None = None,
) -> dict[str, Any]:
    """Aggregate UK effect classifications without changing row semantics."""
    from lawvm.uk_legislation.execution_authorization import (
        uk_execution_authorization_from_manual_frontier,
    )

    emitted_effect_count = len(rows)
    matched_effect_count = (
        emitted_effect_count
        if matched_effect_count_before_limit is None
        else matched_effect_count_before_limit
    )
    source_pathology_counts: dict[str, int] = {}
    compare_shape_counts: dict[str, int] = {}
    candidate_counts = {"candidate": 0, "not_candidate": 0}
    replay_applicability_counts = {"replay_applicable": 0, "not_replay_applicable": 0}
    structural_for_replay_counts = {"structural_for_replay": 0, "not_structural_for_replay": 0}
    lowering_rejection_rule_counts: dict[str, int] = {}
    lowering_observation_rule_counts: dict[str, int] = {}
    blocking_lowering_rejection_rule_counts: dict[str, int] = {}
    lowering_observation_reason_code_counts: dict[str, int] = {}
    lowering_rejection_reason_code_counts: dict[str, int] = {}
    blocking_lowering_rejection_reason_code_counts: dict[str, int] = {}
    metadata_only_count = 0
    applied_count = 0
    requires_applied_count = 0
    total_ops = 0
    rows_with_lowering_observations = 0
    rows_with_lowering_rejections = 0
    rows_with_blocking_lowering_rejections = 0
    rows_with_source_acquisition_observations = 0
    rows_with_source_acquisition_rejections = 0
    source_acquisition_observation_rule_counts: dict[str, int] = {}
    source_acquisition_rejection_rule_counts: dict[str, int] = {}
    manual_compile_status_counts: dict[str, int] = {}
    manual_compile_rule_counts: dict[str, int] = {}
    manual_compile_candidate_rule_counts: dict[str, int] = {}
    manual_compile_owner_phase_counts: dict[str, int] = {}
    manual_frontier_work_item_family_counts: dict[str, int] = {}
    manual_frontier_work_item_authorization_status_counts: dict[str, int] = {}
    manual_frontier_work_item_candidate_operation_family_counts: dict[str, int] = {}
    manual_frontier_work_item_required_validator_check_counts: dict[str, int] = {}
    manual_frontier_work_item_packet_ready_counts: dict[str, int] = {}
    manual_frontier_work_item_packet_missing_field_counts: dict[str, int] = {}
    manual_frontier_work_item_candidate_set_status_counts: dict[str, int] = {}
    manual_frontier_work_item_source_witness_role_counts: dict[str, int] = {}
    manual_frontier_work_item_source_witness_digest_coverage_counts: dict[str, int] = {}
    manual_frontier_work_item_missing_candidate_operation_family_count = 0
    manual_frontier_work_item_missing_required_validator_checks_count = 0
    manual_frontier_agreement_residual_family_counts: dict[str, int] = {}
    manual_frontier_agreement_residual_status_counts: dict[str, int] = {}
    manual_frontier_agreement_residual_owner_phase_counts: dict[str, int] = {}
    manual_frontier_agreement_residual_rule_counts: dict[str, int] = {}
    manual_frontier_agreement_residual_missing_proof_counts: dict[str, int] = {}
    suggested_claim_template_status_counts: dict[str, int] = {}
    lowering_observation_owner_phase_counts: dict[str, int] = {}
    lowering_rejection_owner_phase_counts: dict[str, int] = {}
    blocking_lowering_rejection_owner_phase_counts: dict[str, int] = {}
    source_acquisition_observation_owner_phase_counts: dict[str, int] = {}
    source_acquisition_rejection_owner_phase_counts: dict[str, int] = {}
    rows_with_resolver_eids = 0
    for row in rows:
        effect = row.effect
        summary = row.summary
        source_key = summary.source_pathology or "__none__"
        compare_key = summary.compare_shape or "__none__"
        manual_status_key = summary.manual_compile_status or "__none__"
        manual_rule_key = summary.manual_compile_rule_id or "__none__"
        source_pathology_counts[source_key] = source_pathology_counts.get(source_key, 0) + 1
        compare_shape_counts[compare_key] = compare_shape_counts.get(compare_key, 0) + 1
        manual_compile_status_counts[manual_status_key] = (
            manual_compile_status_counts.get(manual_status_key, 0) + 1
        )
        manual_compile_rule_counts[manual_rule_key] = (
            manual_compile_rule_counts.get(manual_rule_key, 0) + 1
        )
        owner_phase_key = (
            summary.manual_compile_owner_phase
            or uk_phase_owner_for_manual_frontier(
                manual_compile_status=summary.manual_compile_status or "",
                manual_compile_rule_id=summary.manual_compile_rule_id or "",
                source_pathology=summary.source_pathology or "",
            )
        )
        manual_compile_owner_phase_counts[owner_phase_key] = (
            manual_compile_owner_phase_counts.get(owner_phase_key, 0) + 1
        )
        if manual_status_key == "manual_compile_candidate":
            manual_compile_candidate_rule_counts[manual_rule_key] = (
                manual_compile_candidate_rule_counts.get(manual_rule_key, 0) + 1
            )
        if summary.manual_compile_status and owner_phase_key:
            authorization = uk_execution_authorization_from_manual_frontier(
                manual_compile_status=summary.manual_compile_status,
                manual_compile_rule_id=summary.manual_compile_rule_id,
                owner_phase=owner_phase_key,
            )
            if authorization.effect_execution_authorization is False:
                manual_frontier_work_item_family_counts[manual_rule_key] = (
                    manual_frontier_work_item_family_counts.get(manual_rule_key, 0) + 1
                )
                authorization_key = authorization.authorization_status or "unknown"
                manual_frontier_work_item_authorization_status_counts[
                    authorization_key
                ] = (
                    manual_frontier_work_item_authorization_status_counts.get(
                        authorization_key,
                        0,
                    )
                    + 1
                )
                work_item = _summary_frontier_work_item(row, statute_id=statute_id)
                source_witness = work_item.get("source_witness")
                if not isinstance(source_witness, Mapping):
                    source_witness = {}
                witness_role = source_witness_role_key(source_witness)
                manual_frontier_work_item_source_witness_role_counts[witness_role] = (
                    manual_frontier_work_item_source_witness_role_counts.get(
                        witness_role,
                        0,
                    )
                    + 1
                )
                digest_coverage = source_witness_digest_coverage(source_witness)
                manual_frontier_work_item_source_witness_digest_coverage_counts[
                    digest_coverage
                ] = (
                    manual_frontier_work_item_source_witness_digest_coverage_counts.get(
                        digest_coverage,
                        0,
                    )
                    + 1
                )
                operation_family = str(
                    work_item.get("candidate_operation_family") or ""
                )
                if operation_family:
                    manual_frontier_work_item_candidate_operation_family_counts[
                        operation_family
                    ] = (
                        manual_frontier_work_item_candidate_operation_family_counts.get(
                            operation_family,
                            0,
                        )
                        + 1
                    )
                else:
                    manual_frontier_work_item_missing_candidate_operation_family_count += 1
                validator_checks = tuple(
                    str(check)
                    for check in work_item.get("required_validator_checks") or ()
                    if str(check)
                )
                if validator_checks:
                    for check in validator_checks:
                        manual_frontier_work_item_required_validator_check_counts[
                            check
                        ] = (
                            manual_frontier_work_item_required_validator_check_counts.get(
                                check,
                                0,
                            )
                            + 1
                        )
                else:
                    manual_frontier_work_item_missing_required_validator_checks_count += 1
                packet_completeness = _work_item_packet_completeness(work_item)
                if packet_completeness:
                    ready_key = (
                        "ready"
                        if packet_completeness.get(
                            "ready_for_manual_claim_validation"
                        )
                        is True
                        else "not_ready"
                    )
                    manual_frontier_work_item_packet_ready_counts[ready_key] = (
                        manual_frontier_work_item_packet_ready_counts.get(
                            ready_key,
                            0,
                        )
                        + 1
                    )
                    missing_fields = tuple(
                        str(field)
                        for field in packet_completeness.get("missing_fields") or ()
                        if str(field)
                    )
                    for field in missing_fields:
                        manual_frontier_work_item_packet_missing_field_counts[field] = (
                            manual_frontier_work_item_packet_missing_field_counts.get(
                                field,
                                0,
                            )
                            + 1
                        )
                candidate_set_status = _work_item_candidate_set_status(work_item)
                if candidate_set_status:
                    manual_frontier_work_item_candidate_set_status_counts[
                        candidate_set_status
                    ] = (
                        manual_frontier_work_item_candidate_set_status_counts.get(
                            candidate_set_status,
                            0,
                        )
                        + 1
                    )
                agreement_residual = _manual_compile_agreement_residual(
                    {
                        "statute_id": statute_id,
                        "effect_id": effect.effect_id,
                        "manual_compile_status": summary.manual_compile_status,
                        "manual_compile_rule_id": summary.manual_compile_rule_id,
                        "source_pathology": summary.source_pathology or "",
                        "compare_shape": summary.compare_shape or "",
                        "compiled_op_count": summary.n_ops,
                        "execution_authorization": authorization.to_dict(),
                        "required_proofs": authorization.required_proofs,
                        "owner_phase": owner_phase_key,
                        "frontier_work_item": work_item,
                        "candidate_set_coverage": (
                            _candidate_set_coverage_from_frontier_work_item(
                                work_item
                            )
                        ),
                    }
                )
                _count_agreement_residual(
                    agreement_residual,
                    family_counts=manual_frontier_agreement_residual_family_counts,
                    status_counts=manual_frontier_agreement_residual_status_counts,
                    owner_phase_counts=(
                        manual_frontier_agreement_residual_owner_phase_counts
                    ),
                    rule_counts=manual_frontier_agreement_residual_rule_counts,
                    missing_proof_counts=(
                        manual_frontier_agreement_residual_missing_proof_counts
                    ),
                )
        template_status = _actionable_claim_template_status(
            statute_id=statute_id,
            row=row,
        )
        if template_status != "__not_actionable__":
            suggested_claim_template_status_counts[template_status] = (
                suggested_claim_template_status_counts.get(template_status, 0) + 1
            )
        if summary.candidate:
            candidate_counts["candidate"] += 1
        else:
            candidate_counts["not_candidate"] += 1
        if effect.metadata_only:
            metadata_only_count += 1
        if effect.applied:
            applied_count += 1
        if effect.requires_applied:
            requires_applied_count += 1
        if summary.replay_applicable:
            replay_applicability_counts["replay_applicable"] += 1
        else:
            replay_applicability_counts["not_replay_applicable"] += 1
        if summary.structural_for_replay:
            structural_for_replay_counts["structural_for_replay"] += 1
        else:
            structural_for_replay_counts["not_structural_for_replay"] += 1
        total_ops += summary.n_ops
        if summary.resolver_eids:
            rows_with_resolver_eids += 1
        if summary.lowering_rejections:
            rows_with_lowering_observations += 1
        lowering_rejections = _blocking_rows(tuple(summary.lowering_rejections))
        if lowering_rejections:
            rows_with_lowering_rejections += 1
        if lowering_rejections:
            rows_with_blocking_lowering_rejections += 1
        source_acquisition_observations = tuple(summary.source_acquisition_rejections)
        source_acquisition_rejections = _blocking_rows(source_acquisition_observations)
        if source_acquisition_observations:
            rows_with_source_acquisition_observations += 1
        for observation in source_acquisition_observations:
            rule_id = str(observation.get("rule_id") or "unknown")
            source_acquisition_observation_rule_counts[rule_id] = (
                source_acquisition_observation_rule_counts.get(rule_id, 0) + 1
            )
            owner_phase = uk_phase_owner_for_diagnostic(observation)
            source_acquisition_observation_owner_phase_counts[owner_phase] = (
                source_acquisition_observation_owner_phase_counts.get(owner_phase, 0) + 1
            )
        if source_acquisition_rejections:
            rows_with_source_acquisition_rejections += 1
        for rejection in source_acquisition_rejections:
            rule_id = str(rejection.get("rule_id") or "unknown")
            source_acquisition_rejection_rule_counts[rule_id] = (
                source_acquisition_rejection_rule_counts.get(rule_id, 0) + 1
            )
            owner_phase = uk_phase_owner_for_diagnostic(rejection)
            source_acquisition_rejection_owner_phase_counts[owner_phase] = (
                source_acquisition_rejection_owner_phase_counts.get(owner_phase, 0) + 1
            )
        for observation in summary.lowering_rejections:
            rule_id = str(observation.get("rule_id") or "unknown")
            lowering_observation_rule_counts[rule_id] = (
                lowering_observation_rule_counts.get(rule_id, 0) + 1
            )
            owner_phase = uk_phase_owner_for_diagnostic(observation)
            lowering_observation_owner_phase_counts[owner_phase] = (
                lowering_observation_owner_phase_counts.get(owner_phase, 0) + 1
            )
            reason_code = str(observation.get("reason_code") or "")
            if reason_code:
                lowering_observation_reason_code_counts[reason_code] = (
                    lowering_observation_reason_code_counts.get(reason_code, 0) + 1
                )
        for rejection in lowering_rejections:
            rule_id = str(rejection.get("rule_id") or "unknown")
            lowering_rejection_rule_counts[rule_id] = lowering_rejection_rule_counts.get(rule_id, 0) + 1
            blocking_lowering_rejection_rule_counts[rule_id] = (
                blocking_lowering_rejection_rule_counts.get(rule_id, 0) + 1
            )
            owner_phase = uk_phase_owner_for_diagnostic(rejection)
            lowering_rejection_owner_phase_counts[owner_phase] = (
                lowering_rejection_owner_phase_counts.get(owner_phase, 0) + 1
            )
            blocking_lowering_rejection_owner_phase_counts[owner_phase] = (
                blocking_lowering_rejection_owner_phase_counts.get(owner_phase, 0) + 1
            )
            reason_code = str(rejection.get("reason_code") or "")
            if reason_code:
                lowering_rejection_reason_code_counts[reason_code] = (
                    lowering_rejection_reason_code_counts.get(reason_code, 0) + 1
                )
                blocking_lowering_rejection_reason_code_counts[reason_code] = (
                    blocking_lowering_rejection_reason_code_counts.get(reason_code, 0) + 1
                )
    return {
        "matched_effects": matched_effect_count,
        "matched_effect_count_before_limit": matched_effect_count,
        "emitted_effect_count": emitted_effect_count,
        "truncated": emitted_effect_count < matched_effect_count,
        "diagnostic_count_scope": "emitted_rows",
        "candidate_counts": candidate_counts,
        "replay_applicability_counts": replay_applicability_counts,
        "structural_for_replay_counts": structural_for_replay_counts,
        "metadata_only_count": metadata_only_count,
        "applied_count": applied_count,
        "requires_applied_count": requires_applied_count,
        "source_pathology_counts": dict(sorted(source_pathology_counts.items())),
        "compare_shape_counts": dict(sorted(compare_shape_counts.items())),
        "manual_compile_status_counts": dict(sorted(manual_compile_status_counts.items())),
        "manual_compile_rule_counts": dict(sorted(manual_compile_rule_counts.items())),
        "manual_compile_candidate_rule_counts": dict(
            sorted(manual_compile_candidate_rule_counts.items())
        ),
        "manual_compile_owner_phase_counts": dict(
            sorted(manual_compile_owner_phase_counts.items())
        ),
        "manual_frontier_work_item_family_counts": dict(
            sorted(manual_frontier_work_item_family_counts.items())
        ),
        "manual_frontier_work_item_authorization_status_counts": dict(
            sorted(manual_frontier_work_item_authorization_status_counts.items())
        ),
        "manual_frontier_work_item_candidate_operation_family_counts": dict(
            sorted(manual_frontier_work_item_candidate_operation_family_counts.items())
        ),
        "manual_frontier_work_item_required_validator_check_counts": dict(
            sorted(manual_frontier_work_item_required_validator_check_counts.items())
        ),
        "manual_frontier_work_item_packet_ready_counts": dict(
            sorted(manual_frontier_work_item_packet_ready_counts.items())
        ),
        "manual_frontier_work_item_packet_missing_field_counts": dict(
            sorted(manual_frontier_work_item_packet_missing_field_counts.items())
        ),
        "manual_frontier_work_item_candidate_set_status_counts": dict(
            sorted(manual_frontier_work_item_candidate_set_status_counts.items())
        ),
        "manual_frontier_work_item_source_witness_role_counts": dict(
            sorted(manual_frontier_work_item_source_witness_role_counts.items())
        ),
        "manual_frontier_work_item_source_witness_digest_coverage_counts": dict(
            sorted(
                manual_frontier_work_item_source_witness_digest_coverage_counts.items()
            )
        ),
        "manual_frontier_work_item_missing_candidate_operation_family_count": (
            manual_frontier_work_item_missing_candidate_operation_family_count
        ),
        "manual_frontier_work_item_missing_required_validator_checks_count": (
            manual_frontier_work_item_missing_required_validator_checks_count
        ),
        "manual_frontier_agreement_residual_family_counts": dict(
            sorted(manual_frontier_agreement_residual_family_counts.items())
        ),
        "manual_frontier_agreement_residual_status_counts": dict(
            sorted(manual_frontier_agreement_residual_status_counts.items())
        ),
        "manual_frontier_agreement_residual_owner_phase_counts": dict(
            sorted(manual_frontier_agreement_residual_owner_phase_counts.items())
        ),
        "manual_frontier_agreement_residual_rule_counts": dict(
            sorted(manual_frontier_agreement_residual_rule_counts.items())
        ),
        "manual_frontier_agreement_residual_missing_proof_counts": dict(
            sorted(manual_frontier_agreement_residual_missing_proof_counts.items())
        ),
        "suggested_claim_template_status_counts": dict(
            sorted(suggested_claim_template_status_counts.items())
        ),
        "total_compiled_ops": total_ops,
        "rows_with_resolver_eids": rows_with_resolver_eids,
        "rows_with_lowering_observations": rows_with_lowering_observations,
        "lowering_observation_rule_counts": dict(
            sorted(lowering_observation_rule_counts.items())
        ),
        "lowering_observation_reason_code_counts": dict(
            sorted(lowering_observation_reason_code_counts.items())
        ),
        "lowering_observation_owner_phase_counts": dict(
            sorted(lowering_observation_owner_phase_counts.items())
        ),
        "rows_with_lowering_rejections": rows_with_lowering_rejections,
        "rows_with_blocking_lowering_rejections": rows_with_blocking_lowering_rejections,
        "rows_with_source_acquisition_observations": (
            rows_with_source_acquisition_observations
        ),
        "source_acquisition_observation_rule_counts": dict(
            sorted(source_acquisition_observation_rule_counts.items())
        ),
        "source_acquisition_observation_owner_phase_counts": dict(
            sorted(source_acquisition_observation_owner_phase_counts.items())
        ),
        "rows_with_source_acquisition_rejections": rows_with_source_acquisition_rejections,
        "source_acquisition_rejection_rule_counts": dict(
            sorted(source_acquisition_rejection_rule_counts.items())
        ),
        "source_acquisition_rejection_owner_phase_counts": dict(
            sorted(source_acquisition_rejection_owner_phase_counts.items())
        ),
        "lowering_rejection_rule_counts": dict(sorted(lowering_rejection_rule_counts.items())),
        "lowering_rejection_reason_code_counts": dict(
            sorted(lowering_rejection_reason_code_counts.items())
        ),
        "lowering_rejection_owner_phase_counts": dict(
            sorted(lowering_rejection_owner_phase_counts.items())
        ),
        "blocking_lowering_rejection_rule_counts": dict(
            sorted(blocking_lowering_rejection_rule_counts.items())
        ),
        "blocking_lowering_rejection_reason_code_counts": dict(
            sorted(blocking_lowering_rejection_reason_code_counts.items())
        ),
        "blocking_lowering_rejection_owner_phase_counts": dict(
            sorted(blocking_lowering_rejection_owner_phase_counts.items())
        ),
    }


def _summary_frontier_work_item(
    row: _EffectReportRow,
    *,
    statute_id: str,
) -> Mapping[str, Any]:
    payload = _effect_report_row_jsonable(row, statute_id=statute_id or "")
    work_item = payload.get("frontier_work_item")
    return work_item if isinstance(work_item, Mapping) else {}


def _work_item_packet_completeness(
    work_item: Mapping[str, Any],
) -> Mapping[str, Any]:
    detail = work_item.get("detail")
    if not isinstance(detail, Mapping):
        return {}
    packet = detail.get("packet_completeness")
    return packet if isinstance(packet, Mapping) else {}


def _work_item_candidate_set_status(work_item: Mapping[str, Any]) -> str:
    detail = work_item.get("detail")
    if not isinstance(detail, Mapping):
        return ""
    certificate = detail.get("candidate_set_coverage")
    if not isinstance(certificate, Mapping):
        return ""
    return str(certificate.get("completeness_status") or "")


def _count_agreement_residual(
    residual: Mapping[str, Any],
    *,
    family_counts: dict[str, int],
    status_counts: dict[str, int],
    owner_phase_counts: dict[str, int],
    rule_counts: dict[str, int],
    missing_proof_counts: dict[str, int],
) -> None:
    if not residual:
        return
    family = str(residual.get("family") or "")
    if family:
        family_counts[family] = family_counts.get(family, 0) + 1
    status = str(residual.get("agreement_residual_status") or "")
    if status:
        status_counts[status] = status_counts.get(status, 0) + 1
    owner_phase = str(residual.get("owner_phase") or "")
    if owner_phase:
        owner_phase_counts[owner_phase] = owner_phase_counts.get(owner_phase, 0) + 1
    rule_id = str(residual.get("rule_id") or "")
    if rule_id:
        rule_counts[rule_id] = rule_counts.get(rule_id, 0) + 1
    for proof in residual.get("missing_proofs") or ():
        proof_key = str(proof)
        if proof_key:
            missing_proof_counts[proof_key] = (
                missing_proof_counts.get(proof_key, 0) + 1
            )


def uk_effects_report_jsonable(
    *,
    statute_id: str,
    rows: tuple[_EffectReportRow, ...],
    filters: _EffectFilters,
    summary_only: bool = False,
    matched_effect_count_before_limit: int | None = None,
    bounded_match_scan: bool = False,
    source: dict[str, Any] | None = None,
    parse_rejections: tuple[dict[str, Any], ...] = (),
    source_parse_observations: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    parse_observation_rows = tuple(dict(item) for item in parse_rejections)
    parse_rejection_rows = _blocking_rows(parse_observation_rows)
    source_parse_observation_rows = tuple(dict(item) for item in source_parse_observations)
    source_parse_rejection_rows = _blocking_rows(source_parse_observation_rows)
    filters_payload = _effect_filters_jsonable(filters)
    summary_payload = uk_effects_summary_counts(
        rows,
        statute_id=statute_id,
        matched_effect_count_before_limit=matched_effect_count_before_limit,
    )
    detail: dict[str, Any] = {
        "statute_id": statute_id,
        "effect_feed_parse_rejections": {
            "count": len(parse_rejection_rows),
            "rule_counts": _rule_counts(parse_rejection_rows),
            "rows": list(parse_rejection_rows),
        },
        "effect_feed_observation_count": len(parse_observation_rows),
        "effect_feed_observation_rule_counts": _rule_counts(parse_observation_rows),
        "effect_feed_observations": list(parse_observation_rows),
        "source_parse_rejections": {
            "count": len(source_parse_rejection_rows),
            "rule_counts": _rule_counts(source_parse_rejection_rows),
            "rows": list(source_parse_rejection_rows),
        },
        "source_parse_observation_count": len(source_parse_observation_rows),
        "source_parse_observation_rule_counts": _rule_counts(source_parse_observation_rows),
        "source_parse_observations": list(source_parse_observation_rows),
    }
    if source is not None:
        detail["source"] = source
    if filters.fast_limit:
        detail["fast_limit"] = {
            "applied": True,
            "matched_effect_count_exact": False,
            "summary_scope": "emitted_fast_limit_rows",
        }
    if bounded_match_scan:
        detail["bounded_match_scan"] = {
            "applied": True,
            "matched_effect_count_exact": False,
            "summary_scope": "emitted_bounded_rows",
        }
    report_rows: tuple[dict[str, Any], ...] = ()
    if not summary_only:
        report_rows = tuple(
            _effect_report_row_jsonable(row, statute_id=statute_id) for row in rows
        )
    return EvidenceSurfaceReport(
        jurisdiction="uk",
        report_kind="uk_effects_frontier_report",
        schema="lawvm.uk_effects_frontier_report.v1",
        truth_claim="uk_effect_feed_and_frontier_diagnostics_only",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary_payload,
        filters=filters_payload,
        filtered_summary=summary_payload,
        rows=report_rows,
        rows_truncated=bool(summary_payload.get("truncated")),
        detail=detail,
    ).to_dict()


def _effect_context_source_jsonable(context: _EffectSummaryContext) -> dict[str, Any]:
    return {
        "archive_path": str(getattr(context, "archive_path", "")),
        "enacted_url": str(getattr(context, "enacted_url", "")),
        "oracle_url": str(getattr(context, "oracle_url", "")),
        "enacted_missing": bool(getattr(context, "enacted_missing", False)),
        "oracle_missing": bool(getattr(context, "oracle_missing", False)),
        "enacted_source_status": str(getattr(context, "enacted_source_status", "")),
        "oracle_source_status": str(getattr(context, "oracle_source_status", "")),
        "enacted_source_size": int(getattr(context, "enacted_source_size", 0) or 0),
        "oracle_source_size": int(getattr(context, "oracle_source_size", 0) or 0),
        "enacted_source_sha256": str(getattr(context, "enacted_source_sha256", "") or ""),
        "oracle_source_sha256": str(getattr(context, "oracle_source_sha256", "") or ""),
        "enacted_source_parse_failed": bool(
            getattr(context, "enacted_source_parse_failed", False)
        ),
        "oracle_source_parse_failed": bool(getattr(context, "oracle_source_parse_failed", False)),
    }


def _rule_counts(rows: tuple[dict[str, Any], ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        rule_id = str(row.get("rule_id") or "unknown")
        counts[rule_id] = counts.get(rule_id, 0) + 1
    return dict(sorted(counts.items()))


def _blocking_rows(rows: tuple[dict[str, Any], ...]) -> tuple[dict[str, Any], ...]:
    return tuple(row for row in rows if is_blocking_compile_record(CompileRecord.from_mapping(row)))


def _effect_filters_jsonable(filters: _EffectFilters) -> dict[str, Any]:
    return {
        "affected_contains": filters.affected_contains,
        "affecting_contains": filters.affecting_contains,
        "effect_type_contains": filters.effect_type_contains,
        "source_pathology": filters.source_pathology,
        "lowering_rule": filters.lowering_rule,
        "lowering_reason_code": filters.lowering_reason_code,
        "blocking_only": filters.blocking_only,
        "source_acquisition_rule": filters.source_acquisition_rule,
        "manual_compile_status": filters.manual_compile_status,
        "manual_compile_rule": filters.manual_compile_rule,
        "claim_template_status": filters.claim_template_status,
        "applied_only": filters.applied_only,
        "structural_only": filters.structural_only,
        "candidate_only": filters.candidate_only,
        "non_candidate_only": filters.non_candidate_only,
        "limit": filters.limit,
        "fast_limit": filters.fast_limit,
        "applicability_mode": filters.applicability_mode,
    }


def _effect_rows_to_summarize(
    rows: list[Any],
    *,
    limit: int | None,
    candidate_only: bool,
    non_candidate_only: bool,
    post_summary_filter: bool = False,
) -> list[Any]:
    if limit is None or candidate_only or non_candidate_only or post_summary_filter:
        return rows
    return rows[:limit]


def _effect_summary_matches_filters(
    summary: _EffectSummary,
    *,
    source_pathology: str = "",
    lowering_rule: str = "",
    lowering_reason_code: str = "",
    blocking_only: bool = False,
    source_acquisition_rule: str = "",
    manual_compile_status: str = "",
    manual_compile_rule: str = "",
) -> bool:
    if source_pathology:
        actual_source_pathology = summary.source_pathology or "__none__"
        if actual_source_pathology != source_pathology:
            return False
    if lowering_rule:
        lowering_rules = _rule_counts(tuple(summary.lowering_rejections))
        if lowering_rule not in lowering_rules:
            return False
    if lowering_reason_code:
        reason_codes = _lowering_reason_code_counts(summary)
        if lowering_reason_code not in reason_codes:
            return False
    if blocking_only and not _blocking_rows(tuple(summary.lowering_rejections)):
        return False
    if source_acquisition_rule:
        source_acquisition_rules = _rule_counts(tuple(summary.source_acquisition_rejections))
        if source_acquisition_rule not in source_acquisition_rules:
            return False
    if manual_compile_status:
        actual_status = summary.manual_compile_status or "__none__"
        if actual_status != manual_compile_status:
            return False
    if manual_compile_rule:
        actual_rule = summary.manual_compile_rule_id or "__none__"
        if actual_rule != manual_compile_rule:
            return False
    return True


def _lowering_reason_code_counts(summary: _EffectSummary) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in summary.lowering_rejections:
        reason_code = str(record.get("reason_code") or "")
        if reason_code:
            counts[reason_code] = counts.get(reason_code, 0) + 1
    return counts


def _actionable_claim_template_status(
    *,
    statute_id: str,
    row: _EffectReportRow,
) -> str:
    summary = row.summary
    if summary.manual_compile_status not in {
        "deterministic_frontend_candidate",
        "manual_compile_candidate",
        "source_or_feed_target_conflict",
    } or not summary.manual_compile_rule_id:
        return "__not_actionable__"
    suggested_claim_template = _manual_compile_suggested_claim_template(
        statute_id=statute_id,
        row=row,
    )
    return "available" if suggested_claim_template else "not_available"


def _effect_row_matches_filters(
    row: _EffectReportRow,
    *,
    statute_id: str = "",
    source_pathology: str = "",
    lowering_rule: str = "",
    lowering_reason_code: str = "",
    blocking_only: bool = False,
    source_acquisition_rule: str = "",
    manual_compile_status: str = "",
    manual_compile_rule: str = "",
    claim_template_status: str = "",
) -> bool:
    if not _effect_summary_matches_filters(
        row.summary,
        source_pathology=source_pathology,
        lowering_rule=lowering_rule,
        lowering_reason_code=lowering_reason_code,
        blocking_only=blocking_only,
        source_acquisition_rule=source_acquisition_rule,
        manual_compile_status=manual_compile_status,
        manual_compile_rule=manual_compile_rule,
    ):
        return False
    return not claim_template_status or (
        _actionable_claim_template_status(statute_id=statute_id, row=row)
        == claim_template_status
    )


def _effect_report_row_jsonable(
    row: _EffectReportRow,
    *,
    statute_id: str,
) -> dict[str, Any]:
    from lawvm.uk_legislation.execution_authorization import (
        uk_execution_authorization_from_manual_frontier,
    )
    from lawvm.uk_legislation.frontier_work_items import (
        uk_frontier_work_item_from_manual_frontier_row,
    )
    from lawvm.tools.uk_effect import (
        blocking_lowering_rejection_rule_counts,
        has_blocking_lowering_rejection,
        lowering_rejection_rule_counts,
    )

    effect = row.effect
    summary = row.summary
    source_acquisition_observations = tuple(summary.source_acquisition_rejections)
    source_acquisition_rejections = _blocking_rows(source_acquisition_observations)
    lowering_observations = tuple(summary.lowering_rejections)
    lowering_rejections = _blocking_rows(lowering_observations)
    execution_authorization: Mapping[str, Any] = {}
    owner_phase = (
        summary.manual_compile_owner_phase
        or uk_phase_owner_for_manual_frontier(
            manual_compile_status=summary.manual_compile_status or "",
            manual_compile_rule_id=summary.manual_compile_rule_id or "",
            source_pathology=summary.source_pathology or "",
        )
    )
    if summary.manual_compile_status and owner_phase:
        execution_authorization = uk_execution_authorization_from_manual_frontier(
            manual_compile_status=summary.manual_compile_status,
            manual_compile_rule_id=summary.manual_compile_rule_id,
            owner_phase=owner_phase,
        ).to_dict()
    suggested_claim_template = _manual_compile_suggested_claim_template(
        statute_id=statute_id,
        row=row,
    )
    source_payload: dict[str, Any] = {
        "extracted": summary.source_extracted,
        "tag": summary.source_extracted_tag,
        "text_preview": summary.source_extracted_text_preview,
    }
    if summary.source_context:
        source_payload["context"] = dict(summary.source_context)
    payload = {
        "statute_id": statute_id,
        "effect_id": effect.effect_id,
        "effect_type": effect.effect_type or "",
        "affected_provisions": effect.affected_provisions,
        "affecting_act_id": effect.affecting_act_id,
        "affecting_provisions": effect.affecting_provisions,
        "effective_date": effect.effective_date or "",
        "applied": effect.applied,
        "requires_applied": effect.requires_applied,
        "metadata_only": bool(getattr(effect, "metadata_only", False)),
        "replay_applicable": summary.replay_applicable,
        "structural": effect.is_structural,
        "structural_for_replay": summary.structural_for_replay,
        "applicability_mode": summary.applicability_mode,
        "source_pathology": summary.source_pathology or "",
        "source": source_payload,
        "affecting_source_witness": {
            "affecting_act_id": effect.affecting_act_id,
            "affecting_provisions": effect.affecting_provisions,
            "source_status": summary.affecting_source_status,
            "source_size": summary.affecting_source_size,
            "source_sha256": summary.affecting_source_sha256,
        },
        "compare_shape": summary.compare_shape or "",
        "text_patch_evidence": _text_patch_evidence_jsonable(summary),
        "manual_compile_frontier": {
            "manual_frontier_status": summary.manual_compile_status or "",
            "rule_id": summary.manual_compile_rule_id or "",
            "reason": summary.manual_compile_reason or "",
            "owner_phase": owner_phase,
            "lowering_rule_ids": list(summary.manual_compile_lowering_rule_ids),
            "blocking_lowering_rule_ids": list(
                summary.manual_compile_blocking_lowering_rule_ids
            ),
        },
        "suggested_claim_template_status": (
            "available" if suggested_claim_template else "not_available"
        ),
        "suggested_claim_template": suggested_claim_template,
        "execution_authorization": execution_authorization,
        "candidate": summary.candidate,
        "compiled_op_count": summary.n_ops,
        "resolver_eids": list(summary.resolver_eids),
        "lowering_observation_rule_counts": lowering_rejection_rule_counts(
            list(lowering_observations)
        ),
        "lowering_observations": [dict(item) for item in lowering_observations],
        "lowering_rejection_rule_counts": lowering_rejection_rule_counts(
            list(lowering_rejections)
        ),
        "source_acquisition_rejection_rule_counts": _rule_counts(
            source_acquisition_rejections
        ),
        "source_acquisition_rejections": [
            dict(item) for item in source_acquisition_rejections
        ],
        "source_acquisition_observation_rule_counts": _rule_counts(
            source_acquisition_observations
        ),
        "source_acquisition_observations": [
            dict(item) for item in source_acquisition_observations
        ],
        "blocking_lowering_rejection_rule_counts": blocking_lowering_rejection_rule_counts(
            lowering_rejections
        ),
        "has_blocking_lowering_rejection": has_blocking_lowering_rejection(
            lowering_rejections
        ),
        "lowering_rejections": [dict(item) for item in lowering_rejections],
    }
    if execution_authorization.get("effect_execution_authorization") is False:
        payload["frontier_work_item"] = (
            uk_frontier_work_item_from_manual_frontier_row(
                {
                    **payload,
                    "owner_phase": owner_phase,
                    "manual_compile_status": summary.manual_compile_status or "",
                    "manual_compile_rule_id": summary.manual_compile_rule_id or "",
                    "executable": execution_authorization["executable"],
                    "effect_execution_authorization": execution_authorization["effect_execution_authorization"],
                    "authorization_status": execution_authorization[
                        "authorization_status"
                    ],
                    "required_proofs": execution_authorization["required_proofs"],
                    "safe_default": execution_authorization["safe_default"],
                    "forbidden_shortcuts": execution_authorization[
                        "forbidden_shortcuts"
                    ],
                }
            ).to_dict()
        )
    else:
        payload["frontier_work_item"] = {}
    payload["candidate_set_coverage"] = (
        _candidate_set_coverage_from_frontier_work_item(
            payload["frontier_work_item"]
        )
    )
    payload["agreement_residual"] = _manual_compile_agreement_residual(payload)
    _attach_agreement_residual_to_frontier_work_item(payload)
    return payload


def _candidate_set_coverage_from_frontier_work_item(
    work_item: Any,
) -> dict[str, Any]:
    if not isinstance(work_item, Mapping):
        return {}
    detail = work_item.get("detail")
    if not isinstance(detail, Mapping):
        return {}
    certificate = detail.get("candidate_set_coverage")
    return dict(certificate) if isinstance(certificate, Mapping) else {}


def _manual_compile_agreement_residual(payload: Mapping[str, Any]) -> dict[str, Any]:
    authorization = payload.get("execution_authorization")
    authorization_payload = authorization if isinstance(authorization, Mapping) else {}
    frontier_work_item = payload.get("frontier_work_item")
    work_item_payload = frontier_work_item if isinstance(frontier_work_item, Mapping) else {}
    if not str(payload.get("manual_compile_status") or "") and not work_item_payload:
        return {}
    work_item_id = str(
        payload.get("work_item_id")
        or work_item_payload.get("work_item_id")
        or payload.get("effect_id")
        or "unknown"
    )
    candidate_set_coverage = payload.get("candidate_set_coverage")
    certificate_payload = (
        candidate_set_coverage if isinstance(candidate_set_coverage, Mapping) else {}
    )
    return AgreementResidual(
        residual_id=work_item_id,
        jurisdiction="uk",
        agreement_surface="manual_compile_frontier_vs_current_oracle",
        family=_manual_compile_agreement_residual_family(payload),
        agreement_residual_status="frontier",
        owner_phase=str(
            payload.get("owner_phase")
            or payload.get("manual_compile_owner_phase")
            or work_item_payload.get("owner_phase")
            or "typed_elaboration"
        ),
        rule_id="uk_manual_compile_accepted_non_executable_frontier",
        source_artifact_id=str(payload.get("statute_id") or ""),
        replay_count=0,
        oracle_count=0,
        missing_proofs=tuple(
            str(proof)
            for proof in (
                payload.get("required_proofs")
                or authorization_payload.get("required_proofs")
                or ()
            )
        ),
        safe_default="record_manual_frontier_without_mutating_replay",
        forbidden_shortcuts=_manual_compile_agreement_forbidden_shortcuts(payload),
        detail={
            "effect_id": str(payload.get("effect_id") or ""),
            "manual_compile_status": str(payload.get("manual_compile_status") or ""),
            "manual_compile_rule_id": str(payload.get("manual_compile_rule_id") or ""),
            "source_pathology": str(payload.get("source_pathology") or ""),
            "compare_shape": _manual_compile_compare_shape(payload),
            "candidate_set_completeness_status": str(
                certificate_payload.get("completeness_status") or ""
            ),
            "compiled_op_count": int(payload.get("compiled_op_count") or 0),
            "suggested_claim_template_status": str(
                payload.get("suggested_claim_template_status") or ""
            ),
            "authorization_status": str(
                payload.get("authorization_status")
                or authorization_payload.get("authorization_status")
                or ""
            ),
        },
    ).to_dict()


def _manual_compile_agreement_residual_family(
    payload: Mapping[str, Any],
) -> AgreementResidualFamily:
    if str(payload.get("source_pathology") or ""):
        return "source_pathology"
    if _manual_compile_compare_shape(payload) not in {"", "commensurable"}:
        return "non_commensurable_surface"
    return "accepted_non_executable_frontier"


def _manual_compile_compare_shape(payload: Mapping[str, Any]) -> str:
    compare_shape = payload.get("compare_shape")
    if compare_shape:
        return str(compare_shape)
    target_context = payload.get("target_context")
    if isinstance(target_context, Mapping):
        return str(target_context.get("compare_shape") or "")
    frontier_work_item = payload.get("frontier_work_item")
    if isinstance(frontier_work_item, Mapping):
        compare_witness = frontier_work_item.get("compare_witness")
        if isinstance(compare_witness, Mapping):
            return str(compare_witness.get("compare_shape") or "")
    return ""


def _manual_compile_agreement_forbidden_shortcuts(
    payload: Mapping[str, Any],
) -> tuple[str, ...]:
    shortcuts = [
        str(shortcut)
        for shortcut in payload.get("forbidden_shortcuts") or ()
        if str(shortcut)
    ]
    execution_authorization = payload.get("execution_authorization")
    if isinstance(execution_authorization, Mapping):
        shortcuts.extend(
            str(shortcut)
            for shortcut in execution_authorization.get("forbidden_shortcuts") or ()
            if str(shortcut)
        )
    for shortcut in (
        "manual_claim_as_replay_authority",
        "oracle_backed_mutation",
        "agreement_as_execution_authorization",
    ):
        if shortcut not in shortcuts:
            shortcuts.append(shortcut)
    return tuple(dict.fromkeys(shortcuts))


def _attach_agreement_residual_to_frontier_work_item(payload: dict[str, Any]) -> None:
    frontier_work_item = payload.get("frontier_work_item")
    agreement_residual = payload.get("agreement_residual")
    if not isinstance(frontier_work_item, dict) or not isinstance(
        agreement_residual,
        Mapping,
    ):
        return
    detail = frontier_work_item.get("detail")
    if not isinstance(detail, dict):
        return
    detail["agreement_residual"] = dict(agreement_residual)


def _manual_compile_work_item_id(
    *,
    statute_id: str,
    effect: Any,
    summary: _EffectSummary,
) -> str:
    parts = (
        "uk_manual_compile_frontier",
        statute_id,
        str(getattr(effect, "effect_id", "") or ""),
        str(getattr(effect, "affecting_act_id", "") or ""),
        str(getattr(effect, "affected_provisions", "") or ""),
        summary.source_extracted_text_preview or "",
        summary.manual_compile_status or "",
        summary.manual_compile_rule_id or "",
    )
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]
    return f"uk-manual-frontier-{digest}"


def _manual_compile_source_jsonable(source: Mapping[str, Any]) -> dict[str, Any]:
    payload = dict(source)
    preview = str(payload.get("text_preview") or "")
    payload["text_preview_sha256"] = (
        hashlib.sha256(preview.encode("utf-8")).hexdigest() if preview else ""
    )
    return payload


def _format_legal_address_path(address: Any) -> str:
    return "/".join(f"{kind}:{label}" for kind, label in address.path)


def _compiled_text_patch_evidence(ops: Iterable[Any]) -> tuple[dict[str, Any], ...]:
    evidence: list[dict[str, Any]] = []
    for op in ops:
        patch = op.text_patch
        if patch is None:
            continue
        row = {
            "op_id": str(op.op_id),
            "action": legacy_text_action_value(op),
            "target": _format_legal_address_path(op.target),
            "patch_kind": str(patch.kind.value),
            "match_text": str(patch.selector.match_text),
            "replacement": str(patch.replacement or ""),
            "occurrence": int(patch.selector.occurrence),
            "end_occurrence": int(patch.selector.end_occurrence),
        }
        if op.payload is not None:
            row["payload_kind"] = str(op.payload.kind)
        evidence.append(row)
    return tuple(evidence)


def _text_patch_evidence_jsonable(summary: _EffectSummary) -> dict[str, Any]:
    samples = tuple(dict(item) for item in summary.text_patch_evidence)
    return {
        "schema": "lawvm.uk_text_patch_compile_evidence.v1",
        "sample_count": len(samples),
        "samples": list(samples),
    }


def _uk_replay_regime_jsonable(regime: Any) -> dict[str, Any]:
    return {
        "allow_metadata_backfill": bool(regime.allow_metadata_backfill),
        "allow_oracle_alignment": bool(regime.allow_oracle_alignment),
        "allow_metadata_only_effects": bool(regime.allow_metadata_only_effects),
        "applicability_mode": str(regime.applicability_mode),
        "authority_mode": str(regime.authority_mode),
    }


def _manual_compile_evidence_row_jsonable(
    *,
    statute_id: str,
    row: _EffectReportRow,
    context: _EffectSummaryContext,
    replay_regime: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    from lawvm.uk_legislation.frontier_work_items import (
        uk_frontier_work_item_from_manual_frontier_row,
    )
    from lawvm.uk_legislation.execution_authorization import (
        uk_execution_authorization_from_manual_frontier,
    )

    effect_payload = _effect_report_row_jsonable(row, statute_id=statute_id)
    summary = row.summary
    effect = row.effect
    suggested_claim_template = _manual_compile_suggested_claim_template(
        statute_id=statute_id,
        row=row,
    )
    replay_regime_payload = {
        str(key): value
        for key, value in dict(replay_regime or {}).items()
        if value is not None
    }
    owner_phase = (
        summary.manual_compile_owner_phase
        or uk_phase_owner_for_manual_frontier(
            manual_compile_status=summary.manual_compile_status or "",
            manual_compile_rule_id=summary.manual_compile_rule_id or "",
            source_pathology=summary.source_pathology or "",
        )
    )
    execution_authorization = dict(effect_payload["execution_authorization"])
    if not execution_authorization:
        execution_authorization = uk_execution_authorization_from_manual_frontier(
            manual_compile_status=summary.manual_compile_status or "",
            manual_compile_rule_id=summary.manual_compile_rule_id or "",
            owner_phase=owner_phase,
        ).to_dict()
    payload = {
        "schema": "lawvm.uk_manual_compile_frontier.v1",
        "rule_id": "uk_manual_compile_frontier_workqueue",
        "family": "manual_compile_frontier",
        "phase": "lowering",
        "jurisdiction": "uk",
        "work_item_kind": "semantic_compile_candidate",
        "claim_kind": "semantic_compile",
        "claim_status": "unresolved_work_item",
        "validator_status": "not_validated",
        "work_item_id": _manual_compile_work_item_id(
            statute_id=statute_id,
            effect=effect,
            summary=summary,
        ),
        "statute_id": statute_id,
        "effect_id": effect.effect_id,
        "affected_uri": str(getattr(effect, "affected_uri", "") or ""),
        "affecting_uri": str(getattr(effect, "affecting_uri", "") or ""),
        "affecting_act_id": effect.affecting_act_id,
        "affected_provisions": effect.affected_provisions,
        "affecting_provisions": effect.affecting_provisions,
        "effect_type": effect.effect_type or "",
        "effective_date": effect.effective_date or "",
        "applied": bool(effect.applied),
        "requires_applied": bool(effect.requires_applied),
        "metadata_only": bool(getattr(effect, "metadata_only", False)),
        "manual_compile_status": summary.manual_compile_status or "",
        "manual_compile_rule_id": summary.manual_compile_rule_id or "",
        "manual_compile_reason": summary.manual_compile_reason or "",
        "owner_phase": owner_phase,
        "manual_compile_owner_phase": owner_phase,
        "manual_compile_lowering_rule_ids": list(
            summary.manual_compile_lowering_rule_ids
        ),
        "manual_compile_blocking_lowering_rule_ids": list(
            summary.manual_compile_blocking_lowering_rule_ids
        ),
        "suggested_claim_template_status": (
            "available" if suggested_claim_template else "not_available"
        ),
        "suggested_claim_template": suggested_claim_template,
        "source_pathology": summary.source_pathology or "",
        "source": _manual_compile_source_jsonable(effect_payload["source"]),
        "affecting_source_witness": effect_payload["affecting_source_witness"],
        "target_context": {
            "surface": "effect_feed_affected_provisions",
            "affected_provisions": effect.affected_provisions,
            "resolver_eids": effect_payload["resolver_eids"],
            "compare_shape": effect_payload["compare_shape"],
        },
        "compiled_op_count": summary.n_ops,
        "text_patch_evidence": _text_patch_evidence_jsonable(summary),
        "replay_applicable": summary.replay_applicable,
        "structural_for_replay": summary.structural_for_replay,
        "lowering_observation_rule_counts": effect_payload["lowering_observation_rule_counts"],
        "lowering_observations": effect_payload["lowering_observations"],
        "lowering_rejection_rule_counts": effect_payload["lowering_rejection_rule_counts"],
        "lowering_rejections": effect_payload["lowering_rejections"],
        "blocking_lowering_rejection_rule_counts": (
            effect_payload["blocking_lowering_rejection_rule_counts"]
        ),
        "source_acquisition_rejection_rule_counts": (
            effect_payload["source_acquisition_rejection_rule_counts"]
        ),
        "source_acquisition_rejections": effect_payload["source_acquisition_rejections"],
        "source_acquisition_observation_rule_counts": (
            effect_payload["source_acquisition_observation_rule_counts"]
        ),
        "source_acquisition_observations": effect_payload["source_acquisition_observations"],
        "source_witness": _effect_context_source_jsonable(context),
        "execution_authorization": execution_authorization,
        "executable": bool(execution_authorization.get("executable", False)),
        "effect_execution_authorization": bool(
            execution_authorization.get("effect_execution_authorization", False)
        ),
        "authorization_status": str(
            execution_authorization.get("authorization_status") or ""
        ),
        "authorization_rule_id": str(
            execution_authorization.get("authorization_rule_id") or ""
        ),
        "required_proofs": list(execution_authorization.get("required_proofs") or ()),
        "safe_default": str(execution_authorization.get("safe_default") or ""),
        "forbidden_shortcuts": list(
            execution_authorization.get("forbidden_shortcuts") or ()
        ),
        "replay_regime": replay_regime_payload,
        "blocking": False,
        "strict_disposition": "record",
        "quirks_disposition": QuirksDisposition.RECORD,
    }
    if payload["effect_execution_authorization"] is False:
        payload["frontier_work_item"] = (
            uk_frontier_work_item_from_manual_frontier_row(payload).to_dict()
        )
    else:
        payload["frontier_work_item"] = {}
    payload["candidate_set_coverage"] = (
        _candidate_set_coverage_from_frontier_work_item(
            payload["frontier_work_item"]
        )
    )
    payload["agreement_residual"] = _manual_compile_agreement_residual(payload)
    _attach_agreement_residual_to_frontier_work_item(payload)
    return payload


def _write_manual_compile_evidence_jsonl(
    path: Path,
    *,
    statute_id: str,
    rows: tuple[_EffectReportRow, ...],
    context: _EffectSummaryContext,
    replay_regime: Mapping[str, Any] | None = None,
) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            payload = _manual_compile_evidence_row_jsonable(
                statute_id=statute_id,
                row=row,
                context=context,
                replay_regime=replay_regime,
            )
            handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True))
            handle.write("\n")
            count += 1
    return count


def _format_count_map(counts: dict[str, int]) -> str:
    if not counts:
        return "{}"
    return ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))


def _format_row_rule_counts(counts: dict[str, int]) -> str:
    if not counts:
        return "{}"
    return ",".join(f"{rule_id}={count}" for rule_id, count in sorted(counts.items()))


def _print_uk_effects_summary(summary_counts: dict[str, Any]) -> None:
    print(f"Matched effects: {summary_counts['matched_effects']}")
    if summary_counts["emitted_effect_count"] != summary_counts["matched_effects"]:
        print(f"Emitted effects: {summary_counts['emitted_effect_count']}")
    truncated = bool(
        summary_counts.get(
            "truncated",
            summary_counts["emitted_effect_count"] < summary_counts["matched_effects"],
        )
    )
    print(f"Truncated: {str(truncated).lower()}")
    if truncated:
        print(
            "Diagnostic counts scope: "
            f"{summary_counts.get('diagnostic_count_scope', 'emitted_rows')}"
        )
    print(
        "Candidates: "
        f"{summary_counts['candidate_counts']['candidate']} yes / "
        f"{summary_counts['candidate_counts']['not_candidate']} no"
    )
    print(
        "Replay-applicable: "
        f"{summary_counts['replay_applicability_counts']['replay_applicable']} yes / "
        f"{summary_counts['replay_applicability_counts']['not_replay_applicable']} no"
    )
    print(
        "Structural-for-replay: "
        f"{summary_counts['structural_for_replay_counts']['structural_for_replay']} yes / "
        f"{summary_counts['structural_for_replay_counts']['not_structural_for_replay']} no"
    )
    print(
        "Effect lanes: "
        f"metadata-only={summary_counts['metadata_only_count']} "
        f"applied={summary_counts['applied_count']} "
        f"requires-applied={summary_counts['requires_applied_count']}"
    )
    print(f"Compiled ops: {summary_counts['total_compiled_ops']}")
    print(
        "Rows with resolver EIDs: "
        f"{summary_counts.get('rows_with_resolver_eids', 0)}"
    )
    print(
        "Rows with lowering rejections: "
        f"{summary_counts.get('rows_with_lowering_rejections', 0)}"
    )
    source_pathology_counts = summary_counts.get("source_pathology_counts", {})
    if source_pathology_counts:
        print("Source pathology counts: " + _format_count_map(source_pathology_counts))
    compare_shape_counts = summary_counts.get("compare_shape_counts", {})
    if compare_shape_counts:
        print("Compare shape counts: " + _format_count_map(compare_shape_counts))
    manual_compile_status_counts = summary_counts.get("manual_compile_status_counts", {})
    if manual_compile_status_counts:
        print(
            "Manual compile frontier statuses: "
            + _format_count_map(manual_compile_status_counts)
        )
    manual_compile_owner_phase_counts = summary_counts.get(
        "manual_compile_owner_phase_counts",
        {},
    )
    if manual_compile_owner_phase_counts:
        print(
            "Manual compile frontier owner phases: "
            + _format_count_map(manual_compile_owner_phase_counts)
        )
    suggested_claim_template_status_counts = summary_counts.get(
        "suggested_claim_template_status_counts",
        {},
    )
    if suggested_claim_template_status_counts:
        print(
            "Suggested claim templates: "
            + _format_count_map(suggested_claim_template_status_counts)
        )
    manual_compile_rule_counts = summary_counts.get("manual_compile_rule_counts", {})
    if manual_compile_rule_counts:
        print("Manual compile frontier rules:")
        for rule_id, count in manual_compile_rule_counts.items():
            print(f"  {rule_id}: {count}")
    manual_compile_candidate_rule_counts = summary_counts.get(
        "manual_compile_candidate_rule_counts",
        {},
    )
    if manual_compile_candidate_rule_counts:
        print("Manual compile candidate rules:")
        for rule_id, count in manual_compile_candidate_rule_counts.items():
            print(f"  {rule_id}: {count}")
    agreement_family_counts = summary_counts.get(
        "manual_frontier_agreement_residual_family_counts",
        {},
    )
    if agreement_family_counts:
        print(
            "Manual frontier agreement residual families: "
            + _format_count_map(agreement_family_counts)
        )
    agreement_status_counts = summary_counts.get(
        "manual_frontier_agreement_residual_status_counts",
        {},
    )
    if agreement_status_counts:
        print(
            "Manual frontier agreement residual statuses: "
            + _format_count_map(agreement_status_counts)
        )
    agreement_missing_proof_counts = summary_counts.get(
        "manual_frontier_agreement_residual_missing_proof_counts",
        {},
    )
    if agreement_missing_proof_counts:
        print(
            "Manual frontier agreement residual missing proofs: "
            + _format_count_map(agreement_missing_proof_counts)
        )
    source_acquisition_rejection_rule_counts = summary_counts.get(
        "source_acquisition_rejection_rule_counts",
        {},
    )
    source_acquisition_observation_rule_counts = summary_counts.get(
        "source_acquisition_observation_rule_counts",
        {},
    )
    if source_acquisition_observation_rule_counts:
        print(
            "Rows with source acquisition observations: "
            f"{summary_counts.get('rows_with_source_acquisition_observations', 0)}"
        )
        owner_phase_counts = summary_counts.get(
            "source_acquisition_observation_owner_phase_counts",
            {},
        )
        if owner_phase_counts:
            print(
                "Source acquisition observation owner phases: "
                + _format_count_map(owner_phase_counts)
            )
        print("Source acquisition observation rules:")
        for rule_id, count in source_acquisition_observation_rule_counts.items():
            print(f"  {rule_id}: {count}")
    if source_acquisition_rejection_rule_counts:
        print(
            "Rows with source acquisition rejections: "
            f"{summary_counts.get('rows_with_source_acquisition_rejections', 0)}"
        )
        owner_phase_counts = summary_counts.get(
            "source_acquisition_rejection_owner_phase_counts",
            {},
        )
        if owner_phase_counts:
            print(
                "Source acquisition rejection owner phases: "
                + _format_count_map(owner_phase_counts)
            )
        print("Source acquisition rejection rules:")
        for rule_id, count in source_acquisition_rejection_rule_counts.items():
            print(f"  {rule_id}: {count}")
    if summary_counts.get("lowering_observation_rule_counts"):
        print(
            "Rows with lowering observations: "
            f"{summary_counts.get('rows_with_lowering_observations', 0)}"
        )
        owner_phase_counts = summary_counts.get(
            "lowering_observation_owner_phase_counts",
            {},
        )
        if owner_phase_counts:
            print(
                "Lowering observation owner phases: "
                + _format_count_map(owner_phase_counts)
            )
        print("Lowering observation rules:")
        for rule_id, count in summary_counts["lowering_observation_rule_counts"].items():
            print(f"  {rule_id}: {count}")
    if summary_counts.get("lowering_observation_reason_code_counts"):
        print("Lowering observation reason codes:")
        for reason_code, count in summary_counts[
            "lowering_observation_reason_code_counts"
        ].items():
            print(f"  {reason_code}: {count}")
    if summary_counts["lowering_rejection_rule_counts"]:
        owner_phase_counts = summary_counts.get(
            "lowering_rejection_owner_phase_counts",
            {},
        )
        if owner_phase_counts:
            print(
                "Lowering rejection owner phases: "
                + _format_count_map(owner_phase_counts)
            )
        print("Lowering rejection rules:")
        for rule_id, count in summary_counts["lowering_rejection_rule_counts"].items():
            print(f"  {rule_id}: {count}")
    if summary_counts.get("lowering_rejection_reason_code_counts"):
        print("Lowering rejection reason codes:")
        for reason_code, count in summary_counts[
            "lowering_rejection_reason_code_counts"
        ].items():
            print(f"  {reason_code}: {count}")
    if summary_counts["blocking_lowering_rejection_rule_counts"]:
        print(
            "Rows with blocking lowering rejections: "
            f"{summary_counts.get('rows_with_blocking_lowering_rejections', 0)}"
        )
        owner_phase_counts = summary_counts.get(
            "blocking_lowering_rejection_owner_phase_counts",
            {},
        )
        if owner_phase_counts:
            print(
                "Blocking lowering rejection owner phases: "
                + _format_count_map(owner_phase_counts)
            )
        print("Blocking lowering rejection rules:")
        for rule_id, count in summary_counts["blocking_lowering_rejection_rule_counts"].items():
            print(f"  {rule_id}: {count}")
    if summary_counts.get("blocking_lowering_rejection_reason_code_counts"):
        print("Blocking lowering rejection reason codes:")
        for reason_code, count in summary_counts[
            "blocking_lowering_rejection_reason_code_counts"
        ].items():
            print(f"  {reason_code}: {count}")


def main(args: "argparse.Namespace") -> None:
    from farchive import Farchive
    from lawvm.tools.uk_replay_regime import normalize_uk_replay_regime
    from lawvm.uk_legislation.effects import (
        load_effects_for_statute_from_archive,
    )

    replay_regime = normalize_uk_replay_regime(args)
    replay_regime_payload = _uk_replay_regime_jsonable(replay_regime)
    statute_id: str = args.statute_id
    db_arg: str | None = getattr(args, "db", None)
    affected_contains: str = (getattr(args, "affected_contains", "") or "").lower()
    affecting_contains: str = (getattr(args, "affecting_contains", "") or "").lower()
    effect_type_contains: str = (getattr(args, "effect_type_contains", "") or "").lower()
    source_pathology_filter: str = getattr(args, "source_pathology", "") or ""
    lowering_rule_filter: str = getattr(args, "lowering_rule", "") or ""
    lowering_reason_code_filter: str = getattr(args, "lowering_reason_code", "") or ""
    blocking_only: bool = bool(getattr(args, "blocking_only", False))
    source_acquisition_rule_filter: str = getattr(args, "source_acquisition_rule", "") or ""
    manual_compile_status_filter: str = getattr(args, "manual_compile_status", "") or ""
    manual_compile_rule_filter: str = getattr(args, "manual_compile_rule", "") or ""
    claim_template_status_filter: str = getattr(args, "claim_template_status", "") or ""
    limit: int | None = getattr(args, "limit", None)
    applied_only: bool = bool(getattr(args, "applied_only", False))
    structural_only: bool = bool(getattr(args, "structural_only", False))
    candidate_only: bool = bool(getattr(args, "candidate_only", False))
    non_candidate_only: bool = bool(getattr(args, "non_candidate_only", False))
    json_output: bool = bool(getattr(args, "json", False))
    summary_only: bool = bool(getattr(args, "summary_only", False))
    fast_limit: bool = bool(getattr(args, "fast_limit", False))
    evidence_jsonl_arg: str = getattr(args, "evidence_jsonl", "") or ""
    applicability_mode: str = replay_regime.applicability_mode
    if candidate_only and non_candidate_only:
        print("error: --candidate-only cannot be combined with --non-candidate-only", file=sys.stderr)
        sys.exit(2)
    if limit is not None and limit < 0:
        print("error: --limit must be zero or a positive integer", file=sys.stderr)
        sys.exit(2)
    if fast_limit and (limit is None or limit <= 0):
        print("error: --fast-limit requires a positive --limit", file=sys.stderr)
        sys.exit(2)
    if fast_limit and summary_only:
        print("error: --fast-limit cannot be combined with --summary-only", file=sys.stderr)
        sys.exit(2)
    if evidence_jsonl_arg and not (
        manual_compile_status_filter
        or manual_compile_rule_filter
        or claim_template_status_filter
        or lowering_reason_code_filter
    ):
        print(
            "error: --evidence-jsonl requires --manual-compile-status, "
            "--manual-compile-rule, --claim-template-status, or "
            "--lowering-reason-code",
            file=sys.stderr,
        )
        sys.exit(2)
    filters = _EffectFilters(
        affected_contains=affected_contains,
        affecting_contains=affecting_contains,
        effect_type_contains=effect_type_contains,
        source_pathology=source_pathology_filter,
        lowering_rule=lowering_rule_filter,
        lowering_reason_code=lowering_reason_code_filter,
        blocking_only=blocking_only,
        source_acquisition_rule=source_acquisition_rule_filter,
        manual_compile_status=manual_compile_status_filter,
        manual_compile_rule=manual_compile_rule_filter,
        claim_template_status=claim_template_status_filter,
        applied_only=applied_only,
        structural_only=structural_only,
        candidate_only=candidate_only,
        non_candidate_only=non_candidate_only,
        limit=limit,
        fast_limit=fast_limit,
        applicability_mode=applicability_mode,
    )

    db_path = Path(db_arg) if db_arg else _DEFAULT_DB
    if not db_path.exists():
        print(f"error: archive DB not found at {db_path}", file=sys.stderr)
        sys.exit(1)

    with Farchive(db_path) as archive:
        parse_rejections: list[dict[str, Any]] = []
        effects = load_effects_for_statute_from_archive(
            statute_id,
            archive,
            parse_rejections_out=parse_rejections,
        )
        context = build_uk_effect_summary_context(statute_id, archive=archive)

        def _matches(effect) -> bool:
            if applied_only and not effect.applied:
                return False
            if structural_only and not effect.is_structural:
                return False
            if affected_contains and affected_contains not in effect.affected_provisions.lower():
                return False
            if affecting_contains and affecting_contains not in effect.affecting_provisions.lower():
                return False
            if effect_type_contains and effect_type_contains not in (effect.effect_type or "").lower():
                return False
            return True

        rows = [effect for effect in effects if _matches(effect)]
        rows.sort(key=lambda effect: (effect.effective_date or "9999-99-99", effect.modified, effect.effect_id))
        post_summary_filter = bool(
            source_pathology_filter
            or lowering_rule_filter
            or lowering_reason_code_filter
            or blocking_only
            or source_acquisition_rule_filter
            or manual_compile_status_filter
            or manual_compile_rule_filter
            or claim_template_status_filter
        )
        evidence_jsonl_bounded = bool(
            evidence_jsonl_arg
            and post_summary_filter
            and limit is not None
            and limit > 0
        )
        bounded_match_scan = bool(
            (fast_limit or evidence_jsonl_bounded)
            and post_summary_filter
            and limit is not None
            and limit > 0
        )
        if fast_limit and not post_summary_filter:
            print("error: --fast-limit requires a diagnostic post-summary filter", file=sys.stderr)
            sys.exit(2)
        rows_to_summarize = _effect_rows_to_summarize(
            rows,
            limit=limit,
            candidate_only=candidate_only,
            non_candidate_only=non_candidate_only,
            post_summary_filter=post_summary_filter,
        )
        report_row_list: list[_EffectReportRow] = []
        if bounded_match_scan:
            for effect in rows_to_summarize:
                summary = summarize_uk_effect(
                    effect,
                    archive=archive,
                    context=context,
                    applicability_mode=applicability_mode,
                )
                row = _EffectReportRow(effect=effect, summary=summary)
                if candidate_only and not row.summary.candidate:
                    _clear_context_resolver_lookup_caches(context)
                    continue
                if non_candidate_only and row.summary.candidate:
                    _clear_context_resolver_lookup_caches(context)
                    continue
                if not _effect_row_matches_filters(
                    row,
                    statute_id=statute_id,
                    source_pathology=source_pathology_filter,
                    lowering_rule=lowering_rule_filter,
                    lowering_reason_code=lowering_reason_code_filter,
                    blocking_only=blocking_only,
                    source_acquisition_rule=source_acquisition_rule_filter,
                    manual_compile_status=manual_compile_status_filter,
                    manual_compile_rule=manual_compile_rule_filter,
                    claim_template_status=claim_template_status_filter,
                ):
                    _clear_context_resolver_lookup_caches(context)
                    continue
                report_row_list.append(row)
                if len(report_row_list) >= limit:
                    break
            report_rows = tuple(report_row_list)
        else:
            report_rows = tuple(
                _EffectReportRow(
                    effect=effect,
                    summary=summarize_uk_effect(
                        effect,
                        archive=archive,
                        context=context,
                        applicability_mode=applicability_mode,
                    ),
                )
                for effect in rows_to_summarize
            )
            if candidate_only:
                report_rows = tuple(row for row in report_rows if row.summary.candidate)
            if non_candidate_only:
                report_rows = tuple(row for row in report_rows if not row.summary.candidate)
            if post_summary_filter:
                report_rows = tuple(
                    row
                    for row in report_rows
                    if _effect_row_matches_filters(
                        row,
                        statute_id=statute_id,
                        source_pathology=source_pathology_filter,
                        lowering_rule=lowering_rule_filter,
                        lowering_reason_code=lowering_reason_code_filter,
                        blocking_only=blocking_only,
                        source_acquisition_rule=source_acquisition_rule_filter,
                        manual_compile_status=manual_compile_status_filter,
                        manual_compile_rule=manual_compile_rule_filter,
                        claim_template_status=claim_template_status_filter,
                    )
                )
        matched_effect_count_before_limit = (
            len(report_rows)
            if (
                candidate_only
                or non_candidate_only
                or post_summary_filter
            )
            else len(rows)
        )
        if limit is not None and not bounded_match_scan:
            report_rows = report_rows[:limit]

        evidence_jsonl_path = Path(evidence_jsonl_arg) if evidence_jsonl_arg else None
        evidence_jsonl_count = 0
        if evidence_jsonl_path is not None:
            evidence_jsonl_count = _write_manual_compile_evidence_jsonl(
                evidence_jsonl_path,
                statute_id=statute_id,
                rows=report_rows,
                context=context,
                replay_regime=replay_regime_payload,
            )

        if json_output:
            report = uk_effects_report_jsonable(
                statute_id=statute_id,
                rows=report_rows,
                filters=filters,
                summary_only=summary_only,
                matched_effect_count_before_limit=matched_effect_count_before_limit,
                bounded_match_scan=bounded_match_scan and not fast_limit,
                source=_effect_context_source_jsonable(context),
                parse_rejections=tuple(parse_rejections),
                source_parse_observations=context.source_parse_observations,
            )
            if evidence_jsonl_path is not None:
                report["manual_compile_evidence_jsonl"] = {
                    "path": str(evidence_jsonl_path),
                    "rows": evidence_jsonl_count,
                    "replay_regime": replay_regime_payload,
                }
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return

        print(f"Statute: {statute_id}")
        print(f"Archive: {context.archive_path or '(unknown)'}")
        print(f"Enacted URL: {context.enacted_url or '(unknown)'}")
        print(f"Oracle URL: {context.oracle_url or '(unknown)'}")
        print(
            "Enacted source: "
            f"{context.enacted_source_status} ({context.enacted_source_size} bytes)"
        )
        print(
            "Oracle source:  "
            f"{context.oracle_source_status} ({context.oracle_source_size} bytes)"
        )
        summary_counts = uk_effects_summary_counts(
            report_rows,
            matched_effect_count_before_limit=matched_effect_count_before_limit,
        )
        _print_uk_effects_summary(summary_counts)
        if bounded_match_scan:
            print(
                "Bounded match scan: exact post-summary match count skipped; "
                "summary covers emitted rows only."
            )
        if evidence_jsonl_path is not None:
            print(
                "Manual compile evidence JSONL: "
                f"{evidence_jsonl_path} rows={evidence_jsonl_count}"
            )
        parse_observation_rows = tuple(dict(item) for item in parse_rejections)
        parse_rejection_rows = _blocking_rows(parse_observation_rows)
        if parse_observation_rows:
            print("Effect feed parse/acquisition observations:")
            for rule_id, count in _rule_counts(parse_observation_rows).items():
                print(f"  {rule_id}: {count}")
        if parse_rejection_rows:
            print("Blocking effect feed parse/acquisition rejections:")
            for rule_id, count in _rule_counts(parse_rejection_rows).items():
                print(f"  {rule_id}: {count}")
        source_parse_observation_rows = tuple(dict(item) for item in context.source_parse_observations)
        source_parse_rejection_rows = _blocking_rows(source_parse_observation_rows)
        if source_parse_observation_rows:
            print("Source parse observations:")
            for rule_id, count in _rule_counts(source_parse_observation_rows).items():
                print(f"  {rule_id}: {count}")
        if source_parse_rejection_rows:
            print("Blocking source parse rejections:")
            for rule_id, count in _rule_counts(source_parse_rejection_rows).items():
                print(f"  {rule_id}: {count}")
        if not report_rows or summary_only:
            return
        print()

        for row in report_rows:
            effect = row.effect
            summary = row.summary
            print(effect.effect_id)
            print(f"  type:       {effect.effect_type or '(empty)'}")
            print(f"  affected:   {effect.affected_provisions}")
            print(f"  affecting:  {effect.affecting_act_id} {effect.affecting_provisions}")
            print(f"  effective:  {effect.effective_date or '(none)'}")
            print(
                f"  applied:    {effect.applied}  "
                f"requires-applied: {effect.requires_applied}  "
                f"metadata-only: {bool(getattr(effect, 'metadata_only', False))}"
            )
            print(
                "  replay:     "
                f"mode={summary.applicability_mode}  "
                f"applicable={summary.replay_applicable}  "
                f"structural={effect.is_structural}  "
                f"structural-for-replay={summary.structural_for_replay}"
            )
            print(f"  source:     {summary.source_pathology or '(none)'}  ops={summary.n_ops}")
            print(
                "  manual:    "
                f"{summary.manual_compile_status or '(none)'}  "
                f"{summary.manual_compile_rule_id or '(none)'}"
            )
            if summary.lowering_rejections:
                from lawvm.tools.uk_effect import (
                    blocking_lowering_rejection_rule_counts,
                    lowering_rejection_rule_counts,
                )

                counts = lowering_rejection_rule_counts(list(summary.lowering_rejections))
                count_text = _format_row_rule_counts(counts)
                print(
                    f"  lowering rejections: {len(summary.lowering_rejections)}  "
                    f"{count_text}"
                )
                blocking_counts = blocking_lowering_rejection_rule_counts(
                    summary.lowering_rejections
                )
                if blocking_counts:
                    blocking_count = sum(blocking_counts.values())
                    blocking_text = _format_row_rule_counts(blocking_counts)
                    print(
                        f"  blocking lowering: {blocking_count}  "
                        f"{blocking_text}"
                    )
            source_acquisition_observations = tuple(summary.source_acquisition_rejections)
            source_acquisition_rejections = _blocking_rows(source_acquisition_observations)
            if source_acquisition_observations:
                counts = _rule_counts(source_acquisition_observations)
                count_text = _format_row_rule_counts(counts)
                print(
                    f"  source acquisition observations: "
                    f"{len(source_acquisition_observations)}  "
                    f"{count_text}"
                )
            if source_acquisition_rejections:
                counts = _rule_counts(source_acquisition_rejections)
                count_text = _format_row_rule_counts(counts)
                print(
                    f"  source acquisition rejections: "
                    f"{len(source_acquisition_rejections)}  "
                    f"{count_text}"
                )
            print(f"  compare:    {summary.compare_shape or '(none)'}")
            print(
                f"  candidate:  "
                f"{'yes' if summary.candidate else 'no'}"
            )
            print()
