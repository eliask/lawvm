"""The source-to-replay waist for an admitted Polish program.

This is intentionally a thin orchestration seam: parsing owns Polish surface
grammar, lowering owns typed canonical operations, and replay owns state
mutation.  It never reparses a clause after lowering and it returns every
intermediate account so callers can inspect residuals before publishing a
projection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lawvm.core.ir import IRNode
from lawvm.poland.amendatory import PLLoweredProgram, PLLoweringContext, lower_poland_program
from lawvm.poland.amendment_ast import PLAmendmentProgram, PLSourceClause, PLTargetRef
from lawvm.poland.amendment_parser import parse_poland_amendment_program
from lawvm.poland.dry_run import PLDryRunReport, dry_run_poland_operations
from lawvm.poland.replay import PLReplayResult, replay_poland_operations
from lawvm.poland.target_resolution import (
    PLTargetBindingResult,
    bind_poland_operation_targets,
)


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

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError("Polish compilation results cannot authorize replay")


def compile_poland_program(
    state: IRNode,
    clauses: tuple[PLSourceClause, ...] | list[PLSourceClause],
    *,
    source_work_id: str,
    target_work_id: str,
    context: PLLoweringContext | None = None,
    source_article: str = "",
    declared_scope: Optional[PLTargetRef] = None,
    strict: bool = False,
) -> PLCompilationResult:
    """Parse, lower, dry-run, and replay one ordered Polish source program."""

    if not isinstance(state, IRNode):
        raise TypeError("compile_poland_program state must be IRNode")
    if context is None:
        context = PLLoweringContext(
            source_work_id=source_work_id,
            target_work_id=target_work_id,
        )
    elif context.source_work_id != source_work_id or context.target_work_id != target_work_id:
        raise ValueError("lowering context identities must match the compilation identities")
    program = parse_poland_amendment_program(
        clauses,
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        source_article=source_article,
        declared_scope=declared_scope,
    )
    lowered = lower_poland_program(program, context)
    binding = bind_poland_operation_targets(state, lowered.operations)
    dry_run = dry_run_poland_operations(state, binding.operations)
    replay = replay_poland_operations(state, binding.operations, strict=strict)
    return PLCompilationResult(
        program=program,
        lowered=lowered,
        binding=binding,
        dry_run=dry_run,
        replay=replay,
    )


__all__ = ["PLCompilationResult", "POLAND_PIPELINE_SCHEMA", "compile_poland_program"]
