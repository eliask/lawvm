"""PhaseResult — typed wrapper for pipeline stage outputs.

## Role in the pipeline

LawVM's compilation pipeline is composed of discrete stages that were earlier
implemented through mutable list-passing signatures:

    adjudications_out          → earlier out-parameter for findings/obligations
    elaboration_observations_out → informational signals from elaboration
    source_pathologies_out     → source-quality findings from apply
    compiled_ops_out           → intermediate op dicts from frontend

This pattern works but is invisible to type-checkers and makes it hard to
reason about what a stage produces.  PhaseResult replaces out-parameters with
a typed return value that carries the primary output *plus* all side-channel
signals as first-class fields.

## Mapping from current out-parameters

    adjudications_out              → PhaseResult.findings() filtered by role
                                     (blocking=True for hard stops,
                                      blocking=False for visible-but-soft)
    elaboration_observations_out   → PhaseResult.findings() filtered by role
                                     (kind = observation kind string)
    source_pathologies_out         → PhaseResult.findings() filtered by role
                                     (kind = "ELAB.SOURCE_PATHOLOGY")
    compiled_ops_out               → part of PhaseResult.output
                                     (wrapped in a typed container alongside
                                      canonical ops, failures, etc.)

## Adoption strategy

PhaseResult is purely additive.  Existing stages keep their current
signatures; new stages and refactored stages return PhaseResult.  A caller
that receives a PhaseResult can:

    result = some_stage(...)
    if result.has_blocking:
        # surface obligations before continuing
        ...
    do_next_thing(result.output)

The ``merge`` method supports cascading stages:

    a = stage_one(...)
    b = stage_two(a.output, ...)
    combined = a.merge(b)          # combined.output == b.output
                                   # combined.findings() by role == a + b

API tier
--------
Internal stage-boundary contract. This is part of the core pipeline surface,
but not the preferred persisted/public dossier shape for downstream consumers.
"""

from collections.abc import Mapping as MappingABC
from dataclasses import dataclass, field
from typing import final
from collections.abc import Iterable, Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    merge_unique_effect_lifecycle_events,
    merge_unique_effect_refs,
    merge_unique_effect_relations,
    validate_effect_graph_unique_ids,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.temporal import TemporalEvent
from lawvm.core.frozen_values import (
    FrozenDiagnosticValue,
    FrozenDict,
    require_frozen_diagnostic_mapping,
)
from lawvm.core.observation_registry import (
    FindingRole,
    get_finding_spec,
    validate_finding_projection,
)
from lawvm.core.event_summaries import (
    count_events_with_activation_rules,
    count_events_with_source,
    distinct_activation_rule_kinds,
    distinct_event_kinds,
)
from lawvm.core.projection_rows import require_string_key_mapping

OBSERVATION_ROLE: FindingRole = "observation"
OBLIGATION_ROLE: FindingRole = "obligation"
VIOLATION_ROLE: FindingRole = "violation"


def _assert_merge_preserves_signal_counts[T](
    left: "PhaseResult[T]",  # pep649-forward-ref: self-type / icontract
    right: "PhaseResult[T]",  # pep649-forward-ref: self-type / icontract
    merged: "PhaseResult[T]",  # pep649-forward-ref: self-type / icontract
) -> None:
    for role in (OBSERVATION_ROLE, OBLIGATION_ROLE, VIOLATION_ROLE):
        merged_count = sum(1 for finding in merged.findings() if finding.role == role)
        max_input = max(
            sum(1 for finding in left.findings() if finding.role == role),
            sum(1 for finding in right.findings() if finding.role == role),
        )
        if merged_count < max_input:
            raise ValueError(
                "merged result must accumulate at least as many signals as either input"
            )

PHASE_RESULT_DETAIL_RULE_ID = "phase_result.typed_detail_mapping"
PHASE_RESULT_STRING_FIELD_RULE_ID = "phase_result.string_field"
PHASE_RESULT_DETAIL_ACCESS_RULE_ID = "phase_result.typed_detail_access"


def _phase_string(
    subject: str,
    value: JsonValue,
    *,
    required: bool = True,
) -> str:
    """Validate a string owned by a phase-result carrier.

    These fields cross the semantic phase waist, so accepting an arbitrary
    object and relying on a later formatter would silently change the finding
    identity or source attribution.  ``source_statute`` is optional and may
    use the carrier's empty-string sentinel; phase and finding kinds remain
    required and non-blank.
    """

    if not isinstance(value, str):
        raise TypeError(
            f"{subject} must be a string; rule_id={PHASE_RESULT_STRING_FIELD_RULE_ID}"
        )
    if required and not value.strip():
        raise ValueError(
            f"{subject} must be a non-empty string; "
            f"rule_id={PHASE_RESULT_STRING_FIELD_RULE_ID}"
        )
    return value


def _freeze_phase_detail(
    subject: str,
    detail: Mapping[str, JsonValue],
) -> Mapping[str, FrozenDiagnosticValue]:
    if not isinstance(detail, MappingABC):
        raise TypeError(f"{subject}.detail must be a mapping")
    typed_detail = require_string_key_mapping(
        detail,
        owner=subject,
        field_name="detail",
        rule_id=PHASE_RESULT_DETAIL_RULE_ID,
    )
    return require_frozen_diagnostic_mapping(
        typed_detail,
        path=f"{subject}.detail",
    )


def phase_detail_string_or_none(
    detail: Mapping[str, FrozenDiagnosticValue],
    key: str,
    *,
    owner: str = "PhaseResult",
) -> str | None:
    """Read one string-owned detail field at a projection seam."""

    value = detail.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(
            f"{owner}.{key} must be a string; "
            f"rule_id={PHASE_RESULT_DETAIL_ACCESS_RULE_ID}"
        )
    return value


def phase_detail_mapping_or_none(
    value: FrozenDiagnosticValue | None,
    *,
    field_name: str,
) -> Mapping[str, FrozenDiagnosticValue] | None:
    """Admit a nested frozen mapping without reinterpreting raw detail."""

    if value is None:
        return None
    if type(value) is not FrozenDict:
        raise TypeError(
            f"PhaseResult.detail[{field_name!r}] must be a mapping; "
            f"rule_id={PHASE_RESULT_DETAIL_ACCESS_RULE_ID}"
        )
    return value


def phase_detail_nested_mapping(
    detail: Mapping[str, FrozenDiagnosticValue],
    key: str,
) -> Mapping[str, FrozenDiagnosticValue]:
    """Return a named nested detail mapping, or the owning detail itself.

    Some legacy finding families use ``detail`` as a scalar witness rather
    than a nested mapping.  That scalar remains owned by the outer finding;
    it is not a malformed nested payload and must not make a passive
    projection fail.  Consumers that require a nested mapping should use
    :func:`phase_detail_mapping_or_none` directly.
    """

    value = detail.get(key)
    if value is not None and not isinstance(value, MappingABC):
        return detail
    nested = phase_detail_mapping_or_none(value, field_name=key)
    return detail if nested is None else nested


def phase_detail_string_tuple(
    value: FrozenDiagnosticValue | None,
    *,
    field_name: str,
) -> tuple[str, ...]:
    """Read a tuple-valued string witness from frozen finding detail."""

    if value is None:
        return ()
    if not isinstance(value, tuple):
        raise TypeError(
            f"PhaseResult.detail[{field_name!r}] must be a string tuple; "
            f"rule_id={PHASE_RESULT_DETAIL_ACCESS_RULE_ID}"
        )
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise TypeError(
                f"PhaseResult.detail[{field_name!r}] must be a string tuple; "
                f"rule_id={PHASE_RESULT_DETAIL_ACCESS_RULE_ID}"
            )
        result.append(item)
    return tuple(result)


def phase_detail_address_path(
    value: FrozenDiagnosticValue | None,
    *,
    field_name: str,
) -> tuple[tuple[str, str], ...]:
    """Read a frozen legal-address path witness with exact segment shape."""

    if value is None:
        return ()
    if not isinstance(value, tuple):
        raise TypeError(
            f"PhaseResult.detail[{field_name!r}] must be an address path tuple; "
            f"rule_id={PHASE_RESULT_DETAIL_ACCESS_RULE_ID}"
        )
    path: list[tuple[str, str]] = []
    for segment in value:
        if (
            not isinstance(segment, tuple)
            or len(segment) != 2
            or any(not isinstance(item, str) for item in segment)
        ):
            raise TypeError(
                f"PhaseResult.detail[{field_name!r}] contains an invalid path segment; "
                f"rule_id={PHASE_RESULT_DETAIL_ACCESS_RULE_ID}"
            )
        path.append((segment[0], segment[1]))
    return tuple(path)


def _checked_tuple[_C](subject: str, values: Iterable[_C], item_type: type[_C]) -> tuple[_C, ...]:
    resolved = tuple(values)
    for value in resolved:
        if not isinstance(value, item_type):
            raise TypeError(f"{subject} must contain {item_type.__name__} instances")
    return resolved


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Observation:
    """Something noticed during compilation — informational, not blocking.

    Observations accumulate across pipeline stages and are surfaced through the
    finding ledger / facade projections for reporting. They never prevent
    output from being produced.

    Common kinds (all registered in observation_registry.FINDING_REGISTRY):
        "PARSE.DUPLICATE_TARGET_OP"          — two ops address the same provision
        "PARSE.SEMANTIC_COLLAPSE_MOVE_RENUMBER" — move/renumber op collapsed to same label
        "LOWER.CONTEXT_DEPENDENT_ANCHOR"     — op depends on chapter-scope carry-forward
        "LOWER.SCOPE_CARRY_FORWARD"          — chapter_scope_carry_forward hint present
        "ELAB.SOURCE_PATHOLOGY"              — structural anomaly in source XML
        "ELAB.ALIGN_SPARSE_OMISSION_TO_LIVE" — sparse payload aligned to live tree
    """

    kind: str          # e.g. "duplicate_target", "semantic_collapse"
    stage: str         # which pipeline phase produced this
    # Compatibility read surface: construction validates and stores the
    # frozen diagnostic mapping; legacy evidence projections still consume
    # heterogeneous values through this passive view.  Typed phase readers use
    # the named ``phase_detail_*`` adapters below.
    detail: Mapping[str, JsonValue]  # phase-specific payload
    source_statute: str = ""

    def __init__(
        self,
        *,
        kind: str,
        stage: str,
        detail: Mapping[str, JsonValue],
        source_statute: str = "",
    ) -> None:
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "stage", stage)
        object.__setattr__(self, "detail", detail)
        object.__setattr__(self, "source_statute", source_statute)
        self.__post_init__()

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _phase_string("Observation.kind", self.kind))
        object.__setattr__(self, "stage", _phase_string("Observation.stage", self.stage))
        object.__setattr__(
            self,
            "source_statute",
            _phase_string("Observation.source_statute", self.source_statute, required=False),
        )
        validate_finding_projection(self.kind, "observation", False)
        object.__setattr__(self, "detail", _freeze_phase_detail("Observation", self.detail))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Obligation:
    """Something the pipeline MUST address before producing valid output.

    Obligations are the canonical strictness carrier. A blocking obligation
    itself is the authority: downstream output should be treated as invalid
    until the obligation is resolved or explicitly overridden by a permissive
    StrictProfile.

    Common kinds:
        "missing_payload"            — op has no body to apply
        "unresolved_target"          — address could not be resolved in tree
        "invariant_violation"        — tree or replay-product invariant broken
        "strict_rejected_guessing"   — target-guessing rejected by profile
        "TIME.CONTINGENT_EFFECTIVE_DATE"  — effective date not deterministic
    """

    kind: str          # e.g. "missing_payload", "unresolved_target"
    stage: str
    detail: Mapping[str, JsonValue]
    blocking: bool = True  # if True, output is invalid until resolved

    def __init__(
        self,
        *,
        kind: str,
        stage: str,
        detail: Mapping[str, JsonValue],
        blocking: bool = True,
    ) -> None:
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "stage", stage)
        object.__setattr__(self, "detail", detail)
        object.__setattr__(self, "blocking", blocking)
        self.__post_init__()

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _phase_string("Obligation.kind", self.kind))
        object.__setattr__(self, "stage", _phase_string("Obligation.stage", self.stage))
        validate_finding_projection(self.kind, "obligation", self.blocking)
        object.__setattr__(self, "detail", _freeze_phase_detail("Obligation", self.detail))


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Violation:
    """An impossible or contract-broken state -- always blocking, never recoverable.

    Unlike Obligations which can be overridden by permissive profiles,
    Violations indicate genuine contract breaks that must be fixed.
    Violations always make ``PhaseResult.has_blocking`` True.
    """

    kind: str
    stage: str
    detail: Mapping[str, JsonValue]
    source_statute: str = ""

    def __init__(
        self,
        *,
        kind: str,
        stage: str,
        detail: Mapping[str, JsonValue],
        source_statute: str = "",
    ) -> None:
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "stage", stage)
        object.__setattr__(self, "detail", detail)
        object.__setattr__(self, "source_statute", source_statute)
        self.__post_init__()

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _phase_string("Violation.kind", self.kind))
        object.__setattr__(self, "stage", _phase_string("Violation.stage", self.stage))
        object.__setattr__(
            self,
            "source_statute",
            _phase_string("Violation.source_statute", self.source_statute, required=False),
        )
        validate_finding_projection(self.kind, "violation", True)
        object.__setattr__(self, "detail", _freeze_phase_detail("Violation", self.detail))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class Finding:
    """Unified projected finding view over observations, obligations, and violations.

    Registry barrier kinds stay on the registry/verdict rails.
    """

    kind: str
    role: FindingRole
    stage: str
    detail: Mapping[str, JsonValue]
    source_statute: str = ""
    blocking: bool = False

    def __init__(
        self,
        *,
        kind: str,
        role: FindingRole,
        stage: str,
        detail: Mapping[str, JsonValue],
        source_statute: str = "",
        blocking: bool = False,
    ) -> None:
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "stage", stage)
        object.__setattr__(self, "detail", detail)
        object.__setattr__(self, "source_statute", source_statute)
        object.__setattr__(self, "blocking", blocking)
        self.__post_init__()

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", _phase_string("Finding.kind", self.kind))
        object.__setattr__(self, "stage", _phase_string("Finding.stage", self.stage))
        object.__setattr__(
            self,
            "source_statute",
            _phase_string("Finding.source_statute", self.source_statute, required=False),
        )
        validate_finding_projection(self.kind, self.role, self.blocking)
        object.__setattr__(self, "detail", _freeze_phase_detail("Finding", self.detail))


@dataclass(frozen=True, slots=True, kw_only=True, init=False, match_args=False)
class PhaseResult[T]:
    """Typed output from a pipeline phase.

    Every pipeline stage can return ``PhaseResult`` where the primary output
    is carried in ``output`` alongside zero or more ``Observation`` and
    ``Obligation`` records.

    Observations are informational — they accumulate through the final
    facade/finding ledger but do not prevent output.

    Obligations are requirements — a blocking obligation means the output
    should be treated as invalid until the obligation is resolved or a
    permissive StrictProfile explicitly allows the recovery path.

        Barrier kinds stay on the registry/verdict rails and do not become
        runtime findings.

    Usage::

        result = normalize_and_compile_ops_pr(preamble_text, tree, master, mid, ...)
        if result.has_blocking:
            # surface before continuing
            for finding in result.findings():
                if finding.role == OBLIGATION_ROLE and finding.blocking:
                    adjudications_out.append(...)
        ops = result.output

    The ``merge`` method supports cascading stages::

        a = stage_one(...)
        b = stage_two(a.output, ...)
        combined = a.merge(b)   # output=b.output, findings from both

    Status
    ------
    Internal stage-boundary contract. Findings plus executable temporal and
    migration events are the authority-bearing side channels. Parse-layer
    `EffectIntent` objects must be lowered before they cross this core phase
    boundary.
    """

    output: T                                      # the primary result
    finding_ledger: tuple[Finding, ...]
    temporal_events: tuple["TemporalEvent", ...]
    migration_events: tuple["MigrationEvent", ...]
    source_effects: tuple["EffectRef", ...]
    effect_relations: tuple["EffectRelation", ...]
    effect_lifecycle_events: tuple["EffectLifecycleEvent", ...]

    def __init__(
        self,
        *,
        output: T,
        temporal_events: tuple["TemporalEvent", ...] = (),
        migration_events: tuple["MigrationEvent", ...] = (),
        source_effects: tuple["EffectRef", ...] = (),
        effect_relations: tuple["EffectRelation", ...] = (),
        effect_lifecycle_events: tuple["EffectLifecycleEvent", ...] = (),
        findings: tuple[Finding, ...] = (),
    ) -> None:
        finding_ledger = tuple(findings)
        for finding in finding_ledger:
            if not isinstance(finding, Finding):
                raise TypeError(
                    "PhaseResult.findings must contain Finding instances"
                )
            validate_finding_projection(finding.kind, finding.role, finding.blocking)
        resolved_temporal_events = _checked_tuple(
            "PhaseResult.temporal_events",
            temporal_events,
            TemporalEvent,
        )
        resolved_migration_events = _checked_tuple(
            "PhaseResult.migration_events",
            migration_events,
            MigrationEvent,
        )
        resolved_source_effects = _checked_tuple(
            "PhaseResult.source_effects",
            source_effects,
            EffectRef,
        )
        resolved_effect_relations = _checked_tuple(
            "PhaseResult.effect_relations",
            effect_relations,
            EffectRelation,
        )
        resolved_effect_lifecycle_events = _checked_tuple(
            "PhaseResult.effect_lifecycle_events",
            effect_lifecycle_events,
            EffectLifecycleEvent,
        )
        validate_effect_graph_unique_ids(
            subject="PhaseResult",
            source_effects=resolved_source_effects,
            effect_relations=resolved_effect_relations,
            effect_lifecycle_events=resolved_effect_lifecycle_events,
        )
        object.__setattr__(self, "output", output)
        object.__setattr__(self, "finding_ledger", finding_ledger)
        object.__setattr__(self, "temporal_events", resolved_temporal_events)
        object.__setattr__(self, "migration_events", resolved_migration_events)
        object.__setattr__(self, "source_effects", resolved_source_effects)
        object.__setattr__(self, "effect_relations", resolved_effect_relations)
        object.__setattr__(self, "effect_lifecycle_events", resolved_effect_lifecycle_events)

    @property
    def has_blocking(self) -> bool:
        """True if any projected finding is blocking in the runtime ledger."""
        return any(finding.blocking for finding in self.finding_ledger)

    @property
    def migration_event_kinds(self) -> tuple[str, ...]:
        """Return the distinct migration-event kinds carried by this phase."""
        return distinct_event_kinds(self.migration_events)

    @property
    def temporal_event_kinds(self) -> tuple[str, ...]:
        """Return the distinct temporal-event kinds carried by this phase."""
        return distinct_event_kinds(self.temporal_events)

    @property
    def temporal_events_with_activation_rules(self) -> int:
        """Return the number of temporal events carrying an embedded activation rule."""
        return count_events_with_activation_rules(self.temporal_events)

    @property
    def temporal_events_with_source(self) -> int:
        """Return the number of temporal events carrying provenance source data."""
        return count_events_with_source(self.temporal_events)

    @property
    def temporal_event_activation_rule_kinds(self) -> tuple[str, ...]:
        """Return the distinct activation-rule kinds carried by this phase."""
        return distinct_activation_rule_kinds(self.temporal_events)

    def merge(self, other: "PhaseResult[T]") -> "PhaseResult[T]":  # pep649-forward-ref: self-type
        """Combine two PhaseResults, accumulating observations, obligations, and violations.

        The *later* stage's output wins.  All observations, obligations,
        and violations from both stages are preserved.

        Args:
            other: The downstream PhaseResult to merge into this one.

        Returns:
            A new PhaseResult with ``other.output`` and the union of signals.
        """
        merged = PhaseResult(
            output=other.output,
            findings=self.finding_ledger + other.finding_ledger,
            temporal_events=self.temporal_events + other.temporal_events,
            migration_events=self.migration_events + other.migration_events,
            source_effects=merge_unique_effect_refs(
                self.source_effects,
                other.source_effects,
                subject="PhaseResult.source_effects",
            ),
            effect_relations=merge_unique_effect_relations(
                self.effect_relations,
                other.effect_relations,
                subject="PhaseResult.effect_relations",
            ),
            effect_lifecycle_events=merge_unique_effect_lifecycle_events(
                self.effect_lifecycle_events,
                other.effect_lifecycle_events,
                subject="PhaseResult.effect_lifecycle_events",
            ),
        )
        _assert_merge_preserves_signal_counts(self, other, merged)
        return merged

    def findings(self) -> "tuple[Finding, ...]":  # pep649-forward-ref: runtime-name / icontract
        """Return the stored finding ledger."""
        return self.finding_ledger


@dataclass(match_args=False)
class PhaseBuilder[T]:
    """Mutable local builder for PhaseResult — use inside one stage only.

    Not a pipeline-wide accumulator. Each stage creates its own builder,
    collects direct Findings from local stage logic, then freezes into a
    PhaseResult.

    Usage::

        def some_stage(...) -> PhaseResult:
            b = PhaseBuilder()
            local_findings: list[Finding] = []

            result = _inner(
                ...,
                findings_out=local_findings,
            )

            b.add_findings(local_findings)
            return b.finish(result)

    Status
    ------
    Internal mutable stage-local helper. Use it inside one phase, then freeze
    to `PhaseResult`; do not treat it as a pipeline-wide accumulator API.
    """

    _findings: list[Finding] = field(default_factory=list)
    _temporal_events: list["TemporalEvent"] = field(default_factory=list)
    _migration_events: list["MigrationEvent"] = field(default_factory=list)
    _source_effects: list["EffectRef"] = field(default_factory=list)
    _effect_relations: list["EffectRelation"] = field(default_factory=list)
    _effect_lifecycle_events: list["EffectLifecycleEvent"] = field(default_factory=list)

    def _append_finding(
        self,
        *,
        kind: str,
        role: FindingRole,
        stage: str,
        detail: Mapping[str, JsonValue],
        blocking: bool,
        source_statute: str = "",
    ) -> None:
        self._findings.append(
            Finding(
                kind=kind,
                role=role,
                stage=stage,
                detail=_freeze_phase_detail("Finding", detail),
                source_statute=source_statute,
                blocking=blocking,
            )
        )

    def observe(self, kind: str, stage: str, detail: Mapping[str, JsonValue], source_statute: str = "") -> None:
        self._append_finding(
            kind=kind,
            role=OBSERVATION_ROLE,
            stage=stage,
            detail=detail,
            blocking=False,
            source_statute=source_statute,
        )

    def oblige(self, kind: str, stage: str, detail: Mapping[str, JsonValue], blocking: bool = True) -> None:
        """Record a blocking requirement.

        Barrier-taxonomy registry codes are not a runtime endpoint.  They
        belong on the registry/verdict rails only.
        """
        spec = get_finding_spec(kind)
        if spec is not None and spec.role == "barrier":
            raise ValueError(
                f"Finding.kind={kind!r} is a barrier registry code and cannot be recorded "
                "through PhaseBuilder.oblige(); barrier kinds are registry/verdict only"
            )
        self._append_finding(
            kind=kind,
            role=OBLIGATION_ROLE,
            stage=stage,
            detail=detail,
            blocking=blocking,
        )

    def violate(self, kind: str, stage: str, detail: Mapping[str, JsonValue], source_statute: str = "") -> None:
        """Record a contract violation -- always blocking, never recoverable."""
        spec = get_finding_spec(kind)
        if spec is not None and spec.role == "barrier":
            raise ValueError(
                f"Finding.kind={kind!r} is a barrier registry code and cannot be recorded "
                "through PhaseBuilder.violate(); barrier kinds are registry/verdict only"
            )
        self._append_finding(
            kind=kind,
            role=VIOLATION_ROLE,
            stage=stage,
            detail=detail,
            blocking=True,
            source_statute=source_statute,
        )

    def add_findings(self, findings: Iterable[Finding]) -> None:
        """Append already-constructed canonical findings."""
        for finding in findings:
            validate_finding_projection(finding.kind, finding.role, finding.blocking)
            self._findings.append(finding)

    def add_temporal_event(self, event: "TemporalEvent") -> None:  # pep649-forward-ref: runtime-name / icontract
        if not isinstance(event, TemporalEvent):
            raise TypeError("PhaseBuilder.add_temporal_event requires TemporalEvent")
        self._temporal_events.append(event)

    def add_temporal_events(self, events: Iterable["TemporalEvent"]) -> None:
        for event in events:
            self.add_temporal_event(event)

    def add_migration_event(self, event: "MigrationEvent") -> None:  # pep649-forward-ref: runtime-name / icontract
        if not isinstance(event, MigrationEvent):
            raise TypeError("PhaseBuilder.add_migration_event requires MigrationEvent")
        self._migration_events.append(event)

    def add_migration_events(self, events: Iterable["MigrationEvent"]) -> None:
        for event in events:
            self.add_migration_event(event)

    def add_source_effect(self, effect: "EffectRef") -> None:  # pep649-forward-ref: runtime-name / icontract
        if not isinstance(effect, EffectRef):
            raise TypeError("PhaseBuilder.add_source_effect requires EffectRef")
        self._source_effects.append(effect)

    def add_source_effects(self, effects: Iterable["EffectRef"]) -> None:
        for effect in effects:
            self.add_source_effect(effect)

    def add_effect_relation(self, relation: "EffectRelation") -> None:  # pep649-forward-ref: runtime-name / icontract
        if not isinstance(relation, EffectRelation):
            raise TypeError("PhaseBuilder.add_effect_relation requires EffectRelation")
        self._effect_relations.append(relation)

    def add_effect_relations(self, relations: Iterable["EffectRelation"]) -> None:
        for relation in relations:
            self.add_effect_relation(relation)

    def add_effect_lifecycle_event(self, event: "EffectLifecycleEvent") -> None:  # pep649-forward-ref: runtime-name / icontract
        if not isinstance(event, EffectLifecycleEvent):
            raise TypeError("PhaseBuilder.add_effect_lifecycle_event requires EffectLifecycleEvent")
        self._effect_lifecycle_events.append(event)

    def add_effect_lifecycle_events(self, events: Iterable["EffectLifecycleEvent"]) -> None:
        for event in events:
            self.add_effect_lifecycle_event(event)

    def finish(self, output: T) -> PhaseResult[T]:
        result = PhaseResult(
            output=output,
            findings=tuple(self._findings),
            temporal_events=tuple(self._temporal_events),
            migration_events=tuple(self._migration_events),
            source_effects=tuple(self._source_effects),
            effect_relations=tuple(self._effect_relations),
            effect_lifecycle_events=tuple(self._effect_lifecycle_events),
        )
        if len(result.findings()) != len(self._findings):
            raise ValueError(
                "finish must capture all accumulated signals without loss"
            )
        return result
