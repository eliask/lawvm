"""Seed replay-run evidence streams from base-statute witnesses."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Protocol, cast

from lawvm.finland.replay_findings import xml_ingest_observation_finding
from lawvm.finland.replay_pipeline import ReplaySignalBuffers
from lawvm.finland.source_normalize import source_normalization_fact_finding_kind


class _ReplayBaseObservation(Protocol):
    """Typed shape for an elaboration observation carried by a base context."""

    kind: str
    stage: str
    detail: Mapping[str, object] | None


class _ReplaySourceNormalizationFact(Protocol):
    """Typed shape for a source-normalization witness carried by a base context."""

    kind_value: str
    path: tuple[str, ...]
    before: str
    after: str
    basis_value: str
    confidence: float
    explanation: str


@dataclass(frozen=True, slots=True)
class ReplayBaseEvidenceContext:
    """Typed snapshot consumed by the replay base-evidence seeder.

    ``StatuteContext`` is the production owner, while a few historical callers
    still provide a small object-shaped context.  The compatibility conversion
    below is the only place that admits that legacy shape; the seeder itself
    consumes this named carrier and never performs dynamic attribute lookup.
    """

    ingest_metadata: Mapping[str, object] = field(default_factory=dict)
    base_observations: tuple[_ReplayBaseObservation, ...] = ()
    source_normalization_facts: tuple[_ReplaySourceNormalizationFact, ...] = ()


@dataclass(frozen=True, slots=True)
class ReplayBaseEvidenceSeedRequest:
    """Immutable inputs for base evidence signal seeding."""

    parent_id: str
    ctx: object


def _coerce_replay_base_evidence_context(ctx: object) -> ReplayBaseEvidenceContext:
    """Convert the legacy context boundary into the named evidence carrier."""

    raw_ingest_metadata = getattr(ctx, "ingest_metadata", None)
    ingest_metadata: Mapping[str, object]
    if isinstance(raw_ingest_metadata, Mapping):
        ingest_metadata = cast(Mapping[str, object], raw_ingest_metadata)
    else:
        ingest_metadata = {}

    raw_base_observations = getattr(ctx, "base_observations", ()) or ()
    base_observations = tuple(
        cast(Iterable[_ReplayBaseObservation], raw_base_observations)
    )
    raw_source_normalization_facts = (
        getattr(ctx, "source_normalization_facts", ()) or ()
    )
    source_normalization_facts = tuple(
        cast(Iterable[_ReplaySourceNormalizationFact], raw_source_normalization_facts)
    )
    return ReplayBaseEvidenceContext(
        ingest_metadata=ingest_metadata,
        base_observations=base_observations,
        source_normalization_facts=source_normalization_facts,
    )


def _iterable_or_empty(value: object) -> Iterable[object]:
    """Preserve the legacy falsey-as-empty convention at this adapter only."""

    if not value:
        return ()
    return cast(Iterable[object], value)


def seed_replay_base_evidence_signals(
    request: ReplayBaseEvidenceSeedRequest,
    *,
    signals: ReplaySignalBuffers,
) -> None:
    """Append base-statute observations to replay evidence buffers."""
    parent_id = request.parent_id
    ctx = _coerce_replay_base_evidence_context(request.ctx)

    # Project the base statute's witnessed XML->IR ingest observations into the
    # production findings ledger. StatuteContext.from_xml threads an _IngestSink
    # through the real FI parse and folds the witnesses into
    # ingest_metadata["xml_ingest_observations"], but that channel is only read
    # by tests -- so a dropped/positional/repaired source child reached no
    # certificate or findings surface. Append each as a governed
    # SCAN.XML_INGEST_* observation finding so the ingest-boundary event reaches
    # the same ledger (signals.findings -> ReplayResult.findings -> certificate /
    # oracle_check consumers) every other base-statute witness flows through.
    raw_ingest_observations = _iterable_or_empty(
        ctx.ingest_metadata.get("xml_ingest_observations")
    )
    for obs in raw_ingest_observations:
        if not isinstance(obs, Mapping):
            continue
        finding = xml_ingest_observation_finding(
            source_statute=parent_id,
            obs_dict=cast(Mapping[str, object], obs),
        )
        if finding is not None:
            signals.findings.append(finding)

    for base_obs in ctx.base_observations:
        signals.elaboration_observations.append({
            "kind": str(base_obs.kind or ""),
            "stage": str(base_obs.stage or ""),
            "source_statute": parent_id,
            "target_unit_kind": "statute",
            "target_norm": parent_id,
            "target_chapter": "",
            "detail": dict(base_obs.detail or {}),
        })

    for norm_fact in ctx.source_normalization_facts:
        finding_kind = source_normalization_fact_finding_kind(str(norm_fact.kind_value or ""))
        if finding_kind is None:
            continue
        signals.elaboration_observations.append({
            "kind": finding_kind,
            "stage": "source_normalize",
            "source_statute": parent_id,
            "target_unit_kind": "statute",
            "target_norm": parent_id,
            "target_chapter": "",
            "detail": _source_normalization_fact_detail(norm_fact),
        })


def _source_normalization_fact_detail(
    norm_fact: _ReplaySourceNormalizationFact,
) -> dict[str, object]:
    return {
        "path": list(norm_fact.path),
        "before": norm_fact.before,
        "after": norm_fact.after,
        "basis": norm_fact.basis_value,
        "confidence": norm_fact.confidence,
        "explanation": norm_fact.explanation,
    }
