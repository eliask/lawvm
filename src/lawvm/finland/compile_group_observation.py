"""Opt-in, non-authorizing observations at the Finland group boundary.

This seam records only the stable source and target facts that exist before
payload elaboration can establish a source-effect owner.  It deliberately
does not retain amendment operations, source trees, live-state nodes, member
identity, or an execution decision.  A later source-effect owner may consume
these terminals, but this observer cannot authorize replay.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol
from collections.abc import Iterable

from lawvm.core.ir import LegalOperation
from lawvm.core.phase_result import Finding
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.target_scope import TargetUnitKind
from lawvm.finland.helpers import _norm_num_token
from lawvm.finland.ops import AmendmentOp, OpType

_GROUP_LABEL_NON_WORD_RE = compile_classifier_regex(
    r"[^\d\w]",
    classifier_id="fi.compile_group_observation.group_label_non_word_re",
)


class FinlandCompileGroupObservationProfile(StrEnum):
    """Private profiles that may request group-boundary observations."""

    EXACT_SECTION_REPLACE = "exact_section_replace"


class FinlandCompileGroupIdentityStatus(StrEnum):
    """Identity state at the pre-source-effect group boundary."""

    NOT_COMPUTED = "not_computed"


class FinlandCompileGroupProfileStatus(StrEnum):
    """Whether the requested exact-section profile applies to this group."""

    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"


class FinlandCompileGroupTerminalCode(StrEnum):
    """Closed group-level terminals emitted by the opt-in observer."""

    SCOPE_RECOVERY_WITHHELD = "scope_recovery_withheld"
    UNACCOUNTED_GROUP_MEMBERS = "unaccounted_group_members"
    PROFILE_NOT_APPLICABLE = "profile_not_applicable"


@dataclass(frozen=True, slots=True)
class FinlandCompileGroupObservationContext:
    """Stable correlation facts available before source-effect ownership.

    The identity status is intentionally not a claim about an amendment
    member.  In particular, this carrier contains no operation id, list
    position, ordinal, Python identity, payload, or source text.

    This private observer is intentionally a shape-generic, non-authorizing
    exact whole-section ``REPLACE`` probe.  It does not establish or
    canonicalize a source-effect population; a later source-effect owner
    remains responsible for the bounded Finland sections 3 and 4 family.
    """

    source_ref: str
    target_unit_kind: TargetUnitKind
    target_norm: str
    target_chapter: str | None
    target_part: str | None
    profile: FinlandCompileGroupObservationProfile
    profile_status: FinlandCompileGroupProfileStatus
    identity_status: FinlandCompileGroupIdentityStatus = (
        FinlandCompileGroupIdentityStatus.NOT_COMPUTED
    )

    def __post_init__(self) -> None:
        if not self.source_ref.strip():
            raise ValueError("group observation source_ref must be non-empty")
        if not self.target_norm.strip():
            raise ValueError("group observation target_norm must be non-empty")
        if self.profile is not FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE:
            raise ValueError("unsupported group observation profile")
        if self.target_unit_kind not in {"section", "chapter", "part"}:
            raise ValueError(
                "group observation target_unit_kind must be section, chapter, or part"
            )
        if self.identity_status is not FinlandCompileGroupIdentityStatus.NOT_COMPUTED:
            raise ValueError("group observation identity must remain not_computed")

    @property
    def profile_applicable(self) -> bool:
        """Return whether the exact-section profile selected this group."""

        return self.profile_status is FinlandCompileGroupProfileStatus.APPLICABLE


@dataclass(frozen=True, slots=True)
class FinlandCompileGroupFindingReference:
    """Stable reference to a finding without retaining its mutable detail."""

    kind: str
    stage: str
    blocking: bool

    def __post_init__(self) -> None:
        if not self.kind.strip() or not self.stage.strip():
            raise ValueError("finding references require kind and stage")


@dataclass(frozen=True, slots=True)
class FinlandCompileGroupTerminalObservation:
    """One non-authorizing terminal for one observed group invocation."""

    context: FinlandCompileGroupObservationContext
    code: FinlandCompileGroupTerminalCode
    finding_refs: tuple[FinlandCompileGroupFindingReference, ...]


class FinlandCompileGroupTerminalObserver(Protocol):
    """Sink for detached group terminals supplied by an explicit caller."""

    def record_terminal(self, terminal: FinlandCompileGroupTerminalObservation) -> None:
        """Retain one detached terminal observation."""


@dataclass(frozen=True, slots=True)
class FinlandCompileGroupObservationRequest:
    """Explicit private request for the group-boundary observation profile."""

    profile: FinlandCompileGroupObservationProfile
    observer: FinlandCompileGroupTerminalObserver

    def __post_init__(self) -> None:
        if self.profile is not FinlandCompileGroupObservationProfile.EXACT_SECTION_REPLACE:
            raise ValueError("unsupported group observation profile")


def build_group_observation_context(
    *,
    source_ref: str,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
    profile: FinlandCompileGroupObservationProfile,
    group_ops: Iterable[AmendmentOp] = (),
) -> FinlandCompileGroupObservationContext:
    """Build a detached context from a group key and transient typed op facts.

    The operation facts are reduced to one profile-selection status and are not
    retained in the returned context.  This is a selection observation, not a
    source-effect or member-identity computation.
    """

    profile_status = (
        FinlandCompileGroupProfileStatus.APPLICABLE
        if _is_exact_section_replace_group(
            group_ops,
            target_unit_kind=target_unit_kind,
            target_norm=target_norm,
            target_chapter=target_chapter,
            target_part=target_part,
        )
        else FinlandCompileGroupProfileStatus.NOT_APPLICABLE
    )

    return FinlandCompileGroupObservationContext(
        source_ref=source_ref,
        target_unit_kind=target_unit_kind,
        target_norm=target_norm,
        target_chapter=target_chapter,
        target_part=target_part,
        profile=profile,
        profile_status=profile_status,
    )


def _is_exact_section_replace_group(
    group_ops: Iterable[AmendmentOp],
    *,
    target_unit_kind: TargetUnitKind,
    target_norm: str,
    target_chapter: str | None,
    target_part: str | None,
) -> bool:
    """Select only typed all-member, whole-section replacement groups."""

    if target_unit_kind != "section":
        return False
    expected_scope = _normalized_group_scope(
        target_chapter=target_chapter,
        target_part=target_part,
    )
    saw_member = False
    for op in group_ops:
        saw_member = True
        if not isinstance(op, AmendmentOp) or op.op_type is not OpType.REPLACE:
            return False
        lo = op.lo
        if lo is None or lo.action is not StructuralAction.REPLACE:
            return False
        selector = op.target_selector
        if len(selector.relative_path) != 1:
            return False
        focus = selector.relative_path[0]
        if focus.kind != "section" or _group_label(focus.kind, focus.label) != _group_label(
            focus.kind, target_norm
        ):
            return False
        if selector.special is not None or selector.special_raw is not None:
            return False
        selector_scope = _selector_group_scope(op)
        lo_scope = _legal_operation_group_scope(lo)
        if selector_scope is None or lo_scope is None:
            return False
        if selector_scope != expected_scope or lo_scope != expected_scope:
            return False
        if selector_scope != lo_scope:
            return False
        if not _is_exact_section_target(lo, target_norm):
            return False
        if (
            op.named_row_targets
            or op.numbered_table_targets
            or op.move_clause_target_unit_kind is not None
            or op.voimaantulo_repeal
            or op.post_repeal_item_shift_label is not None
            or op.post_repeal_item_shift_effect is not None
            or op.body_chapter_move_from is not None
            or op.preserve_explicit_heading_facet
            or op.is_temporary
            or op.temporal_activation is not None
            or op.target_version_statute_id is not None
        ):
            return False
    return saw_member


def _group_label(kind: str, label: str) -> str:
    """Apply the existing typed group-key label policy without inference."""

    if kind == "part":
        return _norm_num_token(label)
    return _GROUP_LABEL_NON_WORD_RE.sub("", label).lower()


def _normalized_group_scope(
    *,
    target_chapter: str | None,
    target_part: str | None,
) -> tuple[str | None, str | None]:
    """Normalize the complete chapter/part group scope explicitly."""

    return (
        _group_label("chapter", target_chapter) if target_chapter is not None else None,
        _group_label("part", target_part) if target_part is not None else None,
    )


def _selector_group_scope(op: AmendmentOp) -> tuple[str | None, str | None] | None:
    """Return the selector's complete chapter/part scope, or reject its shape."""

    chapter: str | None = None
    part: str | None = None
    for segment in op.target_selector.scope.path:
        if segment.kind not in {"chapter", "part"}:
            return None
        if segment.kind == "chapter":
            if chapter is not None:
                return None
            chapter = _group_label("chapter", segment.label)
        else:
            if part is not None:
                return None
            part = _group_label("part", segment.label)
    return chapter, part


def _legal_operation_group_scope(
    operation: LegalOperation,
) -> tuple[str | None, str | None] | None:
    """Return complete chapter/part scope from the typed legal target."""

    chapter: str | None = None
    part: str | None = None
    section_count = 0
    for kind, label in operation.target.path:
        if kind == "chapter":
            if chapter is not None:
                return None
            chapter = _group_label("chapter", label)
        elif kind == "part":
            if part is not None:
                return None
            part = _group_label("part", label)
        elif kind == "section":
            section_count += 1
        else:
            return None
    if section_count != 1:
        return None
    return chapter, part


def _is_exact_section_target(operation: LegalOperation, target_norm: str) -> bool:
    """Require a body section target with no descendant/facet/rewrite carrier."""

    path = operation.target.path
    if (
        not path
        or path[-1][0] != "section"
        or any(kind not in {"part", "chapter", "section"} for kind, _ in path)
        or operation.target.special is not None
        or operation.target.root is not None
        or operation.target.ordinals
        or operation.text_patch is not None
        or operation.anchor is not None
        or operation.destination is not None
        or operation.move_destination is not None
        or operation.target_version_dependency is not None
    ):
        return False
    section_labels = [label for kind, label in path if kind == "section"]
    return len(section_labels) == 1 and _group_label("section", section_labels[0]) == _group_label(
        "section", target_norm
    )


def finding_references(
    findings: Iterable[Finding],
) -> tuple[FinlandCompileGroupFindingReference, ...]:
    """Project findings to stable references without retaining their detail."""

    return tuple(
        FinlandCompileGroupFindingReference(
            kind=finding.kind,
            stage=finding.stage,
            blocking=finding.blocking,
        )
        for finding in findings
    )


def emit_group_terminal(
    *,
    context: FinlandCompileGroupObservationContext,
    observer: FinlandCompileGroupTerminalObserver,
    code: FinlandCompileGroupTerminalCode,
    findings: Iterable[Finding],
) -> None:
    """Emit one detached terminal through the explicitly supplied observer."""

    observer.record_terminal(
        FinlandCompileGroupTerminalObservation(
            context=context,
            code=code,
            finding_refs=finding_references(findings),
        )
    )
