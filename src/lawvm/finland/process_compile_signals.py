"""Projection of compile-amendment PhaseResult signals for ``process_muutoslaki``."""

from dataclasses import dataclass, replace
from collections.abc import Callable

from lawvm.core.effect_lifecycle import (
    EffectLifecycleEvent,
    EffectRef,
    EffectRelation,
    append_unique_effect_lifecycle_events,
    append_unique_effect_refs,
    append_unique_effect_relations,
)
from lawvm.core.compile_result import SourcePathology
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.core.provenance import OperationSource
from lawvm.core.temporal import (
    TemporalEvent,
    TemporalEventBindingMode,
    TemporalScope,
)
from lawvm.finland.ops import ResolvedOp
from lawvm.finland.process_temporal_authority import AmendmentTemporalAuthority
from lawvm.finland.statute_id import StatuteIdError, require_year_major
from lawvm.finland.temporal_rewrites import _normalize_frontend_temporal_events

RecordProcessFinding = Callable[..., Finding]
FI_TYPED_AMENDMENT_COMMENCEMENT_EVENT_RULE_ID = (
    "fi.typed_fixed_entry_into_force.operation_group.v1"
)


class TypedAmendmentCommencementEventLoweringError(ValueError):
    """A typed fixed authority cannot bind its exact canonical operation group."""


def _equivalent_commencement_semantics(
    left: TemporalEvent,
    right: TemporalEvent,
) -> bool:
    """Compare executable commencement meaning, excluding carrier provenance."""

    left_activation = left.activation_rule
    right_activation = right.activation_rule
    return (
        left.kind == right.kind
        and left.binding_mode is right.binding_mode
        and left.group_id == right.group_id
        and left.scope == right.scope
        and left.effective == right.effective
        and left.expires == right.expires
        and left.target_operation == right.target_operation
        and (
            left_activation is None
            and right_activation is None
            or (
                left_activation is not None
                and right_activation is not None
                and left_activation.kind == right_activation.kind
                and left_activation.effective_date
                == right_activation.effective_date
                and left_activation.condition_ref
                == right_activation.condition_ref
            )
        )
    )


def lower_typed_amendment_commencement_event(
    authority: AmendmentTemporalAuthority,
    *,
    amendment_id: str,
    target_statute: str,
    resolved: tuple[ResolvedOp, ...],
) -> TemporalEvent | None:
    """Lower one byte-qualified law-wide fixed date onto its FI op group."""

    if type(authority) is not AmendmentTemporalAuthority:
        raise TypeError("authority must be exactly AmendmentTemporalAuthority")
    if type(amendment_id) is not str or not amendment_id:
        raise TypeError("amendment_id must be exact non-empty str")
    if type(target_statute) is not str or not target_statute:
        raise TypeError("target_statute must be exact non-empty str")
    if type(resolved) is not tuple or any(
        type(item) is not ResolvedOp for item in resolved
    ):
        raise TypeError("resolved must be an exact tuple of ResolvedOp values")

    try:
        live_authority = replace(authority)
    except (TypeError, ValueError) as error:
        raise TypedAmendmentCommencementEventLoweringError(
            "typed amendment temporal authority no longer validates"
        ) from error
    fixed = live_authority.fixed_entry_into_force_authority
    trigger = live_authority.cross_source_commencement_trigger
    if fixed is None and trigger is None:
        return None
    if fixed is not None:
        try:
            admitted = replace(fixed)
        except (TypeError, ValueError) as error:
            raise TypedAmendmentCommencementEventLoweringError(
                "fixed entry-into-force authority no longer validates"
            ) from error
        if (
            admitted != fixed
            or admitted.source_ref != amendment_id
        ):
            raise TypedAmendmentCommencementEventLoweringError(
                "fixed authority does not bind this amendment"
            )
        event_source_ref = amendment_id
    else:
        if trigger is None:
            raise AssertionError("invariant violated: trigger is not None")
        try:
            admitted = replace(trigger)
        except (TypeError, ValueError) as error:
            raise TypedAmendmentCommencementEventLoweringError(
                "cross-source commencement trigger no longer validates"
            ) from error
        if (
            admitted != trigger
            or admitted.target_statute_id != amendment_id
        ):
            raise TypedAmendmentCommencementEventLoweringError(
                "cross-source trigger does not bind this amendment"
            )
        event_source_ref = admitted.trigger_source_ref
    if (
        live_authority.effective_date != admitted.effective_date
        or live_authority.primary_activation_rule != admitted.activation_rule
        or live_authority.typed_contingent
    ):
        raise TypedAmendmentCommencementEventLoweringError(
            "admitted authority does not bind the exact fixed date"
        )

    group_id = f"finland-johto:{amendment_id}"
    if not resolved:
        return None
    if any(
        item.resolved_source_statute != amendment_id
        or (
            bool(item.op.source_statute)
            and item.op.source_statute
            != item.resolved_source_statute
        )
        or (
            item.resolved_op_source is not None
            and item.resolved_op_source.statute_id
            != item.resolved_source_statute
        )
        or (
            item.op.lo is not None
            and (
                item.resolved_op_source is None
                or item.op.lo.source is None
                or item.op.lo.source.statute_id
                != item.resolved_source_statute
            )
        )
        for item in resolved
    ):
        raise TypedAmendmentCommencementEventLoweringError(
            "FI amendment operation group contains a foreign or unstamped member"
        )

    effective = admitted.effective_date.isoformat()
    return TemporalEvent(
        event_id=f"fi-temporal:{group_id}:commence",
        kind="commence",
        scope=TemporalScope(target_statute=target_statute),
        effective=effective,
        source=OperationSource(
            statute_id=event_source_ref,
            effective=effective,
            raw_text=admitted.clause_text,
            source_anchor=admitted.source_anchor,
        ),
        activation_rule=admitted.activation_rule,
        group_id=group_id,
        target_operation=None,
        binding_mode=TemporalEventBindingMode.OPERATION_GROUP,
    )


@dataclass(slots=True)
class ProcessCompileSignalsContext:
    amendment_id: str
    parent_id: str
    resolved: list[ResolvedOp]
    compile_result: PhaseResult[list[ResolvedOp]]
    temporal_authority: AmendmentTemporalAuthority
    amendment_temporal_events: list[TemporalEvent]
    source_effects: list[EffectRef]
    effect_relations: list[EffectRelation]
    effect_lifecycle_events: list[EffectLifecycleEvent]
    source_pathologies: list[SourcePathology]
    elaboration_observations: list[dict[str, object]]
    sparse_slot_bindings: list[dict[str, object]]
    sparse_leftovers: list[dict[str, object]]
    process_findings: list[Finding]
    record_finding: RecordProcessFinding

    def __post_init__(self) -> None:
        try:
            canonical_parent_id = require_year_major(self.parent_id)
        except StatuteIdError as error:
            raise TypedAmendmentCommencementEventLoweringError(
                "process compile-signals parent_id must be the canonical "
                "non-empty engine year/num work identity"
            ) from error
        if canonical_parent_id != self.parent_id:
            raise TypedAmendmentCommencementEventLoweringError(
                "process compile-signals parent_id must be exact trimmed "
                "canonical engine year/num work identity"
            )

    def project(self) -> None:
        temporal_events = _normalize_frontend_temporal_events(
            self.compile_result.temporal_events,
            amendment_id=self.amendment_id,
            target_statute=self.parent_id,
        )
        self.amendment_temporal_events.extend(temporal_events)
        self._promote_typed_amendment_commencement()
        append_unique_effect_refs(
            self.source_effects,
            self.compile_result.source_effects,
            subject="process compile result projection",
        )
        append_unique_effect_relations(
            self.effect_relations,
            self.compile_result.effect_relations,
            subject="process compile result projection",
        )
        append_unique_effect_lifecycle_events(
            self.effect_lifecycle_events,
            self.compile_result.effect_lifecycle_events,
            subject="process compile result projection",
        )
        self._cover_temporal_coverage()
        self._project_observations()
        self._project_obligations_and_violations()

    def _promote_typed_amendment_commencement(self) -> None:
        event = lower_typed_amendment_commencement_event(
            self.temporal_authority,
            amendment_id=self.amendment_id,
            target_statute=self.parent_id,
            resolved=tuple(self.resolved),
        )
        if event is None:
            return
        fixed = self.temporal_authority.fixed_entry_into_force_authority
        trigger = self.temporal_authority.cross_source_commencement_trigger
        admitted = fixed if fixed is not None else trigger
        if admitted is None:
            raise AssertionError("invariant violated: admitted is not None")
        existing = tuple(
            candidate
            for candidate in self.amendment_temporal_events
            if candidate.kind == "commence"
            and candidate.group_id == event.group_id
        )
        equivalent = tuple(
            candidate
            for candidate in existing
            if _equivalent_commencement_semantics(candidate, event)
        )
        conflicting = tuple(
            candidate
            for candidate in existing
            if not _equivalent_commencement_semantics(candidate, event)
        )
        if equivalent:
            self.amendment_temporal_events[:] = [
                candidate
                for candidate in self.amendment_temporal_events
                if candidate not in equivalent
            ]
            self.amendment_temporal_events.append(event)
        else:
            self.amendment_temporal_events.append(event)
        detail = {
            "rule_id": FI_TYPED_AMENDMENT_COMMENCEMENT_EVENT_RULE_ID,
            "event_id": event.event_id,
            "group_id": event.group_id or "",
            "target_statute": event.scope.target_statute,
            "effective_date": event.effective,
            "source_locator": (
                fixed.source_locator
                if fixed is not None
                else trigger.trigger_source_provision_ref
                if trigger is not None
                else ""
            ),
            "source_anchor": admitted.source_anchor.as_jsonable(),
        }
        if conflicting:
            self.record_finding(
                kind="TIME.CONFLICTING_EFFECTIVE_DATE_AUTHORITY",
                role="obligation",
                blocking=True,
                message=(
                    "The qualified law-wide commencement conflicts with an "
                    "existing event for the same canonical operation group."
                ),
                source_statute=self.amendment_id,
                detail={
                    **detail,
                    "conflicting_event_ids": tuple(
                        candidate.event_id for candidate in conflicting
                    ),
                    "conflicting_effective_dates": tuple(
                        candidate.effective for candidate in conflicting
                    ),
                },
            )
            return
        self.record_finding(
            kind=(
                "TIME.TYPED_COMMENCEMENT_EVENT_DUPLICATE_EQUIVALENT"
                if equivalent
                else "TIME.TYPED_COMMENCEMENT_EVENT_PROMOTED"
            ),
            role="observation",
            blocking=False,
            message=(
                "An equivalent typed commencement event already owns the "
                "canonical operation group."
                if equivalent
                else "Byte-qualified law-wide commencement was lowered onto "
                "the canonical operation group."
            ),
            source_statute=self.amendment_id,
            detail=detail,
        )

    def _cover_temporal_coverage(self) -> None:
        """Emit bounded, non-blocking telemetry for missing johto-level temporal coverage."""
        fi_johto_prefix = "finland-johto:"

        structural_groups: set[str] = set()
        for op in self.resolved:
            source_statute_for_group = (
                op.resolved_source_statute
                or op.op.source_statute
                or self.amendment_id
            )
            structural_groups.add(f"{fi_johto_prefix}{source_statute_for_group}")

        temporal_groups: set[str] = set()
        for event in self.amendment_temporal_events:
            group_id = event.group_id or ""
            source_statute = (
                event.source.statute_id
                if event.source is not None
                else ""
            )
            if (
                group_id.startswith(fi_johto_prefix)
                and event.kind == "commence"
                and event.binding_mode
                is TemporalEventBindingMode.OPERATION_GROUP
                and event.scope.target_statute
                == self.parent_id
                and source_statute
                == group_id.removeprefix(fi_johto_prefix)
            ):
                temporal_groups.add(group_id)

        missing_groups = tuple(sorted(structural_groups - temporal_groups))
        if not structural_groups or not missing_groups:
            return

        self.record_finding(
            kind="TIME.TRIGGER_COVERAGE_INCOMPLETE",
            role="obligation",
            blocking=True,
            message=(
                "Temporal authority is missing for one or more Finland johto-grouped "
                "structural operations and will remain a migration fallback for this "
                "compile path."
            ),
            source_statute=self.amendment_id,
            detail={
                "coverage_prefix": fi_johto_prefix,
                "missing_group_ids": list(missing_groups),
                "structural_group_count": len(structural_groups),
                "temporal_group_count": len(temporal_groups),
            },
        )

    def _project_observations(self) -> None:
        _project_compile_result_observations(
            compile_result=self.compile_result,
            source_pathologies=self.source_pathologies,
            sparse_slot_bindings=self.sparse_slot_bindings,
            elaboration_observations=self.elaboration_observations,
        )

    def _project_obligations_and_violations(self) -> None:
        _project_compile_result_obligations_and_violations(
            compile_result=self.compile_result,
            sparse_leftovers=self.sparse_leftovers,
            process_findings=self.process_findings,
            record_finding=self.record_finding,
        )


def _project_compile_result_observations(
    *,
    compile_result: PhaseResult[list[ResolvedOp]],
    source_pathologies: list[SourcePathology],
    sparse_slot_bindings: list[dict[str, object]],
    elaboration_observations: list[dict[str, object]],
) -> None:
    for finding in compile_result.findings():
        if finding.role == "observation" and finding.kind == "ELAB.SOURCE_PATHOLOGY":
            detail = dict(finding.detail)
            if "target_kind" in detail:
                detail = dict(detail)
                detail.pop("target_kind", None)
            source_pathologies.append(
                SourcePathology.from_internal_detail(
                    source_statute=finding.source_statute,
                    detail=detail,
                )
            )
        elif finding.role == "observation" and finding.kind == "ELAB.SPARSE_SLOT_BINDING":
            sparse_slot_bindings.append(dict(finding.detail))
        elif (
            finding.role == "observation"
            and finding.kind not in (
                "ELAB.SOURCE_PATHOLOGY",
                "ELAB.SPARSE_SLOT_BINDING",
                "ELAB.MISSING_PAYLOAD_SURFACE",
            )
        ):
            # Keep the finding's typed identity on the compatibility
            # observation carrier.  A few compile observations (notably
            # ``ELAB.REJECTED_OPERATION``) use a FailedOp detail as their
            # witness, and that detail intentionally does not duplicate
            # the finding kind/stage/source.  Projecting only the detail
            # therefore made the observation disappear at the next seam
            # (ProcessResultBuilder skips rows without ``kind``), even
            # though the paired strict obligation remained visible.
            source_statute = finding.source_statute or str(
                finding.detail.get("source_statute") or ""
            )
            elaboration_observations.append(
                {
                    **dict(finding.detail),
                    "kind": finding.kind,
                    "stage": finding.stage,
                    "source_statute": source_statute,
                }
            )


def _project_compile_result_obligations_and_violations(
    *,
    compile_result: PhaseResult[list[ResolvedOp]],
    sparse_leftovers: list[dict[str, object]],
    process_findings: list[Finding],
    record_finding: RecordProcessFinding,
) -> None:
    for finding in compile_result.findings():
        if finding.role == "violation":
            # Carry compile-rail violations verbatim; re-wrapping through
            # record_finding would rewrite their role and lose provenance.
            process_findings.append(finding)
            continue
        if finding.role != "obligation":
            continue
        if finding.kind == "ELAB.SPARSE_PAYLOAD_LEFTOVER" and not finding.blocking:
            sparse_leftovers.append(dict(finding.detail))
        elif finding.blocking:
            detail = dict(finding.detail)
            # The compile finding owns source attribution on its typed
            # carrier.  Rejected-operation details carry the FailedOp
            # witness (``amendment_id``), not a duplicate
            # ``source_statute`` field; consulting the detail alone would
            # turn a real strict receipt into an unattributed process
            # finding.
            source_statute = finding.source_statute or str(
                detail.get("source_statute") or ""
            )
            record_finding(
                kind=finding.kind,
                message=str(detail.get("message", "")),
                source_statute=source_statute,
                detail={k: v for k, v in detail.items() if k not in ("message", "source_statute")},
            )


def project_process_compile_signals_without_temporal_authority(
    *,
    amendment_id: str,
    parent_id: str,
    compile_result: PhaseResult[list[ResolvedOp]],
    source_effects: list[EffectRef],
    effect_relations: list[EffectRelation],
    effect_lifecycle_events: list[EffectLifecycleEvent],
    source_pathologies: list[SourcePathology],
    elaboration_observations: list[dict[str, object]],
    sparse_slot_bindings: list[dict[str, object]],
    sparse_leftovers: list[dict[str, object]],
    process_findings: list[Finding],
    record_finding: RecordProcessFinding,
) -> tuple[TemporalEvent, ...]:
    """Project compile findings under original-operation capture refusal.

    Normalizes compile temporal events for returned refusal custody, but does
    not append them onto the executable amendment stream, does not promote
    typed commencement, and does not synthesize temporal-coverage findings.
    Nonempty compile effect/ref/relation/lifecycle carriers under this
    refusal route are a STOP — do not silently admit them.
    """
    if (
        compile_result.source_effects
        or compile_result.effect_relations
        or compile_result.effect_lifecycle_events
    ):
        raise RuntimeError(
            "FI_ORIGINAL_OPERATION_CAPTURE_REFUSAL_NONEMPTY_COMPILE_EFFECT_"
            "CARRIERS: refusal continuation found nonempty compile effect "
            "carriers; revise ownership before admitting them"
        )
    try:
        canonical_parent_id = require_year_major(parent_id)
    except StatuteIdError as error:
        raise TypedAmendmentCommencementEventLoweringError(
            "process compile-signals parent_id must be the canonical "
            "non-empty engine year/num work identity"
        ) from error
    if canonical_parent_id != parent_id:
        raise TypedAmendmentCommencementEventLoweringError(
            "process compile-signals parent_id must be exact trimmed "
            "canonical engine year/num work identity"
        )
    refused_temporal_events = _normalize_frontend_temporal_events(
        compile_result.temporal_events,
        amendment_id=amendment_id,
        target_statute=parent_id,
    )
    # Empty under the empty-op refusal premise; append keeps the ordinary
    # conservation shape without admitting a nonempty executable carrier.
    append_unique_effect_refs(
        source_effects,
        compile_result.source_effects,
        subject="process compile result projection",
    )
    append_unique_effect_relations(
        effect_relations,
        compile_result.effect_relations,
        subject="process compile result projection",
    )
    append_unique_effect_lifecycle_events(
        effect_lifecycle_events,
        compile_result.effect_lifecycle_events,
        subject="process compile result projection",
    )
    _project_compile_result_observations(
        compile_result=compile_result,
        source_pathologies=source_pathologies,
        sparse_slot_bindings=sparse_slot_bindings,
        elaboration_observations=elaboration_observations,
    )
    _project_compile_result_obligations_and_violations(
        compile_result=compile_result,
        sparse_leftovers=sparse_leftovers,
        process_findings=process_findings,
        record_finding=record_finding,
    )
    return tuple(refused_temporal_events)
