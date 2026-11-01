"""Compile dossier + compiler service — split compile result read model.

``CompileDossier`` is an immutable internal/tool read-model aggregate over the
transitional semantic bundle and finding ledger. ``CompilerService`` owns
compile / materialize / query methods that run against a dossier. The former
mixed façade that stored both result state and service methods is deleted —
there is no convenience alias retaining both.

Planes aggregated by the dossier:

  Semantic plane  → bundle (CanonicalBundle)
  Epistemic plane → finding_ledger (Finding)
  Projection plane → optional verdict when already computed

Design rules
------------
* CompileDossier must aggregate the semantic and epistemic planes; it must NOT
  replace them. All primary payloads stay typed and queryable.
* Strictness is DERIVED from findings — not stored as a separate flag or
  reason list.
* No recovered_ops split.  Recovery provenance lives in observations/trace.
* No adjudications list.  Adjudications are a presentation concern; the primary
  surface is the finding ledger, with wrapper views projected from the ledger.
* replay_mode and strict_profile_name are unvalidated display/context metadata
  for traceability (frontends own vocabulary; core does not treat them as
  sealed policy identities).
* Absent ``PhaseResult.output`` is ``VALUE_UNAVAILABLE`` / ``blocked``, never an
  empty successful complete dossier. Dossier identity differs for unavailable
  vs a legitimately empty available value.

Relation to existing types
--------------------------
PhaseResult     — internal stage boundary contract (unchanged)
CompileDossier  — this module — rebuildable tool projection over PhaseResult(s)
CompilerService — dossier-bound compile / materialize / query methods

API tier
--------
Internal/tool compile-result projection. Not a sealed public dossier or
reliance certificate; prefer typed account/certificate owners for outward
claims. Reporting consumers may use this module over ``compile_result`` for
top-level tool products only.
"""

from dataclasses import dataclass
from datetime import datetime
import json
from typing import Literal, final
from collections.abc import Callable, Mapping

from lawvm.contracts import TransportEnvelope, ProcessingStatus, to_wire_jsonable, WireValue
from lawvm.core.branch_authority import BranchContext, DEFAULT_ENACTED_CONTEXT
from lawvm.core.compile_metadata import CompileMetadata, build_compile_metadata
from lawvm.core.compile_result import (
    CanonicalBundle,
    CompileVerdict,
    StrictProfile,
    strict_fail_reasons_from_findings_and_verdict,
)
from lawvm.core.effect_lifecycle import effect_graph_wire
from lawvm.core.evidence_policy import EvidencePolicyRegistry
from lawvm.core.ir import IRStatute, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.provenance_graph import ProvenanceGraph
from lawvm.core.timeline import (
    compile_timelines_ex as _compile_timelines_ex,
    materialize_compiled_pit_ex as _materialize_compiled_pit_ex,
)
from lawvm.core.timeline_results import (
    MaterializationResult,
    TimelineCheckedTransitionHistoryInputAccount,
    TimelineCompilationResult,
    timeline_issues_to_findings,
)
from lawvm.contracts import WireEncodingError
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

CompileValueAvailability = Literal["available", "unavailable"]

COMPILE_VALUE_UNAVAILABLE_KIND = "COMPILE.VALUE_UNAVAILABLE"
COMPILE_VALUE_UNAVAILABLE_BLOCKER = "COMPILE.VALUE_UNAVAILABLE"
COMPILE_DOSSIER_IDENTITY_DOMAIN = "lawvm.compile_dossier.identity.v2"
COMPILE_DOSSIER_WIRE_SCHEMA = "lawvm.compile_dossier"


def _finding_detail_canonical(detail: Mapping[str, JsonValue]) -> str:
    """Exact wire-stable detail codec for ordering/uniqueness (never ``repr``)."""

    try:
        wire_detail = {str(k): to_wire_jsonable(v) for k, v in sorted(detail.items())}
    except (WireEncodingError, TypeError, ValueError) as exc:
        raise ValueError(
            "CompileDossier finding detail must be wire-encodable for canonical "
            f"ordering/uniqueness: {exc}"
        ) from exc
    return json.dumps(
        wire_detail,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def _finding_sort_key(finding: Finding) -> tuple[str | bool, ...]:
    """Canonical ordering key for persisted/projected findings."""
    return (
        finding.role,
        finding.kind,
        finding.stage,
        finding.source_statute,
        bool(finding.blocking),
        _finding_detail_canonical(finding.detail),
    )


def _distinct(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value for value in values if value))


def _effect_detail_wire(detail: Mapping[str, JsonValue]) -> WireValue:
    return to_wire_jsonable(dict(detail))


def _absent_output_unavailable_finding() -> Finding:
    return Finding(
        kind=COMPILE_VALUE_UNAVAILABLE_KIND,
        role="obligation",
        stage="compile_facade",
        detail={
            "reason_code": "compiler_output_absent",
            "message": (
                "PhaseResult.output is None; absent compiler output is "
                "VALUE_UNAVAILABLE / BLOCKED, never an empty successful "
                "CanonicalBundle"
            ),
        },
        blocking=True,
    )


@final
class CompileValueUnavailable(Exception):
    """The dossier has no executable programme.

    CompilerService raises this before timeline execution. Findings accompany
    the refusal; they are not a materialization of the placeholder bundle.
    ``bundle`` on an unavailable dossier remains phase residue, not this
    programme.
    """

    reason: str
    findings: tuple[Finding, ...]

    def __init__(self, findings: tuple[Finding, ...]) -> None:
        if type(findings) is not tuple or any(type(finding) is not Finding for finding in findings):
            raise TypeError("CompileValueUnavailable.findings must be a tuple of Finding")
        if not any(
            finding.kind == COMPILE_VALUE_UNAVAILABLE_KIND and finding.blocking
            for finding in findings
        ):
            raise ValueError(
                "CompileValueUnavailable requires a blocking "
                f"{COMPILE_VALUE_UNAVAILABLE_KIND!r} finding"
            )
        self.reason = COMPILE_VALUE_UNAVAILABLE_KIND
        self.findings = findings
        super().__init__(COMPILE_VALUE_UNAVAILABLE_KIND)


# ---------------------------------------------------------------------------
# CompileDossier — immutable result only
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompileDossier:
    """Immutable tool read-model of a completed compilation.

    Tools and tests may consume this rather than reaching into raw PhaseResult
    internals. It is not a sealed public dossier or reliance certificate.
    Compile / materialize / lineage queries live on ``CompilerService``.

    Fields
    ------
        bundle
        The compiled semantic bundle carried by this projection. Structural
        operations live in ``bundle.structural_ops``; temporal events live in
        ``bundle.temporal_events``; migration events live in
        ``bundle.migration_events``.

    finding_ledger
        Stored internal runtime findings. Wrapper-style ``observations`` and
        ``obligations`` are projected by shared read-model helpers over this
        ledger, not stored as parallel authority rails.

    verdict
        Optional strict verdict when the caller has already computed one. If
        present, it is the dossier's current strictness summary projection —
        not an independent authority mint.

    replay_mode
        Unvalidated display/context metadata naming the materialization axis.
        Frontends own the vocabulary: Finland uses ``"official_consolidation"``
        and ``"legal_pit"``; other jurisdictions use whatever non-empty string
        their frontend declares. Core does not interpret or validate the mode
        string as a sealed policy identity.

    strict_profile_name
        Unvalidated display name of the StrictProfile used, if one was
        provided. None means no explicit profile was applied.
    """

    bundle: CanonicalBundle
    finding_ledger: tuple[Finding, ...]
    replay_mode: str
    verdict: CompileVerdict | None = None
    strict_profile_name: str | None = None
    compile_metadata: CompileMetadata | None = None
    # Absent PhaseResult.output is unavailable — never a silent empty success.
    value_availability: CompileValueAvailability = "available"

    def __post_init__(self) -> None:
        if not self.replay_mode:
            raise ValueError(
                "CompileDossier.replay_mode must be a non-empty string. "
                "Frontends own mode semantics; validate the value before construction."
            )
        if self.value_availability not in {"available", "unavailable"}:
            raise ValueError(
                "CompileDossier.value_availability must be 'available' or 'unavailable'"
            )
        if self.verdict is not None and self.strict_profile_name:
            if self.verdict.profile != self.strict_profile_name:
                raise ValueError(
                    "CompileDossier verdict.profile must match strict_profile_name "
                    "when both are provided"
                )
        canonical_findings = tuple(sorted(self.finding_ledger, key=_finding_sort_key))
        if canonical_findings != self.finding_ledger:
            object.__setattr__(self, "finding_ledger", canonical_findings)
        finding_keys = {
            (
                finding.kind,
                finding.role,
                finding.stage,
                finding.source_statute,
                finding.blocking,
                _finding_detail_canonical(finding.detail),
            )
            for finding in self.finding_ledger
        }
        if len(finding_keys) != len(self.finding_ledger):
            raise ValueError("CompileDossier.finding_ledger must not contain duplicate findings")
        if self.value_availability == "unavailable":
            if not any(
                finding.kind == COMPILE_VALUE_UNAVAILABLE_KIND and finding.blocking
                for finding in self.finding_ledger
            ):
                raise ValueError(
                    "CompileDossier(value_availability='unavailable') requires a blocking "
                    f"{COMPILE_VALUE_UNAVAILABLE_KIND!r} finding"
                )

    def executable_programme(self) -> CanonicalBundle:
        """Programme admitted for execution.

        An unavailable compilation has no programme. Its ``bundle`` is phase
        residue and must not be executed as an empty programme.
        """
        if self.value_availability == "unavailable":
            raise CompileValueUnavailable(self.finding_ledger)
        return self.bundle

    # ------------------------------------------------------------------
    # Epistemic convenience views / narrow projections
    # ------------------------------------------------------------------

    @property
    def has_blocking(self) -> bool:
        """True if any obligation is blocking.

        A blocking obligation means downstream output should be treated as
        invalid under a strict profile until the obligation is resolved or
        explicitly allowed by a permissive profile. Absent compiler output
        (``value_availability='unavailable'``) is always blocking.
        """
        if self.value_availability == "unavailable":
            return True
        return any(finding.blocking for finding in self.finding_ledger)

    def processing_status(self) -> ProcessingStatus:
        """Derive wire processing status from availability and blockers only.

        ``complete`` here means available value and zero blockers in the current
        finding/verdict projection — not that the source/program population was
        proposition-complete.
        """
        blockers = list(
            strict_fail_reasons_from_findings_and_verdict(
                self.finding_ledger,
                verdict=self.verdict,
            )
        )
        if self.value_availability == "unavailable":
            if COMPILE_VALUE_UNAVAILABLE_BLOCKER not in blockers:
                blockers.insert(0, COMPILE_VALUE_UNAVAILABLE_BLOCKER)
            return ProcessingStatus(kind="blocked", blockers=tuple(blockers))
        if blockers:
            return ProcessingStatus(kind="partial", blockers=tuple(blockers))
        if self.has_blocking:
            if self.verdict is not None and self.verdict.verdict_status != "strict_clean":
                return ProcessingStatus(
                    kind="partial",
                    blockers=(self.verdict.verdict_status,),
                )
            return ProcessingStatus(kind="partial", blockers=("blocking_finding",))
        return ProcessingStatus(kind="complete")

    def dossier_identity(self) -> str:
        """Projection identity for equality/regression — not a reliance certificate.

        Commits to exact structural op_ids, temporal/migration event identities,
        and wire-stable finding details so count-only collisions cannot equate
        materially different compilations. Still not a sealed public dossier
        root: effect-graph bodies, full op payloads, and policy roots are not
        fully committed here.
        """
        status = self.processing_status()
        return leaf_hash(
            COMPILE_DOSSIER_IDENTITY_DOMAIN,
            {
                "value_availability": self.value_availability,
                "replay_mode": self.replay_mode,
                "strict_profile_name": self.strict_profile_name,
                "source_statute": self.bundle.source_statute,
                "target_statute": self.bundle.target_statute,
                "structural_op_ids": tuple(op.op_id for op in self.bundle.structural_ops),
                "temporal_event_ids": tuple(
                    event.event_id for event in self.bundle.executable_temporal_events
                ),
                "migration_event_ids": tuple(
                    event.event_id for event in self.bundle.migration_events
                ),
                "findings": tuple(
                    (
                        finding.kind,
                        finding.role,
                        finding.stage,
                        finding.source_statute,
                        finding.blocking,
                        _finding_detail_canonical(finding.detail),
                    )
                    for finding in self.finding_ledger
                ),
                "processing_status_kind": status.kind,
                "processing_status_blockers": status.blockers,
            },
        )

    @property
    def migration_event_kinds(self) -> tuple[str, ...]:
        """Return the distinct migration-event kinds carried by this dossier."""
        return self.bundle.migration_event_kinds

    @property
    def temporal_event_kinds(self) -> tuple[str, ...]:
        """Return the distinct temporal-event kinds carried by this dossier."""
        return self.bundle.temporal_event_kinds

    @property
    def temporal_events_with_activation_rules(self) -> int:
        """Return the number of temporal events carrying an embedded activation rule."""
        return self.bundle.temporal_events_with_activation_rules

    @property
    def temporal_events_with_source(self) -> int:
        """Return the number of temporal events carrying provenance source data."""
        return self.bundle.temporal_events_with_source

    @property
    def temporal_event_activation_rule_kinds(self) -> tuple[str, ...]:
        """Return the distinct activation-rule kinds carried by this dossier."""
        return self.bundle.temporal_event_activation_rule_kinds

    def to_wire_artifact(
        self,
        *,
        producer: str = "lawvm.core.compile_facade",
        version: str = "1",
    ) -> TransportEnvelope[dict[str, JsonValue]]:
        """Wrap the dossier wire projection in a non-reliance transport envelope."""
        verdict_payload: dict[str, JsonValue] | None = None
        if self.verdict is not None:
            verdict_payload = {
                "mode": self.verdict.mode,
                "profile": self.verdict.profile,
                "verdict_status": self.verdict.verdict_status,
                "barrier_kinds": self.verdict.barrier_codes,
            }

        findings_payload = tuple(
            {
                "kind": finding.kind,
                "role": finding.role,
                "stage": finding.stage,
                "source_statute": finding.source_statute,
                "blocking": finding.blocking,
                "detail": to_wire_jsonable(dict(finding.detail)),
            }
            for finding in sorted(self.finding_ledger, key=_finding_sort_key)
        )
        status = self.processing_status()
        effect_graph_payload = effect_graph_wire(
            source_effects=self.bundle.source_effects,
            effect_relations=self.bundle.effect_relations,
            effect_lifecycle_events=self.bundle.effect_lifecycle_events,
            detail_converter=_effect_detail_wire,
        )
        return TransportEnvelope(
            schema=COMPILE_DOSSIER_WIRE_SCHEMA,
            producer=producer,
            version=version,
            payload={
                "dossier_identity": self.dossier_identity(),
                "replay_mode": self.replay_mode,
                "strict_profile_name": self.strict_profile_name,
                "value_availability": self.value_availability,
                "bundle": {
                    "source_statute": self.bundle.source_statute,
                    "target_statute": self.bundle.target_statute,
                    "structural_ops_count": len(self.bundle.structural_ops),
                    "temporal_events_count": len(self.bundle.executable_temporal_events),
                    "direct_temporal_events_count": len(self.bundle.temporal_events),
                    "lifecycle_projected_temporal_events_count": len(
                        self.bundle.lifecycle_projected_temporal_events
                    ),
                    "temporal_event_kinds": self.temporal_event_kinds,
                    "temporal_events_with_activation_rules": self.temporal_events_with_activation_rules,
                    "temporal_events_with_source": self.temporal_events_with_source,
                    "temporal_event_activation_rule_kinds": self.temporal_event_activation_rule_kinds,
                    "migration_events_count": len(self.bundle.migration_events),
                    "migration_event_kinds": self.migration_event_kinds,
                    "source_effects_count": len(self.bundle.source_effects),
                    "source_effect_ids": tuple(effect.effect_id for effect in self.bundle.source_effects),
                    "source_effects": effect_graph_payload["source_effects"],
                    "effect_relations_count": len(self.bundle.effect_relations),
                    "effect_relation_ids": tuple(relation.relation_id for relation in self.bundle.effect_relations),
                    "effect_relation_kinds": _distinct(tuple(relation.kind for relation in self.bundle.effect_relations)),
                    "effect_relations": effect_graph_payload["effect_relations"],
                    "effect_lifecycle_events_count": len(self.bundle.effect_lifecycle_events),
                    "effect_lifecycle_event_ids": tuple(
                        event.lifecycle_event_id for event in self.bundle.effect_lifecycle_events
                    ),
                    "effect_lifecycle_event_kinds": _distinct(
                        tuple(event.kind for event in self.bundle.effect_lifecycle_events)
                    ),
                    "effect_lifecycle_events": effect_graph_payload["effect_lifecycle_events"],
                    "effects_count": len(self.bundle.effects),
                    "groups_count": len(self.bundle.groups),
                    "has_source": self.bundle.source is not None,
                },
                "findings": findings_payload,
                "verdict": verdict_payload,
            },
            processing_status=status,
        )

    # ------------------------------------------------------------------
    # Factory
    # ------------------------------------------------------------------

    @classmethod
    def from_phase_result(
        cls,
        pr: PhaseResult[CanonicalBundle | None],
        replay_mode: str,
        *,
        strict_profile_name: str | None = None,
        verdict: CompileVerdict | None = None,
    ) -> CompileDossier:
        """Build a CompileDossier from a top-level PhaseResult.

        The PhaseResult's ``output`` must be either:
          * a canonical ``CanonicalBundle`` carrying structural ops and
            executable temporal events, or
          * ``None`` when the compiler produced no semantic bundle — this is
            ``VALUE_UNAVAILABLE`` / ``blocked``, never an empty successful
            complete dossier. Callers that mean an actually-empty legal object
            must pass ``CanonicalBundle()`` explicitly.

        Raw iterables of operations are rejected at the shared dossier boundary.
        Frontends must lower into ``CanonicalBundle`` before building a public
        ``CompileDossier``.

        Args:
            pr: The top-level PhaseResult from the compilation pipeline.
            replay_mode: The materialization axis (``"official_consolidation"`` or
                ``"legal_pit"``).
            strict_profile_name: Optional name of the StrictProfile applied
                during compilation.  Stored for traceability only.

        Returns:
            A frozen CompileDossier instance.
        """
        value_availability: CompileValueAvailability = "available"
        findings = pr.findings()
        if isinstance(pr.output, CanonicalBundle):
            # pr.output is already a fully-populated CanonicalBundle — use it
            # directly so that source_statute, target_statute, migration_events,
            # effects, groups, and source are preserved through the dossier.
            if pr.migration_events:
                raise TypeError(
                    "CompileDossier.from_phase_result requires PhaseResult.migration_events "
                    "to be empty when pr.output is already a CanonicalBundle; "
                    "the canonical bundle owns migration events"
                )
            if pr.temporal_events:
                raise TypeError(
                    "CompileDossier.from_phase_result requires PhaseResult.temporal_events "
                    "to be empty when pr.output is already a CanonicalBundle; "
                    "the canonical bundle owns temporal events"
                )
            if pr.source_effects:
                raise TypeError(
                    "CompileDossier.from_phase_result requires PhaseResult.source_effects "
                    "to be empty when pr.output is already a CanonicalBundle; "
                    "the canonical bundle owns source effects"
                )
            if pr.effect_relations:
                raise TypeError(
                    "CompileDossier.from_phase_result requires PhaseResult.effect_relations "
                    "to be empty when pr.output is already a CanonicalBundle; "
                    "the canonical bundle owns effect relations"
                )
            if pr.effect_lifecycle_events:
                raise TypeError(
                    "CompileDossier.from_phase_result requires PhaseResult.effect_lifecycle_events "
                    "to be empty when pr.output is already a CanonicalBundle; "
                    "the canonical bundle owns effect lifecycle events"
                )
            bundle = pr.output
        elif pr.output is None:
            # Placeholder carrier for conserved phase residue only — not a
            # successful empty compilation claim.
            bundle = CanonicalBundle(
                temporal_events=pr.temporal_events,
                migration_events=pr.migration_events,
                source_effects=pr.source_effects,
                effect_relations=pr.effect_relations,
                effect_lifecycle_events=pr.effect_lifecycle_events,
            )
            value_availability = "unavailable"
            if not any(finding.kind == COMPILE_VALUE_UNAVAILABLE_KIND for finding in findings):
                findings = findings + (_absent_output_unavailable_finding(),)
        else:
            raise TypeError(
                "CompileDossier.from_phase_result requires pr.output to be "
                "CanonicalBundle or None; raw operation iterables are no "
                "longer admitted at the shared dossier boundary"
            )
        return cls(
            bundle=bundle,
            finding_ledger=findings,
            verdict=verdict,
            replay_mode=replay_mode,
            strict_profile_name=strict_profile_name,
            value_availability=value_availability,
        )

    @classmethod
    def with_metadata(
        cls,
        *,
        bundle: CanonicalBundle,
        finding_ledger: tuple[Finding, ...],
        replay_mode: str,
        verdict: CompileVerdict | None = None,
        strict_profile_name: str | None = None,
        graph: ProvenanceGraph,
        strict_profile: StrictProfile,
        evidence_policy: EvidencePolicyRegistry,
        source_bundle_hash: str,
        build_id: str = "",
        build_timestamp: datetime | None = None,
    ) -> CompileDossier:
        """Build a CompileDossier with CompileMetadata derived from graph + profile + policy.

        Timestamps are caller-provided per the reproducibility contract: do NOT
        pass datetime.now() from inside an emitter — the timestamp must come from
        the build invocation context so the same inputs always produce the same
        fingerprints.
        """
        meta = build_compile_metadata(
            graph=graph,
            profile=strict_profile,
            evidence_policy=evidence_policy,
            source_bundle_hash=source_bundle_hash,
            build_id=build_id,
            build_timestamp=build_timestamp,
        )
        return cls(
            bundle=bundle,
            finding_ledger=finding_ledger,
            replay_mode=replay_mode,
            verdict=verdict,
            strict_profile_name=strict_profile_name,
            compile_metadata=meta,
        )


# ---------------------------------------------------------------------------
# CompilerService — compile / materialize / query against a dossier
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CompilerService:
    """Compile, materialize, and query methods bound to a CompileDossier.

    The dossier remains immutable; this service does not mutate its ledger.
    """

    dossier: CompileDossier

    def compile_timelines_ex(
        self,
        base: IRStatute,
        *,
        base_date: str = "",
        base_enacted_date: str = "",
        label_norm: Callable[[str], str] | None = None,
        label_normalization_policy_id: str | None = None,
        authority_context: BranchContext | None = None,
        checked_transition_history_input: (
            TimelineCheckedTransitionHistoryInputAccount | None
        ) = None,
    ) -> TimelineCompilationResult:
        """Compile timelines from the dossier's projected semantic bundle.

        ``checked_transition_history_input`` is the private non-serving
        opt-in; omitting it keeps the maintained empty-contribution route.

        An unavailable dossier has no executable programme. This raises
        ``CompileValueUnavailable`` instead of compiling the placeholder
        bundle. An available empty ``CanonicalBundle`` is a programme and
        compiles.
        """
        programme = self.dossier.executable_programme()
        return _compile_timelines_ex(
            base,
            list(programme.structural_ops),
            base_date=base_date,
            base_enacted_date=base_enacted_date,
            label_norm=label_norm,
            label_normalization_policy_id=label_normalization_policy_id,
            temporal_events=programme.executable_temporal_events,
            migration_events=programme.migration_events,
            authority_context=authority_context or DEFAULT_ENACTED_CONTEXT,
            checked_transition_history_input=checked_transition_history_input,
        )

    def compile_timeline_findings(
        self,
        base: IRStatute,
        *,
        base_date: str = "",
        base_enacted_date: str = "",
        label_norm: Callable[[str], str] | None = None,
        label_normalization_policy_id: str | None = None,
        checked_transition_history_input: (
            TimelineCheckedTransitionHistoryInputAccount | None
        ) = None,
    ) -> tuple[Finding, ...]:
        """Project timeline compilation issues into governed findings.

        This is an explicit report/tool-boundary projection. It does not mutate
        ``finding_ledger`` because timeline execution is a query over the bundle,
        not part of the stored compile dossier.
        """
        return timeline_issues_to_findings(
            self.compile_timelines_ex(
                base,
                base_date=base_date,
                base_enacted_date=base_enacted_date,
                label_norm=label_norm,
                label_normalization_policy_id=label_normalization_policy_id,
                checked_transition_history_input=checked_transition_history_input,
            ).issues
        )

    def materialize_pit_ex(
        self,
        base: IRStatute,
        as_of: str,
        *,
        base_date: str = "",
        base_enacted_date: str = "",
        label_norm: Callable[[str], str] | None = None,
        label_normalization_policy_id: str | None = None,
        query_type: Literal["governing", "in_force"] = "governing",
        territory: str | None = None,
        checked_transition_history_input: (
            TimelineCheckedTransitionHistoryInputAccount | None
        ) = None,
    ) -> MaterializationResult:
        """Materialize a PIT view from the dossier's projected semantic bundle.

        Uses the compile→PIT join so a compile-produced influence account
        is preserved, not dropped. Default compile still carries none.

        An unavailable compilation is not a programme. This raises
        ``CompileValueUnavailable`` before timeline execution, so the
        placeholder bundle is not materialized as the supplied baseline.
        An available empty ``CanonicalBundle`` still materializes.
        """
        # Refuse before compile_timelines_ex. The placeholder bundle is not
        # an executable programme, and a diagnostic is not that refusal.
        self.dossier.executable_programme()
        compiled = self.compile_timelines_ex(
            base,
            base_date=base_date,
            base_enacted_date=base_enacted_date,
            label_norm=label_norm,
            label_normalization_policy_id=label_normalization_policy_id,
            checked_transition_history_input=checked_transition_history_input,
        )

        result = _materialize_compiled_pit_ex(
            compiled,
            as_of,
            base=base,
            query_type=query_type,
            territory=territory,
            label_norm=label_norm,
        )
        if compiled.issues:
            combined_issues = compiled.issues + result.issues
            status = result.materialization_status
            statute = result.statute
            if status == "materialized" and any(issue.blocking for issue in combined_issues):
                status = "degraded_timeline_issues"
                metadata = dict(statute.metadata)
                metadata["materialization_status"] = status
                metadata["timeline_issue_rule_ids"] = tuple(
                    issue.rule_id for issue in combined_issues if issue.blocking
                )
                statute = IRStatute(
                    statute_id=statute.statute_id,
                    title=statute.title,
                    body=statute.body,
                    supplements=statute.supplements,
                    metadata=metadata,
                )
            return MaterializationResult(
                materialization_status=status,
                statute=statute,
                required_dimensions=result.required_dimensions,
                ambiguous_addresses=result.ambiguous_addresses,
                issues=combined_issues,
                certificate=result.certificate,
                tombstones=result.tombstones,
                temporary_expiry_presence_account=result.temporary_expiry_presence_account,
            )
        return result

    def materialize_pit_findings(
        self,
        base: IRStatute,
        as_of: str,
        *,
        base_date: str = "",
        base_enacted_date: str = "",
        label_norm: Callable[[str], str] | None = None,
        label_normalization_policy_id: str | None = None,
        query_type: Literal["governing", "in_force"] = "governing",
        territory: str | None = None,
        checked_transition_history_input: (
            TimelineCheckedTransitionHistoryInputAccount | None
        ) = None,
    ) -> tuple[Finding, ...]:
        """Project PIT materialization issues into governed findings."""
        return timeline_issues_to_findings(
            self.materialize_pit_ex(
                base,
                as_of,
                base_date=base_date,
                base_enacted_date=base_enacted_date,
                label_norm=label_norm,
                label_normalization_policy_id=label_normalization_policy_id,
                query_type=query_type,
                territory=territory,
                checked_transition_history_input=checked_transition_history_input,
            ).issues
        )

    def provision_lineage(
        self,
        timelines: dict[LegalAddress, ProvisionTimeline],
        address: LegalAddress,
        *,
        as_of_date: str = "",
    ) -> list[ProvisionVersion]:
        """Return lineage using the dossier bundle's emitted migration chain."""
        return self.dossier.bundle.provision_lineage(
            timelines,
            address,
            as_of_date=as_of_date,
        )
