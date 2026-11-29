"""The source-to-replay waist for an admitted Polish program.

This is intentionally a thin orchestration seam: parsing owns Polish surface
grammar, lowering owns typed canonical operations, and replay owns state
mutation.  It never reparses a clause after lowering and it returns every
intermediate account so callers can inspect residuals before publishing a
projection.

A source clause whose temporal evidence is already ``PROVED`` is lowered with
the existing commencement adapter and attached to this same programme.  The
attachment does not seed replay and does not copy the proved date onto
operation ``effective``.
"""

from dataclasses import dataclass

from lawvm.core.ir import IRNode
from lawvm.core.temporal import TemporalEvent
from lawvm.poland.amendatory import PLLoweredProgram, PLLoweringContext, lower_poland_program
from lawvm.poland.amendment_ast import PLAmendmentProgram, PLSourceClause, PLTargetRef
from lawvm.poland.amendment_parser import parse_poland_amendment_program
from lawvm.poland.commencement import PLCommencementKind, PLCommencementRule, parse_poland_commencement_clause
from lawvm.poland.dry_run import PLDryRunReport, dry_run_poland_operations
from lawvm.poland.replay import PLReplayResult, replay_poland_operations
from lawvm.poland.target_resolution import (
    PLTargetBindingResult,
    bind_poland_operation_targets,
)
from lawvm.poland.temporal_evidence import (
    PLTemporalEvidenceDisposition,
    build_poland_temporal_evidence,
)
from lawvm.poland.temporal_lowering import lower_poland_commencement_event

POLAND_PIPELINE_SCHEMA = "lawvm.poland.pipeline.v1"


@dataclass(frozen=True, slots=True)
class PLCompilationResult:
    """Complete evidence account for one Polish source-program attempt."""

    program: PLAmendmentProgram
    lowered: PLLoweredProgram
    binding: PLTargetBindingResult
    dry_run: PLDryRunReport
    replay: PLReplayResult
    replay_authorized: bool = False
    temporal_events: tuple[TemporalEvent, ...] = ()

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError("Polish compilation results cannot authorize replay")
        events = tuple(self.temporal_events)
        if not all(isinstance(event, TemporalEvent) for event in events):
            raise TypeError("programme temporal events must be core TemporalEvent values")
        object.__setattr__(self, "temporal_events", events)


def _proved_commencement_rule(
    clause: PLSourceClause,
    *,
    publication_date: str,
) -> PLCommencementRule | None:
    """Return the evidence-owned rule only when the clause is already proved.

    Month-relative rules are not admitted here.  The temporal-evidence owner
    raises instead of returning ``PROVED`` for that kind, so the clause stays
    unpromoted rather than being lowered from the parser alone.
    """

    parsed = parse_poland_commencement_clause(clause.text, source_span=clause.span)
    if parsed.rule is None or parsed.rule.kind is PLCommencementKind.PUBLICATION_RELATIVE_MONTHS:
        return None
    evidence = build_poland_temporal_evidence(
        clause.text,
        source_span=clause.span,
        publication_date=publication_date,
    )
    if evidence.disposition is not PLTemporalEvidenceDisposition.PROVED:
        return None
    if evidence.rule is None:
        raise ValueError("proved temporal evidence lost its commencement rule")
    return evidence.rule


def _proved_commencement_events(
    clauses: tuple[PLSourceClause, ...] | list[PLSourceClause],
    *,
    source_work_id: str,
    target_work_id: str,
    publication_date: str,
    enacted_date: str,
) -> tuple[TemporalEvent, ...]:
    """Lower source clauses that temporal evidence has already marked proved."""

    if not isinstance(publication_date, str):
        raise TypeError("publication_date must be a string")
    events: list[TemporalEvent] = []
    for index, clause in enumerate(clauses):
        if not isinstance(clause, PLSourceClause):
            raise TypeError("commencement clauses must be PLSourceClause values")
        if clause.source_work_id != source_work_id or clause.target_work_id != target_work_id:
            raise ValueError("commencement clause identities must match the compilation identities")
        rule = _proved_commencement_rule(clause, publication_date=publication_date)
        if rule is None:
            continue
        lowered = lower_poland_commencement_event(
            rule,
            source_work_id=source_work_id,
            event_id=f"{source_work_id}:commencement:{index}",
            publication_date=publication_date,
            enacted_date=enacted_date,
        )
        if lowered.event is None:
            residual = lowered.residual
            rule_id = residual.rule_id if residual is not None else "POLAND.TEMPORAL.LOWER.MISSING_EVENT"
            reason = residual.reason if residual is not None else "proved commencement clause produced no event"
            raise ValueError(f"{rule_id}: proved commencement clause did not lower; {reason}")
        events.append(lowered.event)
    return tuple(events)


def compile_poland_program(
    state: IRNode,
    clauses: tuple[PLSourceClause, ...] | list[PLSourceClause],
    *,
    source_work_id: str,
    target_work_id: str,
    context: PLLoweringContext | None = None,
    source_article: str = "",
    declared_scope: PLTargetRef | None = None,
    strict: bool = False,
    publication_date: str = "",
    commencement_clauses: tuple[PLSourceClause, ...] | list[PLSourceClause] = (),
) -> PLCompilationResult:
    """Parse, lower, dry-run, and replay one ordered Polish source program.

    ``commencement_clauses`` are source units that are not amendment
    instructions.  Only a clause whose temporal evidence is already ``PROVED``
    becomes a core ``TemporalEvent`` on this programme.  Unproved clauses and
    metadata dates are not copied onto ``context.effective_date`` or onto
    replay.
    """

    program = parse_poland_amendment_program(
        clauses,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_article=source_article,
        declared_scope=declared_scope,
        target_metadata={},
    )
    return _compile_parsed_poland_program(
        state, program, context=context, strict=strict,
        publication_date=publication_date, commencement_clauses=commencement_clauses,
    )


def _compile_parsed_poland_program(
    state: IRNode,
    program: PLAmendmentProgram,
    *,
    context: PLLoweringContext | None,
    strict: bool,
    publication_date: str,
    commencement_clauses: tuple[PLSourceClause, ...] | list[PLSourceClause],
) -> PLCompilationResult:
    if not isinstance(state, IRNode):
        raise TypeError("compile_poland_program state must be IRNode")
    source_work_id = program.source_work_id
    target_work_id = program.target_work_id
    if context is None:
        context = PLLoweringContext(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
        )
    elif context.source_work_id != source_work_id or context.target_work_id != target_work_id:
        raise ValueError("lowering context identities must match the compilation identities")
    lowered = lower_poland_program(program, context)
    binding = bind_poland_operation_targets(state, lowered.operations)
    dry_run = dry_run_poland_operations(state, binding.operations)
    replay = replay_poland_operations(state, binding.operations, strict=strict)
    temporal_events = _proved_commencement_events(
        commencement_clauses,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        publication_date=publication_date,
        enacted_date=context.enacted_date,
    )
    return PLCompilationResult(
        program=program,
        lowered=lowered,
        binding=binding,
        dry_run=dry_run,
        replay=replay,
        temporal_events=temporal_events,
    )


__all__ = ["PLCompilationResult", "POLAND_PIPELINE_SCHEMA", "compile_poland_program"]
