"""Detached parser evidence for one Finnish source expression.

The recorder is an opt-in observation seam at the construction grammar.  It
copies the typed ``ParsedSection`` facts needed to describe a source expression
and its member fanout, then freezes the result when parsing returns.  It does
not retain parser nodes, source text, legal operations, identities, roots, or
authority and it cannot authorize replay.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from lawvm.core.semantic_types import FacetKind
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.source_verb import SourceVerb

if TYPE_CHECKING:
    from lawvm.finland.johtolause.surface_model import SurfaceClause


class SourceExpressionForm(StrEnum):
    """Recognized section-reference production."""

    SUFFIX = "suffix"
    RENUMBER = "renumber"
    PYKALA_PREFIX = "pykala_prefix"


class SourceExpressionTerminalCode(StrEnum):
    """Typed non-positive dispositions for the parser observation."""

    PARSER_DECLINED = "parser_declined"
    NO_EXPRESSION = "no_expression"
    MULTIPLE_VERB_GROUPS = "multiple_verb_groups"
    MULTIPLE_EXPRESSIONS = "multiple_expressions"
    UNSUPPORTED_ACTION = "unsupported_action"
    UNSUPPORTED_TARGET_SHAPE = "unsupported_target_shape"
    UNSUPPORTED_SECTION_FORM = "unsupported_section_form"
    UNSUPPORTED_SCOPE = "unsupported_scope"
    UNSUPPORTED_SUBREFERENCE = "unsupported_subreference"
    NON_CONJUNCTIVE_FANOUT = "non_conjunctive_fanout"
    MEMBER_CORRESPONDENCE_AMBIGUOUS = "member_correspondence_ambiguous"
    SOURCE_WITNESS_MISSING = "source_witness_missing"
    SOURCE_REQUEST_MISMATCH = "source_request_mismatch"
    PARSER_RESULT_ERROR = "parser_result_error"
    PARSER_RESULT_RESIDUAL = "parser_result_residual"
    NON_PROFILE_CONTINUATION_CONSUMED = "non_profile_continuation_consumed"
    NON_PROFILE_SURFACE_OUTPUT = "non_profile_surface_output"


class SourceExpressionScopeKind(StrEnum):
    """How a source-expression scope value was obtained."""

    UNSPECIFIED = "unspecified"
    EXPLICIT = "explicit"
    INHERITED = "inherited"


@dataclass(frozen=True, slots=True)
class SourceExpressionScope:
    """A detached chapter/part scope with no empty-string root sentinel."""

    kind: SourceExpressionScopeKind
    value: str | None = None

    def __post_init__(self) -> None:
        if self.kind is SourceExpressionScopeKind.UNSPECIFIED:
            if self.value is not None:
                raise ValueError("unspecified source-expression scope has no value")
        elif not self.value:
            raise ValueError("specified source-expression scope requires a value")

    @classmethod
    def from_context(
        cls,
        *,
        explicit: str | None,
        inherited: str,
    ) -> "SourceExpressionScope":
        """Copy explicit scope, then inherited scope, else mark unspecified."""
        if explicit:
            return cls(SourceExpressionScopeKind.EXPLICIT, explicit)
        if inherited:
            return cls(SourceExpressionScopeKind.INHERITED, inherited)
        return cls(SourceExpressionScopeKind.UNSPECIFIED)


class SourceExpressionPopulationStatus(StrEnum):
    """Whether the requested source shape was observed completely."""

    SHAPE_MATCHED = "shape_matched"
    WITHHELD = "withheld"


class SourceExpressionIdentityStatus(StrEnum):
    """Identity is intentionally outside this parser observation."""

    NOT_COMPUTED = "not_computed"


@dataclass(frozen=True, slots=True)
class SourceExpressionNumber:
    """One source-written number/suffix pair, before any range expansion."""

    number: str
    suffix: str = ""


@dataclass(frozen=True, slots=True)
class SourceExpressionSubReference:
    """Detached copy of a parsed section sub-reference."""

    momentti: int = 0
    momentti_suffix: str = ""
    item: str = ""
    subitem: str = ""
    facet: FacetKind | None = None
    special: str = ""
    dotted_coordinate: DottedProvisionCoordinate | None = None


@dataclass(frozen=True, slots=True)
class SourceExpressionSectionDraft:
    """Detached facts copied at the ``ParsedSection`` emitter boundary."""

    form: SourceExpressionForm
    span: tuple[int, int]
    witness_rule_id: str
    numbers: tuple[SourceExpressionNumber, ...]
    chapter_scope: SourceExpressionScope
    part_scope: SourceExpressionScope
    subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_targets: tuple[SourceExpressionNumber, ...]
    renumber_backref_subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_base_span_end: int | None
    last_separator_is_conjunction: bool


@dataclass(frozen=True, slots=True)
class SourceExpressionMemberReference:
    """One ordered source target relation; ``source_order`` is not identity."""

    source_order: int
    label: str
    chapter_scope: SourceExpressionScope
    part_scope: SourceExpressionScope
    subreferences: tuple[SourceExpressionSubReference, ...]


@dataclass(frozen=True, slots=True)
class SourceExpressionRecord:
    """One source expression and its explicit member fanout relation."""

    action: SourceVerb
    form: SourceExpressionForm
    span: tuple[int, int]
    witness_rule_id: str
    numbers: tuple[SourceExpressionNumber, ...]
    chapter_scope: SourceExpressionScope
    part_scope: SourceExpressionScope
    subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_targets: tuple[SourceExpressionNumber, ...]
    renumber_backref_subreferences: tuple[SourceExpressionSubReference, ...]
    renumber_base_span_end: int | None
    last_separator_is_conjunction: bool
    members: tuple[SourceExpressionMemberReference, ...]


@dataclass(frozen=True, slots=True)
class SourceExpressionTerminal:
    """A typed, non-authorizing disposition for an observed parser shape."""

    code: SourceExpressionTerminalCode
    detail: str
    action: SourceVerb | None = None
    span: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class SourceExpressionPopulationRequest:
    """Explicit request for the bounded whole-section replacement profile."""

    statute_id: str
    expected_action: SourceVerb
    expected_labels: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.statute_id:
            raise ValueError("source-expression request requires statute_id")
        if not self.expected_labels:
            raise ValueError("source-expression request requires target labels")

    @classmethod
    def exact_whole_section_replace(
        cls,
        *,
        statute_id: str,
        labels: tuple[str, ...] = ("3", "4"),
    ) -> "SourceExpressionPopulationRequest":
        """Request the bounded exact whole-section replacement shape."""
        return cls(
            statute_id=statute_id,
            expected_action=SourceVerb.MUUTTAA,
            expected_labels=labels,
        )


@dataclass(frozen=True, slots=True)
class SourceExpressionPopulation:
    """Frozen parser observation with explicit non-authorizing semantics."""

    request: SourceExpressionPopulationRequest
    expressions: tuple[SourceExpressionRecord, ...]
    terminals: tuple[SourceExpressionTerminal, ...]
    population_status: SourceExpressionPopulationStatus
    coverage: "SourceExpressionCoverage"
    identity_status: SourceExpressionIdentityStatus = (
        SourceExpressionIdentityStatus.NOT_COMPUTED
    )

    @property
    def authorizes_mutation(self) -> bool:
        """Parser evidence never authorizes legal-state mutation."""
        return False

    @property
    def fanout(self) -> int:
        """Number of members in the sole observed expression, if any."""
        if len(self.expressions) != 1:
            return 0
        return len(self.expressions[0].members)


@dataclass(frozen=True, slots=True)
class _RecordedSection:
    """Call-local pair of typed section facts and its governing action."""

    draft: SourceExpressionSectionDraft
    action: SourceVerb


@dataclass(frozen=True, slots=True)
class SourceExpressionCoverage:
    """Closed bounded account for one requested whole-clause profile evaluation.

    ``terminals`` are reason rows for the one denominator unit, not additional
    denominator units.  A later source-effect account may use a per-expression
    or per-member denominator; that broader accounting is outside this parser
    observation.
    """

    total: int
    owned: int
    residual: int
    benign: int
    violation: int

    def __post_init__(self) -> None:
        values = (self.total, self.owned, self.residual, self.benign, self.violation)
        if any(value < 0 for value in values):
            raise ValueError("source-expression coverage counts must be non-negative")
        if self.total != 1:
            raise ValueError(
                "bounded source-expression coverage denominator is exactly one"
            )
        if self.owned + self.residual + self.benign + self.violation != self.total:
            raise ValueError("source-expression coverage partition is not closed")


class SourceExpressionPopulationRecorder:
    """Mutable call-local recorder that freezes into a population."""

    def __init__(self, request: SourceExpressionPopulationRequest) -> None:
        self._request = request
        self._sections: list[_RecordedSection] = []
        self._actions: list[SourceVerb] = []
        self._terminals: list[SourceExpressionTerminal] = []

    def record_verb_group(self, action: SourceVerb) -> None:
        """Record one grammar verb before its target list is emitted."""
        self._actions.append(action)

    def record_section(
        self,
        draft: SourceExpressionSectionDraft,
        *,
        action: SourceVerb,
    ) -> None:
        """Record one ``ParsedSection`` without retaining the parser object."""
        self._sections.append(_RecordedSection(draft=draft, action=action))

    def record_terminal(
        self,
        code: SourceExpressionTerminalCode,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
    ) -> None:
        self._terminals.append(
            SourceExpressionTerminal(
                code=code,
                detail=detail,
                action=action,
                span=span,
            )
        )

    def record_parser_decline(self, detail: str) -> None:
        """Retain a grammar-facade decline as a typed terminal."""
        self.record_terminal(SourceExpressionTerminalCode.PARSER_DECLINED, detail)

    def record_non_profile_continuation(
        self,
        detail: str,
        *,
        action: SourceVerb | None = None,
        span: tuple[int, int] | None = None,
    ) -> None:
        """Retain a typed continuation consumed outside the exact profile."""
        self.record_terminal(
            SourceExpressionTerminalCode.NON_PROFILE_CONTINUATION_CONSUMED,
            detail,
            action=action,
            span=span,
        )

    def finish(
        self,
        *,
        parser_lane: str,
        statute_id: str,
        surface_clause: SurfaceClause,
        parse_error: str | None = None,
        residual_kinds: tuple[str, ...] = (),
    ) -> SourceExpressionPopulation:
        """Close all parser facts into detached, non-authorizing evidence."""
        terminals = list(self._terminals)
        if statute_id != self._request.statute_id:
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.SOURCE_REQUEST_MISMATCH,
                    detail=(
                        f"request_statute_id={self._request.statute_id!r};"
                        f" parse_statute_id={statute_id!r}"
                    ),
                )
            )
        if parse_error is not None:
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.PARSER_RESULT_ERROR,
                    detail=f"parse_error={parse_error[:400]}",
                )
            )
        if residual_kinds:
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.PARSER_RESULT_RESIDUAL,
                    detail="residual_kinds=" + ",".join(sorted(set(residual_kinds))),
                )
            )
        if parser_lane != "grammar_owned" and not any(
            terminal.code is SourceExpressionTerminalCode.PARSER_DECLINED
            for terminal in terminals
        ):
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.PARSER_DECLINED,
                    detail=f"parser_lane={parser_lane}",
                )
            )
        if not self._sections:
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.NO_EXPRESSION,
                    detail="no ParsedSection reached the requested emitter",
                )
            )
        if len(self._actions) != 1:
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.MULTIPLE_VERB_GROUPS,
                    detail=f"verb_group_count={len(self._actions)}",
                )
            )
        if len(self._sections) != 1:
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.MULTIPLE_EXPRESSIONS,
                    detail=f"expression_count={len(self._sections)}",
                )
            )

        candidate_expressions = tuple(
            _record_to_expression(record) for record in self._sections
        )
        if len(self._actions) == 1 and self._actions[0] is not self._request.expected_action:
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.UNSUPPORTED_ACTION,
                    detail=f"action={self._actions[0].value}",
                    action=self._actions[0],
                )
            )
        for recorded in self._sections:
            _validate_request_shape(recorded, self._request, terminals)
        if (
            parser_lane == "grammar_owned"
            and len(self._sections) == 1
            and not _surface_profile_conservation_holds(
                surface_clause,
                request=self._request,
                recorded=self._sections[0],
            )
        ):
            terminals.append(
                SourceExpressionTerminal(
                    code=SourceExpressionTerminalCode.NON_PROFILE_SURFACE_OUTPUT,
                    detail=(
                        "grammar-owned SurfaceClause is not exactly one "
                        "whole-section two-member profile"
                    ),
                )
            )

        status = (
            SourceExpressionPopulationStatus.SHAPE_MATCHED
            if not terminals
            else SourceExpressionPopulationStatus.WITHHELD
        )
        expressions = candidate_expressions if status is SourceExpressionPopulationStatus.SHAPE_MATCHED else ()
        return SourceExpressionPopulation(
            request=self._request,
            expressions=expressions,
            terminals=tuple(terminals),
            population_status=status,
            coverage=SourceExpressionCoverage(
                total=1,
                owned=int(status is SourceExpressionPopulationStatus.SHAPE_MATCHED),
                residual=int(status is SourceExpressionPopulationStatus.WITHHELD),
                benign=0,
                violation=0,
            ),
        )


def _surface_profile_conservation_holds(
    surface_clause: SurfaceClause,
    *,
    request: SourceExpressionPopulationRequest,
    recorded: _RecordedSection,
) -> bool:
    """Falsify hidden surface output without retaining or rebuilding it.

    The source-expression emitter remains the owner of the detached draft.  This
    check only compares that draft with the complete, transient grammar-owned
    surface result before the recorder closes; it never derives an expression
    from source text or from a later compatibility representation.
    """
    from lawvm.finland.johtolause.surface_model import (
        SurfaceTargetRef,
        TargetKind,
        VerbKind,
    )

    if len(surface_clause.verb_groups) != 1:
        return False
    if surface_clause.meta_clauses or surface_clause.text_amend_clauses:
        return False
    if surface_clause.target_version_bindings:
        return False

    group = surface_clause.verb_groups[0]
    if not isinstance(group.verb, VerbKind):
        return False
    group_action = group.verb
    try:
        expected_action = VerbKind.from_code(request.expected_action)
    except (TypeError, ValueError):
        return False
    if group_action is not expected_action or recorded.action is not request.expected_action:
        return False

    draft = recorded.draft
    labels = tuple(number.number + number.suffix for number in draft.numbers)
    if labels != request.expected_labels or len(group.nodes) != len(labels):
        return False

    for node, label in zip(group.nodes, labels, strict=True):
        if type(node) is not SurfaceTargetRef or node.kind is not TargetKind.SECTION:
            return False
        if node.label != label:
            return False
        if node.chapter != (draft.chapter_scope.value or ""):
            return False
        if node.part != (draft.part_scope.value or ""):
            return False
        if node.notes or node.is_exception:
            return False
        if (
            node.move_clause_target_unit_kind is not None
            or node.renumber_dest
            or node.renumber_dest_chapter
            or node.renumber_dest_part
        ):
            return False
        if any(
            sub_ref.momentti
            or sub_ref.momentti_suffix
            or sub_ref.item
            or sub_ref.subitem
            or sub_ref.facet is not None
            or sub_ref.special
            or sub_ref.dotted_coordinate is not None
            for sub_ref in node.sub_refs
        ):
            return False
        witness = node.witness
        if (
            witness is None
            or witness.rule_id != draft.witness_rule_id
            or witness.source_span != draft.span
        ):
            return False
    return True


def _record_to_expression(recorded: _RecordedSection) -> SourceExpressionRecord:
    draft = recorded.draft
    members = tuple(
        SourceExpressionMemberReference(
            source_order=index,
            label=number.number + number.suffix,
            chapter_scope=draft.chapter_scope,
            part_scope=draft.part_scope,
            subreferences=draft.subreferences,
        )
        for index, number in enumerate(draft.numbers)
    )
    return SourceExpressionRecord(
        action=recorded.action,
        form=draft.form,
        span=draft.span,
        witness_rule_id=draft.witness_rule_id,
        numbers=draft.numbers,
        chapter_scope=draft.chapter_scope,
        part_scope=draft.part_scope,
        subreferences=draft.subreferences,
        renumber_targets=draft.renumber_targets,
        renumber_backref_subreferences=draft.renumber_backref_subreferences,
        renumber_base_span_end=draft.renumber_base_span_end,
        last_separator_is_conjunction=draft.last_separator_is_conjunction,
        members=members,
    )


def _validate_request_shape(
    recorded: _RecordedSection,
    request: SourceExpressionPopulationRequest,
    terminals: list[SourceExpressionTerminal],
) -> None:
    draft = recorded.draft
    action = recorded.action
    if action is not request.expected_action:
        return
    if draft.form is not SourceExpressionForm.SUFFIX:
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.UNSUPPORTED_SECTION_FORM,
                detail=f"form={draft.form.value}",
                action=action,
                span=draft.span,
            )
        )
    if (
        draft.chapter_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
        or draft.part_scope.kind is not SourceExpressionScopeKind.UNSPECIFIED
    ):
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.UNSUPPORTED_SCOPE,
                detail="section expression carries chapter or part scope",
                action=action,
                span=draft.span,
            )
        )
    if draft.subreferences:
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.UNSUPPORTED_SUBREFERENCE,
                detail="exact whole-section profile received subreferences",
                action=action,
                span=draft.span,
            )
        )
    if not draft.witness_rule_id or draft.span[1] <= draft.span[0]:
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.SOURCE_WITNESS_MISSING,
                detail="section expression has no non-empty parser witness",
                action=action,
                span=draft.span,
            )
        )
    if len(draft.numbers) != len(request.expected_labels):
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS,
                detail=(
                    f"expected_member_count={len(request.expected_labels)};"
                    f" observed_member_count={len(draft.numbers)}"
                ),
                action=action,
                span=draft.span,
            )
        )
        return
    labels = tuple(number.number + number.suffix for number in draft.numbers)
    if labels != request.expected_labels:
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS,
                detail=f"observed_labels={labels!r}",
                action=action,
                span=draft.span,
            )
        )
    if len(set(labels)) != len(labels):
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.MEMBER_CORRESPONDENCE_AMBIGUOUS,
                detail="duplicate target labels have no source discriminator",
                action=action,
                span=draft.span,
            )
        )
    if len(labels) > 1 and not draft.last_separator_is_conjunction:
        terminals.append(
            SourceExpressionTerminal(
                code=SourceExpressionTerminalCode.NON_CONJUNCTIVE_FANOUT,
                detail="multi-member section expression is not conjunction-bound",
                action=action,
                span=draft.span,
            )
        )
