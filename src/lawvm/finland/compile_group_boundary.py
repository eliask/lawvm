"""Typed boundary for compiling one Finland amendment target group."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Optional, Set

from lawvm.core.compile_result import StrictProfile
from lawvm.core.elaboration_context import ReplayLookups, TargetUnitKind
from lawvm.core.phase_result import PhaseResult
from lawvm.finland.compile_group_scope_recovery import (
    CompileGroupScopeRecoveryResult,
)
from lawvm.finland.compile_group_observation import (
    FinlandCompileGroupObservationContext,
    FinlandCompileGroupTerminalObserver,
)
from lawvm.finland.ops import AmendmentOp, ReplayProfile
from lawvm.finland.sparse_tail_claims import SparseOmissionTailClaim
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.standalone_targets import StandaloneSectionTarget
from lawvm.finland.statute import ReplayState

if TYPE_CHECKING:
    from lawvm.finland.amendment_member_admission import FinlandMemberAdmissionAccount
    from lawvm.finland.amendment_member_apply import FinlandMemberApplyAccount
    from lawvm.finland.amendment_member_effect import (
        FinlandAmendmentMemberEffectPopulation,
        FinlandMemberEffectCompileInputs,
    )
    from lawvm.finland.scope import SourceDescendantScopeParse


@dataclass(frozen=True, slots=True)
class CompileGroupRequest:
    """Semantic inputs for compiling one same-target amendment group."""

    master: ReplayState
    target_unit_kind: TargetUnitKind
    target_norm: str
    target_chapter: Optional[str]
    target_part: Optional[str]
    group_ops: List[AmendmentOp]
    standalone_section_targets: Set[str]
    inserted_chapter_labels: Set[str]
    source_model: AmendmentSourceModel
    johto: str
    profile: ReplayProfile
    strict_profile: Optional[StrictProfile]
    foreign_scoped_standalone_section_targets: Set[str]
    foreign_scoped_replace_section_targets: Set[str]
    foreign_scoped_descendant_section_targets: Set[str] = field(default_factory=set)
    foreign_scoped_replace_section_target_scopes: frozenset[StandaloneSectionTarget] = frozenset()
    sparse_omission_tail_claims: tuple[SparseOmissionTailClaim, ...] = ()
    lookups: Optional[ReplayLookups] = None
    amendment_group_ops: tuple[AmendmentOp, ...] = ()
    source_descendant_scope_parse: "SourceDescendantScopeParse | None" = None
    # The amendment compiler may already have run this exact typed recovery
    # for shadow-pruning ownership.  Reuse only that same unsplit group
    # result; split subgroups leave this unset and recompute locally.
    scope_recovery: PhaseResult[CompileGroupScopeRecoveryResult] | None = None
    # Explicit, detached observation context.  It contains only source/group
    # correlation facts and never carries amendment operations or live state.
    observation_context: FinlandCompileGroupObservationContext | None = None
    member_effect_inputs: "FinlandMemberEffectCompileInputs | None" = None


@dataclass(frozen=True, slots=True)
class CompileGroupSinks:
    """Mutable artifact channels for compiling one same-target group."""

    compiled_ops_out: Optional[List[Dict[str, object]]] = None
    terminal_observer: FinlandCompileGroupTerminalObserver | None = None
    member_effect_populations_out: Optional[
        list["FinlandAmendmentMemberEffectPopulation"]
    ] = None
    member_admission_accounts_out: Optional[
        list["FinlandMemberAdmissionAccount"]
    ] = None
    member_apply_accounts_out: Optional[list["FinlandMemberApplyAccount"]] = None
