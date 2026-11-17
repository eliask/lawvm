"""Finland compile dossier assembly.

Preferred public APIs:
- ``compile_fi_facade(...)`` / ``compile_fi_facade_from_replay(...)``

The only grafter dependency is ``replay_xml``, imported lazily to avoid a
circular import.
"""

from collections.abc import Mapping
from dataclasses import dataclass
import json
from typing import TYPE_CHECKING, Literal, cast
from collections.abc import Sequence

from lawvm.contracts import to_wire_jsonable
from lawvm.core.ir import LegalOperation as _LegalOperation
from lawvm.core.compile_result import (
    CanonicalBundle,
    CompileFailure,
    SourcePathology,
    StrictProfile,
    CompileVerdict,
    compute_verdict_from_registry,
    _profile_allows,
    strict_fail_reasons_from_finding_ledger,
    _compiled_op_scope_witness,
)
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    merge_unique_effect_lifecycle_events,
    merge_unique_effect_refs,
    merge_unique_effect_relations,
)
from lawvm.replay_adjudication import SourceAdjudication
from lawvm.core.phase_result import Finding
from lawvm.core.observation_registry import get_finding_spec
from lawvm.core.target_scope import NeutralTargetUnitKind, resolve_internal_target_scope
from lawvm.core.temporal import TemporalEvent
from lawvm.finland.op_provenance import (
    ProvenanceBag,
    _as_serialized_provenance,
    serialized_provenance_bag,
)
from lawvm.finland.strict_profile import default_finland_strict_profile
from lawvm.finland.source_adjudication import build_source_adjudication
from lawvm.finland.effect_lifecycle_projection import build_finland_effect_lifecycle
from lawvm.finland.replay_metadata import FiReplayCompileMetadata

if TYPE_CHECKING:
    from lawvm.finland.ops import FailedOp
    from lawvm.finland.statute import ReplayResult

__all__ = [
    "compile_fi_facade",
    "compile_fi_facade_from_replay",
]

_FI_JOHTO_GROUP_PREFIX = "finland-johto:"


class FiStrictReplayProfileBindingError(RuntimeError):
    """Reject a strict dossier whose replay was not run under its profile."""

    code = "FI_STRICT_REPLAY_PROFILE_UNBOUND"

    def __init__(
        self,
        *,
        expected_profile_name: str,
        expected_profile_fingerprint: str,
        supplied_profile_fingerprint: str | None,
    ) -> None:
        self.expected_profile_name = expected_profile_name
        self.expected_profile_fingerprint = expected_profile_fingerprint
        self.supplied_profile_fingerprint = supplied_profile_fingerprint
        super().__init__(
            f"{self.code}: supplied replay records profile "
            f"{supplied_profile_fingerprint!r}, compile declares "
            f"{expected_profile_name}:{expected_profile_fingerprint}"
        )


class FiStrictReplayTemporalBindingError(RuntimeError):
    """Reject a strict dossier whose replay omitted the strict temporal request."""

    code = "FI_STRICT_REPLAY_TEMPORAL_UNBOUND"

    def __init__(self, *, supplied_temporal: bool | None) -> None:
        self.expected_temporal = True
        self.supplied_temporal = supplied_temporal
        super().__init__(
            f"{self.code}: supplied replay records strict_johto_temporal="
            f"{supplied_temporal!r}, compile requires True"
        )


def _replay_strict_profile_fingerprint(
    replay_result: "ReplayResult",
) -> str | None:
    """Read the exact profile binding from a production replay account."""

    from lawvm.finland.statute import FiReplayRunAccount

    account = replay_result.run_account
    if type(account) is not FiReplayRunAccount:
        return None
    return account.strict_assessment.profile_fingerprint


def _replay_strict_johto_temporal(
    replay_result: "ReplayResult",
) -> bool | None:
    """Read the producer-owned temporal request from the replay subject."""

    from lawvm.finland.statute import FiReplayRunAccount

    account = replay_result.run_account
    if type(account) is not FiReplayRunAccount:
        return None
    return account.subject.strict_johto_temporal


def _finding_merge_key(finding: Finding) -> tuple[str, str, str, str, bool, str]:
    """Return the wire-canonical identity used when merging compile findings.

    Findings are frozen at the phase boundary, so their details are normally
    ``FrozenDict`` carriers.  ``repr`` is intentionally not an identity: it
    contains object addresses for those carriers and lets replay metadata and
    extra findings duplicate one another.  Keep the full Core uniqueness
    tuple here, including role/stage/blocking, so only exact semantic producer
    overlap is merged.
    """

    detail = json.dumps(
        to_wire_jsonable(finding.detail),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return (
        str(finding.kind or ""),
        str(finding.role or ""),
        str(finding.stage or ""),
        str(finding.source_statute or ""),
        bool(finding.blocking),
        detail,
    )


def _coerce_replay_compile_metadata(
    replay_meta: FiReplayCompileMetadata | Mapping[str, object],
) -> FiReplayCompileMetadata:
    """Admit the historical map only through the named snapshot adapter."""

    if isinstance(replay_meta, FiReplayCompileMetadata):
        return replay_meta
    if isinstance(replay_meta, Mapping):
        return FiReplayCompileMetadata.from_legacy(replay_meta)
    raise TypeError(
        "compile_fi_facade_from_replay.replay_meta must be "
        "FiReplayCompileMetadata or a legacy mapping"
    )


@dataclass(frozen=True)
class _ReplayCompileArtifacts:
    compiled_ops: tuple[dict[str, object], ...]
    canonical_ops: tuple[_LegalOperation, ...]
    compile_failures: tuple[CompileFailure, ...]
    findings: tuple[Finding, ...]
    source_adjudication: SourceAdjudication | None
    verdict: CompileVerdict | None
    replay_meta: FiReplayCompileMetadata


def _is_temporal_event_lifecycle_projection(event: EffectLifecycleEvent) -> bool:
    return (
        str(event.detail.get("projection") or "") == "temporal_event"
        and str(event.detail.get("temporal_event_id") or "").strip() != ""
    )


def _facade_effect_lifecycle_events(
    product_events: Sequence[EffectLifecycleEvent],
    derived_events: Sequence[EffectLifecycleEvent],
) -> tuple[EffectLifecycleEvent, ...]:
    """Merge lifecycle rows after resolved temporal events supersede stale projections."""

    derived_temporal_projection_ids = {
        event.lifecycle_event_id
        for event in derived_events
        if _is_temporal_event_lifecycle_projection(event)
    }
    product_events_for_merge = tuple(
        event
        for event in product_events
        if not (
            event.lifecycle_event_id in derived_temporal_projection_ids
            and _is_temporal_event_lifecycle_projection(event)
        )
    )
    return merge_unique_effect_lifecycle_events(
        product_events_for_merge,
        derived_events,
        subject="Finland facade effect_lifecycle_events",
    )


@dataclass(frozen=True)
class _CompiledOpTargetScope:
    target_unit_kind: NeutralTargetUnitKind
    target_norm: str
    target_chapter: str
    target_part: str
    target_paragraph: str
    target_item: str
    target_special: str

    @classmethod
    def _from_row(cls, row: dict[str, object]) -> "_CompiledOpTargetScope":
        scope = resolve_internal_target_scope(row)
        target_unit_kind = scope.target_unit_kind
        target_norm = scope.target_norm
        target_chapter = scope.target_chapter
        target_paragraph = str(row.get("target_paragraph") or "")
        target_item = str(row.get("target_item") or "")
        target_special = str(row.get("target_special") or "")

        return cls(
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=str(row.get("target_part") or ""),
            target_paragraph=target_paragraph,
            target_item=target_item,
            target_special=target_special,
        )


@dataclass(frozen=True)
class _ReplayObservationScope:
    target_unit_kind: str
    target_norm: str
    target_chapter: str

    @classmethod
    def _from_row(cls, row: dict[str, object]) -> "_ReplayObservationScope":
        return cls(
            target_unit_kind=str(row.get("target_unit_kind") or ""),
            target_norm=str(row.get("target_norm") or ""),
            target_chapter=str(row.get("target_chapter") or ""),
        )


@dataclass(frozen=True)
class _ReplayElaborationObservation:
    kind: str
    stage: str
    source_statute: str
    scope: _ReplayObservationScope
    detail: dict[str, object]

    @classmethod
    def _from_row(cls, row: dict[str, object]) -> "_ReplayElaborationObservation":
        return cls(
            kind=str(row.get("kind") or ""),
            stage=str(row.get("stage") or ""),
            source_statute=str(row.get("source_statute") or ""),
            scope=_ReplayObservationScope._from_row(row),
            detail=cast(dict[str, object], row.get("detail")) if isinstance(row.get("detail"), dict) else {},
        )

    @property
    def reasons(self) -> list[object]:
        raw_reasons = self.detail.get("reasons")
        if isinstance(raw_reasons, list):
            return cast(list[object], raw_reasons)
        return []

    @property
    def payload_completeness_kind(self) -> str:
        return str(self.detail.get("payload_completeness_kind") or "")

    @property
    def tail_policy(self) -> str:
        return str(self.detail.get("tail_policy") or "")


@dataclass(frozen=True)
class _ReplaySparsePayloadLeftover:
    source_statute: str
    scope: _ReplayObservationScope
    unassigned_slots: tuple[str, ...]

    @classmethod
    def _from_row(cls, row: dict[str, object]) -> "_ReplaySparsePayloadLeftover":
        raw_slots = row.get("unassigned_slots")
        return cls(
            source_statute=str(row.get("source_statute") or ""),
            scope=_ReplayObservationScope._from_row(row),
            unassigned_slots=tuple(
                str(slot or "") for slot in (raw_slots if isinstance(raw_slots, list) else []) if str(slot or "")
            ),
        )


@dataclass(frozen=True)
class _ReplaySparseSlotBinding:
    source_statute: str
    scope: _ReplayObservationScope
    op_description: str
    op_type: str
    target_paragraph: object
    target_item: str
    target_special: str
    payload_slot_index: int
    payload_slot_label: str

    @classmethod
    def _from_row(cls, row: dict[str, object]) -> "_ReplaySparseSlotBinding":
        slot_raw = row.get("payload_slot_index")
        return cls(
            source_statute=str(row.get("source_statute") or ""),
            scope=_ReplayObservationScope._from_row(row),
            op_description=str(row.get("op_description") or ""),
            op_type=str(row.get("op_type") or ""),
            target_paragraph=row.get("target_paragraph"),
            target_item=str(row.get("target_item") or ""),
            target_special=str(row.get("target_special") or ""),
            payload_slot_index=int(slot_raw) if isinstance(slot_raw, int) else 0,
            payload_slot_label=str(row.get("payload_slot_label") or ""),
        )


def _failed_op_to_compile_failure(f: "FailedOp") -> CompileFailure:
    return CompileFailure.from_scope(
        source_statute=f.amendment_id,
        description=f.description,
        reason=f.reason,
        target_section=f.target_section,
        target_chapter=f.target_chapter or "",
        target_unit_kind=f.target_unit_kind or "",
        reason_code=f.reason_code,
    )


def _maybe_with_target_unit_kind(
    detail: dict[str, object],
    target_unit_kind: NeutralTargetUnitKind | str | object,
) -> dict[str, object]:
    if target_unit_kind:
        detail["target_unit_kind"] = str(target_unit_kind)
    return detail


def _detail_with_target_scope(
    detail: dict[str, object],
    *,
    target_unit_kind: NeutralTargetUnitKind | str | object,
) -> dict[str, object]:
    return _maybe_with_target_unit_kind(detail, target_unit_kind)


def _detail_with_internal_replay_scope(
    detail: dict[str, object],
    *,
    scope: _ReplayObservationScope,
) -> dict[str, object]:
    return _detail_with_target_scope(
        detail,
        target_unit_kind=scope.target_unit_kind,
    )


def _effective_source_adjudication(
    *,
    parent_id: str,
    replay_mode: Literal["official_consolidation", "legal_pit"],
    replay_result: "ReplayResult",
    replay_meta: FiReplayCompileMetadata,
) -> SourceAdjudication | None:
    source_adjudication = replay_result.source_adjudication
    if source_adjudication is not None:
        return source_adjudication

    lineage = replay_meta.lineage
    cutoff_date = replay_meta.cutoff_date
    oracle_version_amendment_id = replay_meta.oracle_version_amendment_id
    oracle_suspect = replay_meta.oracle_suspect
    html_noncommensurable_reason = replay_meta.html_noncommensurable_reason
    if not any(
        (
            cutoff_date,
            oracle_version_amendment_id,
            oracle_suspect,
            html_noncommensurable_reason,
            lineage,
        )
    ):
        return None
    return build_source_adjudication(
        parent_id,
        replay_mode,
        cutoff_date=cutoff_date,
        oracle_version_amendment_id=oracle_version_amendment_id,
        oracle_suspect=oracle_suspect,
        html_noncommensurable_reason=html_noncommensurable_reason,
        lineage=lineage,
    )


def _finding_from_compile_signal(
    *,
    kind: str,
    message: str,
    source_statute: str = "",
    detail: dict[str, object] | None = None,
    op_id: str = "",
) -> Finding | None:
    resolved_detail: dict[str, object] = dict(detail or {})
    resolved_detail.setdefault("message", str(message))
    if op_id:
        resolved_detail.setdefault("op_id", str(op_id))
    if source_statute:
        resolved_detail.setdefault("source_statute", str(source_statute))

    resolved_kind = str(kind or "").strip()
    resolved_source_statute = str(source_statute or "")
    if not resolved_kind:
        return None

    spec = get_finding_spec(resolved_kind)
    if spec is None:
        return Finding(
            kind=resolved_kind,
            role="observation",
            stage="compile",
            detail=resolved_detail,
            source_statute=resolved_source_statute,
            blocking=False,
        )

    if spec.role == "observation":
        return Finding(
            kind=resolved_kind,
            role="observation",
            stage=spec.phase,
            detail=resolved_detail,
            source_statute=resolved_source_statute,
            blocking=False,
        )
    if spec.role == "barrier":
        return Finding(
            kind="RUNTIME.VIOLATION",
            role="violation",
            stage=spec.phase,
            detail={
                **resolved_detail,
                "barrier_code": resolved_kind,
            },
            source_statute=resolved_source_statute,
            blocking=True,
        )
    return Finding(
        kind=resolved_kind,
        role="obligation",
        stage=spec.phase,
        detail=resolved_detail,
        source_statute=resolved_source_statute,
        blocking=spec.default_enforcement in ("strict_fail", "hard_fail"),
    )


def _compile_findings(
    *,
    compiled_ops: list[dict[str, object]],
    canonical_ops: list[_LegalOperation],
    replay_meta: FiReplayCompileMetadata,
    source_adjudication: SourceAdjudication | None = None,
    existing_findings: Sequence[Finding] = (),
) -> tuple[Finding, ...]:
    findings: list[Finding] = []
    seen: set[tuple[str, str, str, str, bool, str]] = set()
    existing_scope_finding_keys: set[tuple[str, str, str, str, str]] = set()

    for finding in existing_findings:
        kind = str(finding.kind or "")
        if kind not in {
            "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION",
            "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED",
            "LOWER.EXPLICIT_SCOPE_REWRITE_REQUIRED",
        }:
            continue
        detail = finding.detail
        existing_scope_finding_keys.add(
            (
                kind,
                str(finding.source_statute or ""),
                str(detail.get("target_unit_kind") or ""),
                str(detail.get("target_norm") or ""),
                str(detail.get("target_chapter") or ""),
            )
        )

    def _record_finding(
        *,
        kind: str,
        message: str,
        source_statute: str = "",
        detail: dict[str, object] | None = None,
        op_id: str = "",
    ) -> None:
        finding = _finding_from_compile_signal(
            kind=kind,
            message=message,
            source_statute=source_statute,
            detail=detail,
            op_id=op_id,
        )
        if finding is None:
            return
        key = _finding_merge_key(finding)
        if key in seen:
            return
        seen.add(key)
        findings.append(finding)

    for op in canonical_ops:
        if op.source and op.source.corrected_by:
            _record_finding(
                kind="APPLY.SOURCE_CORRECTED_BY_PATCH",
                message="A corrigendum patch influenced compilation.",
                source_statute=op.source.statute_id,
                op_id=op.op_id,
                detail={"corrected_by": op.source.corrected_by},
            )

    target_guessing_hint_to_kind = {
        "normalize_item_like_target": "PARSE.TARGET_GUESSING",
    }
    seen_hints: set[tuple[str, str, NeutralTargetUnitKind | str | object, str, str]] = set()
    for row in compiled_ops:
        source_statute = str(row.get("source_statute") or "")
        target_scope = _CompiledOpTargetScope._from_row(row)
        target_guessing_tags = serialized_provenance_bag(
            _as_serialized_provenance(row.get("provenance")),
            ProvenanceBag.TARGET_GUESSING,
        )
        if target_guessing_tags:
            for tag in (str(part).strip() for part in target_guessing_tags if str(part).strip()):
                kind = target_guessing_hint_to_kind.get(tag)
                if kind is None:
                    continue
                key = (kind, tag, target_scope.target_unit_kind, target_scope.target_norm, target_scope.target_chapter)
                if key in seen_hints:
                    continue
                _record_finding(
                    kind=kind,
                    message="Compilation required typed target-guessing provenance.",
                    source_statute=source_statute,
                    detail=_detail_with_target_scope(
                        {
                            "tag": tag,
                            "target_norm": target_scope.target_norm,
                            "target_chapter": target_scope.target_chapter,
                        },
                        target_unit_kind=target_scope.target_unit_kind,
                    ),
                )
                seen_hints.add(key)

        witness = _compiled_op_scope_witness(row)
        if witness is not None:
            existing_scope_key = (
                witness.kind,
                source_statute,
                str(target_scope.target_unit_kind or ""),
                target_scope.target_norm,
                target_scope.target_chapter,
            )
            if existing_scope_key in existing_scope_finding_keys:
                continue
            key = (witness.kind, witness.tag, target_scope.target_unit_kind, target_scope.target_norm, target_scope.target_chapter)
            if key not in seen_hints:
                if witness.kind == "LOWER.CONTEXT_DEPENDENT_ANCHOR_RESOLUTION":
                    message = "Compilation required context-dependent anchor resolution."
                elif witness.kind == "LOWER.EXPLICIT_CHUNK_SCOPE_REQUIRED":
                    message = "Compilation required explicit source-chunk scope carry."
                else:
                    message = "Compilation rewrote explicit source scope using live-tree fallback."
                detail: dict[str, object] = {
                    "tag": witness.tag,
                    "target_norm": target_scope.target_norm,
                    "target_chapter": target_scope.target_chapter,
                    "scope_source": witness.source,
                    "scope_confidence": witness.confidence,
                }
                if witness.used_legacy_tag_fallback:
                    detail["scope_transport_mode"] = "legacy_scope_tag_fallback"
                _record_finding(
                    kind=witness.kind,
                    message=message,
                    source_statute=source_statute,
                    detail=_detail_with_target_scope(
                        detail,
                        target_unit_kind=target_scope.target_unit_kind,
                    ),
                )
                seen_hints.add(key)

    oracle_suspect = (
        str(source_adjudication.oracle_suspect or "")
        if source_adjudication is not None
        else replay_meta.oracle_suspect
    )
    if oracle_suspect:
        _record_finding(
            kind="APPLY.SOURCE_INCOMPLETE",
            message="Oracle/source lineage appears incomplete or suspect.",
            detail={"oracle_suspect": oracle_suspect},
        )

    for _p in replay_meta.source_pathologies:
        p = dict(_p)
        if "target_kind" in p:
            p.pop("target_kind", None)
        pathology = SourcePathology.from_internal_detail(
            source_statute=str(p.get("source_statute") or ""),
            detail=p,
        )
        scope = _ReplayObservationScope(
            target_unit_kind=pathology.target_unit_kind,
            target_norm="",
            target_chapter="",
        )
        _record_finding(
            kind="APPLY.SOURCE_PATHOLOGY_DETECTED",
            message=pathology.message or "Replay encountered a source pathology.",
            source_statute=pathology.source_statute,
            detail=_detail_with_internal_replay_scope(
                {
                    "code": pathology.code,
                    "target_label": pathology.target_label,
                    "detail": dict(pathology.detail),
                },
                scope=scope,
            ),
        )

    seen_elaboration: set[tuple[str, str, str, str, str, str]] = set()
    seen_payload_completeness: set[tuple[str, str, str, str, str, str]] = set()
    for _obs in replay_meta.elaboration_observations:
        obs = _ReplayElaborationObservation._from_row(_obs)
        obs_kind = obs.kind
        stage = obs.stage
        source_statute = obs.source_statute
        scope = obs.scope
        key = (
            obs_kind,
            stage,
            source_statute,
            scope.target_unit_kind,
            scope.target_norm,
            scope.target_chapter,
        )
        detail = dict(obs.detail)
        reasons = obs.reasons
        if obs_kind == "ELAB.PAYLOAD_COMPLETENESS" and key not in seen_payload_completeness:
            _record_finding(
                kind="ELAB.PAYLOAD_COMPLETENESS",
                message="Payload completeness witness emitted before apply.",
                source_statute=source_statute,
                detail=_detail_with_internal_replay_scope(
                    {
                        "stage": stage,
                        "target_norm": scope.target_norm,
                        "target_chapter": scope.target_chapter,
                        "payload_completeness_kind": obs.payload_completeness_kind,
                        "reasons": list(reasons),
                        "tail_policy": obs.tail_policy,
                        "detail": detail,
                    },
                    scope=scope,
                ),
            )
            seen_payload_completeness.add(key)
            # Payload completeness is now a first-class adjudication; do
            # not also duplicate it through the generic frontend wrapper.
            continue
        if key in seen_elaboration:
            continue
        if not obs_kind:
            continue
        _record_finding(
            kind=obs_kind,
            message=f"Frontend elaboration recorded observation: {obs_kind or 'unknown'}",
            source_statute=source_statute,
            detail=_detail_with_internal_replay_scope(
                {
                    "stage": stage,
                    "observation_kind": obs_kind,
                    "target_norm": scope.target_norm,
                    "target_chapter": scope.target_chapter,
                    "detail": detail,
                },
                scope=scope,
            ),
        )
        seen_elaboration.add(key)

    seen_sparse_leftovers: set[tuple[str, str, str, str, tuple[str, ...]]] = set()
    for _lo in replay_meta.sparse_leftovers:
        leftover = _ReplaySparsePayloadLeftover._from_row(_lo)
        source_statute = leftover.source_statute
        scope = leftover.scope
        slots = leftover.unassigned_slots
        key = (source_statute, scope.target_unit_kind, scope.target_norm, scope.target_chapter, slots)
        if key in seen_sparse_leftovers:
            continue
        _record_finding(
            kind="ELAB.SPARSE_PAYLOAD_LEFTOVER",
            message="Frontend elaboration preserved unassigned sparse payload slots.",
            source_statute=source_statute,
            detail=_detail_with_internal_replay_scope(
                {
                    "target_norm": scope.target_norm,
                    "target_chapter": scope.target_chapter,
                    "unassigned_slots": list(slots),
                },
                scope=scope,
            ),
        )
        seen_sparse_leftovers.add(key)

    seen_sparse_bindings: set[tuple[str, str, str, str, str, int, str]] = set()
    for _bi in replay_meta.sparse_slot_bindings:
        binding = _ReplaySparseSlotBinding._from_row(_bi)
        source_statute = binding.source_statute
        scope = binding.scope
        op_description = binding.op_description
        slot_index = binding.payload_slot_index
        slot_label = binding.payload_slot_label
        key = (
            source_statute,
            scope.target_unit_kind,
            scope.target_norm,
            scope.target_chapter,
            op_description,
            slot_index,
            slot_label,
        )
        if key in seen_sparse_bindings:
            continue
        _record_finding(
            kind="ELAB.SPARSE_SLOT_BINDING",
            message="Frontend elaboration recorded sparse slot ownership.",
            source_statute=source_statute,
            detail=_detail_with_internal_replay_scope(
                {
                    "target_norm": scope.target_norm,
                    "target_chapter": scope.target_chapter,
                    "op_description": op_description,
                    "op_type": binding.op_type,
                    "target_paragraph": binding.target_paragraph,
                    "target_item": binding.target_item,
                    "target_special": binding.target_special,
                    "payload_slot_index": slot_index,
                    "payload_slot_label": slot_label,
                },
                scope=scope,
            ),
        )
        seen_sparse_bindings.add(key)

    return tuple(findings)


def _collect_fi_temporal_coverage_findings(
    *,
    canonical_ops: Sequence[_LegalOperation],
    temporal_events: Sequence[TemporalEvent],
    source_statute: str,
    compile_mode: Literal["strict", "quirks"],
) -> tuple[Finding, ...]:
    structural_groups: set[str] = {
        str(op.group_id)
        for op in canonical_ops
        if str(op.group_id or "").startswith(_FI_JOHTO_GROUP_PREFIX)
    }
    temporal_groups: set[str] = set()
    for event in temporal_events:
        event_group_id = event.group_id
        if isinstance(event_group_id, str) and event_group_id.strip():
            temporal_groups.add(event_group_id.strip())
    missing_groups = tuple(sorted(structural_groups - temporal_groups))

    if not missing_groups:
        return ()

    if compile_mode == "strict":
        raise RuntimeError(
            "Finland temporal-coverage migration check failed: missing temporal events for finland-johto groups="
            f"{', '.join(missing_groups)} in {source_statute}"
        )

    finding = _finding_from_compile_signal(
        kind="TIME.TRIGGER_COVERAGE_INCOMPLETE",
        message=(
            "Temporal authority is missing for one or more Finland johto-grouped structural operations "
            "and will remain a migration fallback for this compile path."
        ),
        source_statute=source_statute,
        detail={
            "coverage_prefix": _FI_JOHTO_GROUP_PREFIX,
            "missing_group_ids": list(missing_groups),
            "structural_group_count": len(structural_groups),
            "temporal_group_count": len(temporal_groups),
        },
    )
    if finding is None:
        return ()
    return (finding,)


def _compile_artifacts_from_replay(
    *,
    parent_id: str,
    replay_result: "ReplayResult",
    replay_mode: Literal["official_consolidation", "legal_pit"] = "legal_pit",
    compile_mode: Literal["strict", "quirks"] = "strict",
    strict_profile: StrictProfile | None = None,
    compiled_ops: list[dict[str, object]] | None = None,
    replay_meta: FiReplayCompileMetadata | None = None,
    canonical_ops: Sequence[_LegalOperation] | None = None,
    failed_ops: "Sequence[FailedOp] | None" = None,
    extra_findings: Sequence[Finding] | None = None,
) -> _ReplayCompileArtifacts:
    """Derive Finland compile dossier artifacts from replay-owned state."""
    profile = strict_profile or default_finland_strict_profile()
    compiled_ops = list(compiled_ops or [])
    replay_meta = replay_meta or FiReplayCompileMetadata.empty()
    canonical_ops = list(canonical_ops or [])
    failed_ops = list(failed_ops or [])
    source_adjudication = _effective_source_adjudication(
        parent_id=parent_id,
        replay_mode=replay_mode,
        replay_result=replay_result,
        replay_meta=replay_meta,
    )
    if extra_findings is None:
        extra_findings = tuple(replay_result.findings)
    extra_findings = list(extra_findings)

    compile_failures = [_failed_op_to_compile_failure(f) for f in failed_ops]

    findings = list(_compile_findings(
        compiled_ops=compiled_ops,
        canonical_ops=canonical_ops,
        replay_meta=replay_meta,
        source_adjudication=source_adjudication,
        existing_findings=tuple(extra_findings),
    ))
    seen_findings: set[tuple[str, str, str, str, bool, str]] = {
        _finding_merge_key(finding) for finding in findings
    }
    for finding in extra_findings:
        key = _finding_merge_key(finding)
        if key in seen_findings:
            continue
        seen_findings.add(key)
        findings.append(finding)
    findings_tuple = tuple(findings)
    temporal_coverage_findings = _collect_fi_temporal_coverage_findings(
        canonical_ops=canonical_ops,
        temporal_events=replay_result.temporal_events,
        source_statute=parent_id,
        compile_mode=compile_mode,
    )
    findings_tuple = tuple((*findings_tuple, *temporal_coverage_findings))

    registry_codes_from_runtime_violations: set[str] = set()
    for finding in findings_tuple:
        if str(finding.kind or "") != "RUNTIME.VIOLATION":
            continue
        barrier_code = str(finding.detail.get("barrier_code") or "").strip()
        if not barrier_code:
            continue
        barrier_spec = get_finding_spec(barrier_code)
        if barrier_spec is not None and barrier_spec.role in ("barrier", "violation", "obligation"):
            registry_codes_from_runtime_violations.add(barrier_code)

    strict_fail_reasons = strict_fail_reasons_from_finding_ledger(
        profile,
        compiled_ops=compiled_ops,
        canonical_ops=canonical_ops,
        failures=compile_failures,
        findings=tuple(findings_tuple),
        effect_lifecycle_events=tuple(replay_result.products.effect_lifecycle_events),
    )
    if registry_codes_from_runtime_violations:
        gated_barrier_codes = {
            code for code in registry_codes_from_runtime_violations if not _profile_allows(profile, code)
        }
        if gated_barrier_codes:
            strict_fail_reasons = sorted(set(strict_fail_reasons).union(gated_barrier_codes))
    verdict = compute_verdict_from_registry(
        profile,
        strict_fail_reasons,
        has_internal_failure=any(
            (
                str(finding.kind or "") in (
                    "APPLY.TREE_INVARIANT_VIOLATION",
                    "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION",
                )
            )
            or (
                finding.kind == "RUNTIME.VIOLATION"
                and str(finding.detail.get("barrier_code") or "") in (
                    "APPLY.TREE_INVARIANT_VIOLATION",
                    "APPLY.REPLAY_PRODUCT_INVARIANT_VIOLATION",
                )
            )
            for finding in findings_tuple
        ),
    )

    return _ReplayCompileArtifacts(
        compiled_ops=tuple(compiled_ops),
        canonical_ops=tuple(canonical_ops),
        compile_failures=tuple(compile_failures),
        findings=findings_tuple,
        source_adjudication=source_adjudication,
        verdict=verdict,
        replay_meta=replay_meta,
    )

def compile_fi_facade_from_replay(
    *,
    parent_id: str,
    replay_result: "ReplayResult",
    replay_mode: Literal["official_consolidation", "legal_pit"],
    compile_mode: Literal["strict", "quirks"] = "strict",
    strict_profile: StrictProfile | None = None,
    compiled_ops: list[dict[str, object]],
    replay_meta: FiReplayCompileMetadata | Mapping[str, object],
    canonical_ops: list[_LegalOperation],
    failed_ops: "list[FailedOp]",
    extra_findings: list[Finding] | None = None,
):
    """Build Finland's native CompileDossier from an already-executed replay."""
    from lawvm.core.compile_facade import CompileDossier
    from lawvm.core.phase_result import PhaseBuilder
    from lawvm.finland.statute import _strict_profile_fingerprint

    profile = strict_profile or default_finland_strict_profile()
    if compile_mode == "strict":
        supplied_profile_fingerprint = _replay_strict_profile_fingerprint(replay_result)
        expected_profile_fingerprint = _strict_profile_fingerprint(profile)
        if supplied_profile_fingerprint != expected_profile_fingerprint:
            raise FiStrictReplayProfileBindingError(
                expected_profile_name=profile.name,
                expected_profile_fingerprint=expected_profile_fingerprint,
                supplied_profile_fingerprint=supplied_profile_fingerprint,
            )
        supplied_temporal = _replay_strict_johto_temporal(replay_result)
        if supplied_temporal is not True:
            raise FiStrictReplayTemporalBindingError(
                supplied_temporal=supplied_temporal,
            )

    if (
        replay_result.products.timelines is None
        or replay_result.products.materialization_stage is None
    ):
        raise RuntimeError(
            "FI_FACADE_REQUIRES_VALIDATED_TIMELINE_PRODUCTS: "
            "compile_fi_facade_from_replay cannot promote lightweight/fold-only "
            "ReplayProducts into the executable canonical bundle; rebuild the "
            "replay with build_full_products=True so timeline selectors and the "
            "materialization stage are validated and accounted"
        )

    replay_meta_snapshot = _coerce_replay_compile_metadata(replay_meta)
    artifacts = _compile_artifacts_from_replay(
        parent_id=parent_id,
        replay_result=replay_result,
        replay_mode=replay_mode,
        compile_mode=compile_mode,
        strict_profile=profile,
        compiled_ops=compiled_ops,
        replay_meta=replay_meta_snapshot,
        canonical_ops=canonical_ops,
        failed_ops=failed_ops,
        extra_findings=extra_findings,
    )

    builder = PhaseBuilder()
    artifact_findings = tuple(artifacts.findings)
    builder.add_findings(artifact_findings)
    resolved_temporal_events = tuple(replay_result.temporal_events)
    lifecycle_projection = build_finland_effect_lifecycle(
        target_statute=parent_id,
        canonical_ops=tuple(canonical_ops),
        temporal_events=resolved_temporal_events,
        known_source_effects=replay_result.products.source_effects,
    )
    derived_source_effects = lifecycle_projection.source_effects
    derived_effect_relations = lifecycle_projection.relations
    derived_effect_lifecycle_events = lifecycle_projection.lifecycle_events
    source_effects = merge_unique_effect_refs(
        replay_result.products.source_effects,
        derived_source_effects,
        subject="Finland facade source_effects",
    )
    effect_relations = merge_unique_effect_relations(
        replay_result.products.effect_relations,
        derived_effect_relations,
        subject="Finland facade effect_relations",
    )
    effect_lifecycle_events = _facade_effect_lifecycle_events(
        replay_result.products.effect_lifecycle_events,
        derived_effect_lifecycle_events,
    )
    bundle = CanonicalBundle(
        target_statute=parent_id,
        structural_ops=tuple(canonical_ops),
        temporal_events=resolved_temporal_events,
        migration_events=tuple(replay_result.migration_events),
        source_effects=source_effects,
        effect_relations=effect_relations,
        effect_lifecycle_events=effect_lifecycle_events,
    )
    pr = builder.finish(bundle)
    facade = CompileDossier.from_phase_result(
        pr,
        replay_mode=replay_mode,
        strict_profile_name=profile.name,
        verdict=artifacts.verdict,
    )
    if replay_result.run_account is not None and artifacts.verdict is not None:
        replay_result.run_account = replay_result.run_account.with_strict_verdict(
            profile=profile,
            verdict=artifacts.verdict,
        )
    replay_result.compile_dossier = facade
    return facade


def compile_fi_facade(
    parent_id: str,
    *,
    replay_mode: Literal["official_consolidation", "legal_pit"] = "legal_pit",
    compile_mode: Literal["strict", "quirks"] = "strict",
    strict_profile: StrictProfile | None = None,
):
    """Compile one Finnish statute into the newer CompileDossier surface.

    This is the native Finland top-level compile path. It reuses the replay
    execution directly and returns the shared `CompileDossier` without
    reconstructing a second Finland-specific dossier carrier.

    ``compile_mode="strict"`` binds the strict profile (the supplied one, or
    ``default_finland_strict_profile()``) before replay, so the strict apply
    refusals run on the replay the dossier is labelled with; the dossier is
    evaluated against that same profile.  ``"quirks"`` replays without one.
    """
    from lawvm.finland.replay_entrypoint import replay_xml
    from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, call_replay_xml

    replay_strict_profile = (
        (strict_profile or default_finland_strict_profile())
        if compile_mode == "strict"
        else None
    )

    compiled_ops: list[dict[str, object]] = []
    replay_meta_sink: dict[str, object] = {}
    canonical_ops: list[_LegalOperation] = []
    failed_ops_list: "list[FailedOp]" = []
    master = call_replay_xml(
        replay_xml,
        request=ReplayXmlRequest(
            parent_id=parent_id,
            mode=replay_mode,
            strict_johto_temporal=(compile_mode == "strict"),
            strict_profile=replay_strict_profile,
        ),
        sinks=ReplayXmlSinks(
            compiled_ops_out=compiled_ops,
            replay_meta_out=replay_meta_sink,
            lo_ops_out=canonical_ops,
            failed_ops_out=failed_ops_list,
        ),
    )

    return compile_fi_facade_from_replay(
        parent_id=parent_id,
        replay_result=master,
        replay_mode=replay_mode,
        compile_mode=compile_mode,
        strict_profile=replay_strict_profile or strict_profile,
        compiled_ops=compiled_ops,
        replay_meta=FiReplayCompileMetadata.from_legacy(replay_meta_sink),
        canonical_ops=canonical_ops,
        failed_ops=failed_ops_list,
    )
