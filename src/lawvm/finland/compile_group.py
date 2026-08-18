"""Compile one Finland amendment target group through staged contracts."""

from __future__ import annotations

from typing import Any, cast

from lawvm.core.elaboration_context import snapshot_replay_lookups, snapshot_target_context
from lawvm.core.phase_result import Finding, PhaseResult
from lawvm.finland.compile_group_boundary import CompileGroupRequest, CompileGroupSinks
from lawvm.finland.compile_group_observation import (
    FinlandCompileGroupTerminalCode,
    emit_group_terminal,
)
from lawvm.finland.compile_group_elaboration import ElaborateGroupRequest, elaborate_group
from lawvm.finland.compile_group_lowering import LowerGroupRequest, LowerGroupSinks, lower_group
from lawvm.finland.compile_group_scope_recovery import (
    CompileGroupScopeRecoveryRequest,
    resolve_compile_group_scope_recovery,
)
from lawvm.finland.compile_group_surface import BuildGroupSurfaceRequest, build_group_surface
from lawvm.finland.ops import ResolvedOp

_PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION = (
    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION"
)
_PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED = (
    "ELAB.PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED"
)


def _emit_observation_terminal(
    request: CompileGroupRequest,
    sinks: CompileGroupSinks,
    code: FinlandCompileGroupTerminalCode,
    findings: tuple[Finding, ...],
) -> None:
    context = request.observation_context
    observer = sinks.terminal_observer
    if context is None or observer is None:
        return
    emit_group_terminal(
        context=context,
        observer=observer,
        code=code,
        findings=findings,
    )


def compile_group_typed(
    request: CompileGroupRequest,
    sinks: CompileGroupSinks | None = None,
) -> PhaseResult[list[ResolvedOp]]:
    """Compile one same-target group of amendment ops into ResolvedOps."""
    sinks = sinks or CompileGroupSinks()
    observation_context = request.observation_context
    observation_observer = sinks.terminal_observer
    observation_supported = (
        observation_context is not None
        and observation_observer is not None
        and observation_context.profile_applicable
    )
    if (
        observation_context is not None
        and observation_observer is not None
        and not observation_supported
    ):
        _emit_observation_terminal(
            request,
            sinks,
            FinlandCompileGroupTerminalCode.PROFILE_NOT_APPLICABLE,
            (),
        )
    master = request.master
    target_unit_kind = request.target_unit_kind
    target_norm = request.target_norm
    target_chapter = request.target_chapter
    target_part = request.target_part
    group_ops = request.group_ops
    standalone_section_targets = request.standalone_section_targets
    inserted_chapter_labels = request.inserted_chapter_labels
    source_model = request.source_model
    johto = request.johto
    profile = request.profile
    strict_profile = request.strict_profile
    foreign_scoped_standalone_section_targets = set(
        request.foreign_scoped_standalone_section_targets
    )
    foreign_scoped_replace_section_targets = set(
        request.foreign_scoped_replace_section_targets
    )
    foreign_scoped_descendant_section_targets = set(
        request.foreign_scoped_descendant_section_targets
    )
    foreign_scoped_replace_section_target_scopes = frozenset(
        request.foreign_scoped_replace_section_target_scopes
    )
    sparse_omission_tail_claims = request.sparse_omission_tail_claims
    compiled_ops_out = sinks.compiled_ops_out

    recovery_result = request.scope_recovery
    if recovery_result is None:
        recovery_result = resolve_compile_group_scope_recovery(
            CompileGroupScopeRecoveryRequest(
                master=master,
                target_unit_kind=target_unit_kind,
                target_norm=target_norm,
                target_chapter=target_chapter,
                target_part=target_part,
                group_ops=group_ops,
                inserted_chapter_labels=inserted_chapter_labels,
                source_model=source_model,
                johto=johto,
                strict_profile=strict_profile,
                amendment_group_ops=request.amendment_group_ops,
            )
        )
    recovery = recovery_result.output
    compile_findings = recovery_result.findings()
    if recovery.blocked:
        if observation_supported:
            _emit_observation_terminal(
                request,
                sinks,
                FinlandCompileGroupTerminalCode.SCOPE_RECOVERY_WITHHELD,
                compile_findings,
            )
        return PhaseResult(output=[], findings=compile_findings)

    lookups = request.lookups if request.lookups is not None else snapshot_replay_lookups(cast(Any, master))
    target_ctx = snapshot_target_context(
        cast(Any, master),
        target_unit_kind,
        target_norm,
        recovery.effective_target_chapter,
        lookups,
        target_part=recovery.effective_target_part,
    )

    surface_result = build_group_surface(
        BuildGroupSurfaceRequest(
            group_ops=recovery.group_ops,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=recovery.surface_target_chapter,
            target_part=recovery.surface_target_part,
            source_model=source_model,
            replay_profile=profile,
            sparse_omission_tail_claims=sparse_omission_tail_claims,
            amendment_group_ops=request.amendment_group_ops,
        )
    )

    profile_structure_findings = tuple(
        Finding(
            kind=_PAIRED_EXPRESSION_OPERATION_STRUCTURE_REQUIRED,
            role="obligation",
            stage="_build_group_surface",
            detail={
                **dict(finding.detail),
                "source_finding_kind": _PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION,
                "replay_profile_mode": profile.mode,
                "strict_disposition": "block_profile_bound_replay_until_structure_is_proved",
            },
            source_statute=finding.source_statute,
            blocking=True,
        )
        for finding in surface_result.findings()
        if (
            finding.kind == _PAIRED_EXPRESSION_OPERATION_STRUCTURE_PROJECTION
            # A proved projection is the typed source/elaboration proof that
            # the paired payload has been carried onto the FI operation
            # structure.  Promote only an unresolved projection to a blocking
            # profile obligation; treating the proof itself as a rejection
            # manufactures one canonical-op residual for every successful
            # FI–SV projection.
            and finding.detail.get("projection_status") != "proved"
        )
    )

    elab_result = elaborate_group(
        ElaborateGroupRequest(
            target_ctx=target_ctx,
            lookups=lookups,
            group_surface=surface_result.output,
            group_ops=recovery.group_ops,
            standalone_section_targets=standalone_section_targets,
            foreign_scoped_standalone_section_targets=foreign_scoped_standalone_section_targets,
            foreign_scoped_descendant_section_targets=foreign_scoped_descendant_section_targets,
            foreign_scoped_replace_section_targets=foreign_scoped_replace_section_targets,
            foreign_scoped_replace_section_target_scopes=foreign_scoped_replace_section_target_scopes,
            effective_target_part=recovery.effective_target_part,
            source_model=source_model,
            johto=johto,
            profile=profile,
            strict_profile=strict_profile,
            sparse_omission_tail_claims=sparse_omission_tail_claims,
        )
    )
    elaborated = elab_result.output
    if elaborated.was_filtered or not elaborated.group_ops:
        if observation_supported:
            _emit_observation_terminal(
                request,
                sinks,
                FinlandCompileGroupTerminalCode.UNACCOUNTED_GROUP_MEMBERS,
                (
                    surface_result.findings()
                    + profile_structure_findings
                    + elab_result.findings()
                    + compile_findings
                ),
            )
        return PhaseResult(
            output=[],
            findings=(
                surface_result.findings()
                + profile_structure_findings
                + elab_result.findings()
                + compile_findings
            ),
        )

    member_effect_payload_nodes: dict[str, Any] = {}
    if request.member_effect_inputs is not None:
        from lawvm.finland.amendment_member_effect import SEEDED_MEMBER_LABELS

        for label in SEEDED_MEMBER_LABELS:
            lookup = request.source_model.lookup_payload_ir("section", label)
            if lookup.lookup_status == "unique" and lookup.payload_ir is not None:
                member_effect_payload_nodes[label] = lookup.payload_ir
    lower_result = lower_group(
        LowerGroupRequest(
            target_ctx=target_ctx,
            elaborated=elaborated,
            master=master,
            lookups=lookups,
            source_descendant_scope_parse=request.source_descendant_scope_parse,
            member_effect_inputs=request.member_effect_inputs,
            member_effect_payload_nodes=member_effect_payload_nodes or None,
            member_effect_source_bytes=(
                request.source_model.source_bytes
                if request.member_effect_inputs is not None
                else None
            ),
        ),
        LowerGroupSinks(
            compiled_ops_out=compiled_ops_out,
            member_effect_populations_out=sinks.member_effect_populations_out,
            member_admission_accounts_out=sinks.member_admission_accounts_out,
            member_apply_accounts_out=sinks.member_apply_accounts_out,
        ),
    )

    return PhaseResult(
        output=lower_result.output,
        findings=(
            surface_result.findings()
            + profile_structure_findings
            + elab_result.findings()
            + lower_result.findings()
            + compile_findings
        ),
    )


_compile_group_typed = compile_group_typed
