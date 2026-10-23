"""Selected compiler-source compilation account (§13.3 handoff terminal).

One open slot seeds before resolve and completes to exactly one handoff
outcome with an occurrence-population disposition. Does not mint replay
authority. Original staged/read evidence may be retained on the terminal for
sinkless custody; roots alone are not the original objects.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal, Mapping, cast

from lawvm.core.compile_result import StrictProfile
from lawvm.core.source_read_result import SourceReadResult
from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadAccount,
)
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.johtolause.source_expression_denominator_check import (
    SourceExpressionDenominatorAgreement,
    SourceExpressionSourceHashBinding,
    check_source_expression_denominator,
)
from lawvm.finland.johtolause.source_expression_population import (
    SourceExpressionPopulation,
    SourceExpressionPopulationStatus,
    source_expression_record_matches_section_draft,
    validate_source_expression_population,
)
from lawvm.finland.source_revision_physical_occurrence import (
    FinlandPhysicalOccurrenceDisposition,
    FinlandSourceFormulaOccurrenceAccount,
)
from lawvm.substrate.roots import leaf_hash

SelectedCompilationPopulationKind = Literal["complete", "unavailable", "withheld"]

PolicyFingerprint = tuple[tuple[str, bool | str], ...]

_OCCURRENCE_POPULATION_DOMAIN = (
    "fi.selected_compiler_source.complete_occurrence_population"
)
_EXPRESSION_OCCURRENCE_ID_DOMAIN = (
    "fi.selected_compiler_source.source_expression_occurrence_id"
)


class SelectedSourceCompilationOutcome(StrEnum):
    CONSUMED = "SelectedSourceConsumedByCompiler"
    READ_UNAVAILABLE = "SelectedSourceReadUnavailable"
    READ_CONTRADICTED = "SelectedSourceReadContradicted"
    COMPILATION_WITHHELD = "SelectedSourceCompilationWithheld"
    COMPILATION_UNAVAILABLE = "SelectedSourceCompilationUnavailable"
    COMPILATION_CONTRADICTED = "SelectedSourceCompilationContradicted"


def _canonical_fingerprint(
    payload: Mapping[str, bool | str] | PolicyFingerprint | None,
) -> PolicyFingerprint | None:
    if payload is None:
        return None
    if type(payload) is tuple:
        fingerprint = cast(PolicyFingerprint, payload)
        return tuple(sorted(fingerprint))
    mapping = cast(Mapping[str, bool | str], payload)
    return tuple(sorted(mapping.items(), key=lambda item: item[0]))


def recompute_occurrence_population_root(
    occurrence_ids: tuple[str, ...],
    *,
    owner_commitment_root: str,
) -> str:
    """Joint commitment: canonical owner root + ordered occurrence identities."""
    if not owner_commitment_root:
        raise ValueError("owner_commitment_root required")
    if not occurrence_ids:
        raise ValueError("occurrence population root requires non-empty ids")
    return leaf_hash(
        _OCCURRENCE_POPULATION_DOMAIN,
        {
            "owner_commitment_root": owner_commitment_root,
            "occurrence_ids": list(occurrence_ids),
        },
    )


@dataclass(frozen=True, slots=True)
class SelectedOccurrencePopulationCommitment:
    """Typed complete occurrence-population bind for one selected attempt."""

    population_root: str
    owner_commitment_root: str
    occurrence_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SelectedSourceParseFooting:
    """Canonical parse footing for the selected input being consumed.

    Carries the retained checked source-expression denominator for this
    selected operative formula (source-hash bound to ``parser_input_text``)
    beside surface profile labels. A foreign population with matching
    statute/labels/cardinality but different expression token facts is
    refused when those facts disagree with the retained denominator units.
    """

    selected_amendment_id: str
    parser_input_text: str
    surface_profile_labels: tuple[str, ...]
    retained_denominator: SourceExpressionDenominatorAccount

    def __post_init__(self) -> None:
        if type(self.selected_amendment_id) is not str or not self.selected_amendment_id:
            raise ValueError("selected_amendment_id required")
        if type(self.parser_input_text) is not str or not self.parser_input_text:
            raise ValueError("parser_input_text required")
        if type(self.surface_profile_labels) is not tuple:
            raise TypeError("surface_profile_labels must be a tuple")
        if not self.surface_profile_labels:
            raise ValueError("surface_profile_labels required")
        for index, label in enumerate(self.surface_profile_labels):
            if type(label) is not str or not label:
                raise ValueError(
                    f"surface_profile_labels[{index}] must be non-empty text"
                )
        if type(self.retained_denominator) is not SourceExpressionDenominatorAccount:
            raise TypeError(
                "retained_denominator must be SourceExpressionDenominatorAccount"
            )


def _expression_occurrence_id(
    *,
    owner_commitment_root: str,
    action: str,
    span: tuple[int, int],
    member_labels: tuple[str, ...],
) -> str:
    """Owner-scoped intrinsic occurrence id (no positional enumeration)."""
    return leaf_hash(
        _EXPRESSION_OCCURRENCE_ID_DOMAIN,
        {
            "owner_commitment_root": owner_commitment_root,
            "action": action,
            "span": [span[0], span[1]],
            "member_labels": list(member_labels),
        },
    )


def _population_matches_retained_denominator(
    population: SourceExpressionPopulation,
    denominator: SourceExpressionDenominatorAccount,
) -> bool:
    """Join every retained SEP expression to denominator units by typed facts."""
    if len(population.expressions) != len(denominator.expressions):
        return False
    return all(
        source_expression_record_matches_section_draft(
            record,
            action=unit.action,
            draft=unit.draft,
        )
        for record, unit in zip(
            population.expressions,
            denominator.expressions,
            strict=True,
        )
    )


def complete_occurrence_population_from_source_expression_population(
    population: SourceExpressionPopulation,
    *,
    parse_footing: SelectedSourceParseFooting,
) -> SelectedOccurrencePopulationCommitment:
    """Bind complete occurrence population via the parser-owned SEP.

    Canonical owner:
    ``johtolause.source_expression_population.SourceExpressionPopulation``.
    Joins complete expression facts to the retained checked denominator for
    this selected input (source-hash bound to ``parser_input_text``). Commits
    ``observation_root`` and owner-scoped expression identities — not PAC
    success, selected-use roots, or a foreign coherent population.
    """
    if type(population) is not SourceExpressionPopulation:
        raise TypeError(
            "occurrence population requires SourceExpressionPopulation"
        )
    if type(parse_footing) is not SelectedSourceParseFooting:
        raise TypeError(
            "occurrence population requires SelectedSourceParseFooting"
        )
    validate_source_expression_population(population)
    if population.request.statute_id != parse_footing.selected_amendment_id:
        raise ValueError(
            "source-expression population statute_id is foreign to "
            "selected input parse footing"
        )
    if (
        population.population_status
        is not SourceExpressionPopulationStatus.SHAPE_MATCHED
    ):
        raise ValueError(
            "complete occurrence population requires shape-matched "
            "source-expression population"
        )
    if population.coverage.owned < 1 or not population.expressions:
        raise ValueError(
            "complete occurrence population requires positive owned coverage"
        )
    if len(population.expressions) != population.coverage.owned:
        raise ValueError(
            "owned coverage must equal positive expression cardinality"
        )
    if population.request.expected_labels != parse_footing.surface_profile_labels:
        raise ValueError(
            "source-expression population is foreign to selected parse footing"
        )
    profile_labels = tuple(
        member.label for member in population.expressions[0].members
    )
    if profile_labels != parse_footing.surface_profile_labels:
        raise ValueError(
            "source-expression members are foreign to selected parse footing"
        )
    denominator = parse_footing.retained_denominator
    denominator_verdict = check_source_expression_denominator(
        denominator,
        parser_input_text=parse_footing.parser_input_text,
    )
    if type(denominator_verdict) is not SourceExpressionDenominatorAgreement:
        raise ValueError(
            "selected parse footing denominator failed independent check"
        )
    if (
        denominator_verdict.source_hash_binding
        is not SourceExpressionSourceHashBinding.BOUND_TO_PARSER_INPUT
    ):
        raise ValueError(
            "selected parse footing denominator source hash is unbound "
            "to parser input"
        )
    if denominator_verdict.account_root != denominator.account_root:
        raise ValueError(
            "selected parse footing denominator agreement root disagrees"
        )
    if not _population_matches_retained_denominator(population, denominator):
        raise ValueError(
            "source-expression population facts disagree with retained "
            "checked denominator for selected parse footing"
        )
    owner_commitment_root = population.observation_root
    occurrence_ids = tuple(
        _expression_occurrence_id(
            owner_commitment_root=owner_commitment_root,
            action=record.action.value,
            span=record.span,
            member_labels=tuple(member.label for member in record.members),
        )
        for record in population.expressions
    )
    if len(set(occurrence_ids)) != len(occurrence_ids):
        raise ValueError("occurrence population ids must be unique")
    population_root = recompute_occurrence_population_root(
        occurrence_ids,
        owner_commitment_root=owner_commitment_root,
    )
    return SelectedOccurrencePopulationCommitment(
        population_root=population_root,
        owner_commitment_root=owner_commitment_root,
        occurrence_ids=occurrence_ids,
    )


def complete_occurrence_population_from_formula_occurrence_account(
    account: FinlandSourceFormulaOccurrenceAccount,
) -> SelectedOccurrencePopulationCommitment:
    """Bind complete occurrence population via a verified formula account.

    Canonical owner:
    ``source_revision_physical_occurrence.FinlandSourceFormulaOccurrenceAccount``.
    """
    if type(account) is not FinlandSourceFormulaOccurrenceAccount:
        raise TypeError(
            "occurrence population requires FinlandSourceFormulaOccurrenceAccount"
        )
    if account.recompute_evidence_root() != account.evidence_root:
        raise ValueError("formula occurrence evidence_root is stale or tampered")
    if account.disposition is not FinlandPhysicalOccurrenceDisposition.VERIFIED:
        raise ValueError(
            "complete occurrence population requires verified formula account"
        )
    if account.occurrence is None or not account.occurrence.physical_occurrence_id:
        raise ValueError(
            "verified formula account must expose physical_occurrence_id"
        )
    if account.coverage.owned < 1:
        raise ValueError(
            "complete occurrence population requires positive owned coverage"
        )
    occurrence_ids = (account.occurrence.physical_occurrence_id,)
    if account.coverage.owned != len(occurrence_ids):
        raise ValueError(
            "formula owned coverage must equal retained occurrence cardinality"
        )
    owner_commitment_root = account.evidence_root
    population_root = recompute_occurrence_population_root(
        occurrence_ids,
        owner_commitment_root=owner_commitment_root,
    )
    return SelectedOccurrencePopulationCommitment(
        population_root=population_root,
        owner_commitment_root=owner_commitment_root,
        occurrence_ids=occurrence_ids,
    )


def _account_root_payload(
    *,
    outcome: SelectedSourceCompilationOutcome,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None,
    read_account_root: str | None,
    effective_policy_fingerprint: PolicyFingerprint | None,
    occurrence_population_kind: SelectedCompilationPopulationKind,
    occurrence_count: int,
    occurrence_population_root: str | None,
    occurrence_owner_commitment_root: str | None,
    occurrence_ids: tuple[str, ...],
) -> dict[str, object]:
    return {
        "outcome": outcome.value,
        "selected_amendment_id": selected_amendment_id,
        "parent_id": parent_id,
        "input_root": input_root,
        "read_account_root": read_account_root,
        "effective_policy_fingerprint": effective_policy_fingerprint,
        "occurrence_population_kind": occurrence_population_kind,
        "occurrence_count": occurrence_count,
        "occurrence_population_root": occurrence_population_root,
        "occurrence_owner_commitment_root": occurrence_owner_commitment_root,
        "occurrence_ids": occurrence_ids,
    }


def compute_selected_compilation_account_root(
    *,
    outcome: SelectedSourceCompilationOutcome,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None,
    read_account_root: str | None,
    effective_policy_fingerprint: PolicyFingerprint | None,
    occurrence_population_kind: SelectedCompilationPopulationKind,
    occurrence_count: int,
    occurrence_population_root: str | None,
    occurrence_owner_commitment_root: str | None,
    occurrence_ids: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.selected_compiler_source_compilation_account",
        _account_root_payload(
            outcome=outcome,
            selected_amendment_id=selected_amendment_id,
            parent_id=parent_id,
            input_root=input_root,
            read_account_root=read_account_root,
            effective_policy_fingerprint=effective_policy_fingerprint,
            occurrence_population_kind=occurrence_population_kind,
            occurrence_count=occurrence_count,
            occurrence_population_root=occurrence_population_root,
            occurrence_owner_commitment_root=occurrence_owner_commitment_root,
            occurrence_ids=occurrence_ids,
        ),
    )


def _validate_population(
    outcome: SelectedSourceCompilationOutcome,
    occurrence_population_kind: SelectedCompilationPopulationKind,
    occurrence_count: int,
    occurrence_population_root: str | None,
    occurrence_owner_commitment_root: str | None,
    occurrence_ids: tuple[str, ...],
) -> None:
    if occurrence_count < 0:
        raise ValueError("occurrence_count must be non-negative")
    if len(occurrence_ids) != occurrence_count:
        raise ValueError("occurrence_count must equal len(occurrence_ids)")
    if outcome is SelectedSourceCompilationOutcome.CONSUMED:
        if occurrence_population_kind != "complete":
            raise ValueError(
                "consumed outcome requires occurrence_population_kind='complete'"
            )
        if occurrence_count < 1:
            raise ValueError("consumed outcome requires positive occurrence_count")
        if occurrence_population_root is None:
            raise ValueError("consumed outcome requires occurrence_population_root")
        if occurrence_owner_commitment_root is None:
            raise ValueError(
                "consumed outcome requires occurrence_owner_commitment_root"
            )
        if recompute_occurrence_population_root(
            occurrence_ids,
            owner_commitment_root=occurrence_owner_commitment_root,
        ) != occurrence_population_root:
            raise ValueError("occurrence_population_root does not match occurrence_ids")
        return
    if occurrence_population_kind not in ("unavailable", "withheld"):
        raise ValueError(
            "non-consumed outcomes require occurrence_population_kind "
            "unavailable|withheld"
        )
    if occurrence_population_kind == "complete":
        raise ValueError(
            "non-consumed outcomes cannot claim a complete occurrence population"
        )
    if (
        occurrence_count != 0
        or occurrence_ids
        or occurrence_population_root is not None
        or occurrence_owner_commitment_root is not None
    ):
        raise ValueError(
            "non-consumed outcomes cannot claim a positive complete population"
        )


@dataclass(frozen=True, slots=True)
class SelectedCompilerSourceCompilationAccount:
    """One selected-requirement compilation terminal (§13.3)."""

    outcome: SelectedSourceCompilationOutcome
    selected_amendment_id: str
    parent_id: str
    input_root: str | None
    read_account_root: str | None
    effective_policy_fingerprint: PolicyFingerprint | None
    occurrence_population_kind: SelectedCompilationPopulationKind
    occurrence_count: int
    occurrence_population_root: str | None
    occurrence_owner_commitment_root: str | None
    occurrence_ids: tuple[str, ...]
    detail: str | None
    account_root: str
    staged_result: SourceReadResult | None = None
    read_account: SelectedSourceReadAccount | None = None

    def __post_init__(self) -> None:
        if not self.selected_amendment_id:
            raise ValueError("selected_amendment_id required")
        if not self.parent_id:
            raise ValueError("parent_id required")
        if type(self.occurrence_ids) is not tuple:
            raise TypeError("occurrence_ids must be a tuple")
        if self.staged_result is not None and type(self.staged_result) is not SourceReadResult:
            raise TypeError("staged_result must be SourceReadResult or None")
        if self.read_account is not None and type(self.read_account) is not (
            SelectedSourceReadAccount
        ):
            raise TypeError("read_account must be SelectedSourceReadAccount or None")
        _validate_population(
            self.outcome,
            self.occurrence_population_kind,
            self.occurrence_count,
            self.occurrence_population_root,
            self.occurrence_owner_commitment_root,
            self.occurrence_ids,
        )

    def recompute_account_root(self) -> str:
        return compute_selected_compilation_account_root(
            outcome=self.outcome,
            selected_amendment_id=self.selected_amendment_id,
            parent_id=self.parent_id,
            input_root=self.input_root,
            read_account_root=self.read_account_root,
            effective_policy_fingerprint=self.effective_policy_fingerprint,
            occurrence_population_kind=self.occurrence_population_kind,
            occurrence_count=self.occurrence_count,
            occurrence_population_root=self.occurrence_population_root,
            occurrence_owner_commitment_root=self.occurrence_owner_commitment_root,
            occurrence_ids=self.occurrence_ids,
        )


def validate_selected_compiler_source_compilation_account(
    account: SelectedCompilerSourceCompilationAccount,
) -> None:
    if account.account_root != account.recompute_account_root():
        raise ValueError("selected compilation account_root does not recompute")
    if account.occurrence_population_kind == "complete":
        if account.occurrence_population_root is None:
            raise ValueError("complete population requires occurrence_population_root")
        if account.occurrence_owner_commitment_root is None:
            raise ValueError(
                "complete population requires occurrence_owner_commitment_root"
            )
        if recompute_occurrence_population_root(
            account.occurrence_ids,
            owner_commitment_root=account.occurrence_owner_commitment_root,
        ) != account.occurrence_population_root:
            raise ValueError("occurrence_population_root does not match occurrence_ids")


def _build_account(
    *,
    outcome: SelectedSourceCompilationOutcome,
    selected_amendment_id: str,
    parent_id: str,
    occurrence_population_kind: SelectedCompilationPopulationKind,
    occurrence_count: int = 0,
    occurrence_population_root: str | None = None,
    occurrence_owner_commitment_root: str | None = None,
    occurrence_ids: tuple[str, ...] = (),
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    fingerprint = _canonical_fingerprint(effective_policy_fingerprint)
    root = compute_selected_compilation_account_root(
        outcome=outcome,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        input_root=input_root,
        read_account_root=read_account_root,
        effective_policy_fingerprint=fingerprint,
        occurrence_population_kind=occurrence_population_kind,
        occurrence_count=occurrence_count,
        occurrence_population_root=occurrence_population_root,
        occurrence_owner_commitment_root=occurrence_owner_commitment_root,
        occurrence_ids=occurrence_ids,
    )
    return SelectedCompilerSourceCompilationAccount(
        outcome=outcome,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        input_root=input_root,
        read_account_root=read_account_root,
        effective_policy_fingerprint=fingerprint,
        occurrence_population_kind=occurrence_population_kind,
        occurrence_count=occurrence_count,
        occurrence_population_root=occurrence_population_root,
        occurrence_owner_commitment_root=occurrence_owner_commitment_root,
        occurrence_ids=occurrence_ids,
        detail=detail,
        account_root=root,
        staged_result=staged_result,
        read_account=read_account,
    )


def build_selected_compilation_account_consumed(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str,
    read_account_root: str,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint,
    occurrence_population_root: str,
    occurrence_owner_commitment_root: str,
    occurrence_ids: tuple[str, ...],
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.CONSUMED,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="complete",
        occurrence_count=len(occurrence_ids),
        occurrence_population_root=occurrence_population_root,
        occurrence_owner_commitment_root=occurrence_owner_commitment_root,
        occurrence_ids=occurrence_ids,
        input_root=input_root,
        read_account_root=read_account_root,
        effective_policy_fingerprint=effective_policy_fingerprint,
        detail=detail,
        staged_result=staged_result,
        read_account=read_account,
    )


def build_selected_compilation_account_read_unavailable(
    *,
    selected_amendment_id: str,
    parent_id: str,
    read_account_root: str | None = None,
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.READ_UNAVAILABLE,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="unavailable",
        read_account_root=read_account_root,
        detail=detail,
        staged_result=staged_result,
        read_account=read_account,
    )


def build_selected_compilation_account_read_contradicted(
    *,
    selected_amendment_id: str,
    parent_id: str,
    read_account_root: str | None = None,
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="unavailable",
        read_account_root=read_account_root,
        detail=detail,
        staged_result=staged_result,
        read_account=read_account,
    )


def build_selected_compilation_account_compilation_withheld(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="withheld",
        input_root=input_root,
        read_account_root=read_account_root,
        effective_policy_fingerprint=effective_policy_fingerprint,
        detail=detail,
        staged_result=staged_result,
        read_account=read_account,
    )


def build_selected_compilation_account_compilation_unavailable(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="unavailable",
        input_root=input_root,
        read_account_root=read_account_root,
        effective_policy_fingerprint=effective_policy_fingerprint,
        detail=detail,
        staged_result=staged_result,
        read_account=read_account,
    )


def build_selected_compilation_account_compilation_contradicted(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.COMPILATION_CONTRADICTED,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="unavailable",
        input_root=input_root,
        read_account_root=read_account_root,
        effective_policy_fingerprint=effective_policy_fingerprint,
        detail=detail,
        staged_result=staged_result,
        read_account=read_account,
    )


def build_selected_compilation_account_refused_before_policy(
    *,
    selected_amendment_id: str,
    parent_id: str,
    withheld: bool = False,
    detail: str | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    if withheld:
        return build_selected_compilation_account_compilation_withheld(
            selected_amendment_id=selected_amendment_id,
            parent_id=parent_id,
            detail=detail,
            staged_result=staged_result,
            read_account=read_account,
        )
    return build_selected_compilation_account_read_unavailable(
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        detail=detail,
        staged_result=staged_result,
        read_account=read_account,
    )


@dataclass(frozen=True, slots=True)
class OpenSelectedCompilerSourceCompilationSlot:
    """Open selected-attempt slot seeded before resolve / WAIST #1."""

    selected_amendment_id: str
    parent_id: str
    input_root: str | None = None
    read_account_root: str | None = None
    effective_policy_fingerprint: PolicyFingerprint | None = None
    detail: str | None = None
    occurrence_population_root: str | None = None
    occurrence_owner_commitment_root: str | None = None
    occurrence_ids: tuple[str, ...] = ()


def seed_open_selected_compilation_account(
    *,
    selected_amendment_id: str,
    parent_id: str,
) -> OpenSelectedCompilerSourceCompilationSlot:
    if not selected_amendment_id:
        raise ValueError("selected_amendment_id required")
    if not parent_id:
        raise ValueError("parent_id required")
    return OpenSelectedCompilerSourceCompilationSlot(
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
    )


def bind_policy_on_open_slot(
    slot: OpenSelectedCompilerSourceCompilationSlot,
    *,
    strict_profile: StrictProfile,
    input_root: str | None = None,
    read_account_root: str | None = None,
) -> OpenSelectedCompilerSourceCompilationSlot:
    fingerprint = _canonical_fingerprint(strict_profile.fingerprint_payload())
    return replace(
        slot,
        effective_policy_fingerprint=fingerprint,
        input_root=input_root if input_root is not None else slot.input_root,
        read_account_root=(
            read_account_root
            if read_account_root is not None
            else slot.read_account_root
        ),
    )


def bind_occurrence_population_on_open_slot(
    slot: OpenSelectedCompilerSourceCompilationSlot,
    *,
    occurrence_population_root: str,
    occurrence_owner_commitment_root: str,
    occurrence_ids: tuple[str, ...],
) -> OpenSelectedCompilerSourceCompilationSlot:
    if not occurrence_ids:
        raise ValueError("occurrence population bind requires non-empty ids")
    if not occurrence_owner_commitment_root:
        raise ValueError("occurrence population bind requires owner commitment root")
    if recompute_occurrence_population_root(
        occurrence_ids,
        owner_commitment_root=occurrence_owner_commitment_root,
    ) != occurrence_population_root:
        raise ValueError("occurrence_population_root does not match occurrence_ids")
    return replace(
        slot,
        occurrence_population_root=occurrence_population_root,
        occurrence_owner_commitment_root=occurrence_owner_commitment_root,
        occurrence_ids=occurrence_ids,
    )


def complete_open_selected_compilation_account(
    slot: OpenSelectedCompilerSourceCompilationSlot,
    *,
    outcome: SelectedSourceCompilationOutcome,
    detail: str | None = None,
    occurrence_population_root: str | None = None,
    occurrence_owner_commitment_root: str | None = None,
    occurrence_ids: tuple[str, ...] | None = None,
    staged_result: SourceReadResult | None = None,
    read_account: SelectedSourceReadAccount | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    """Close an open slot to one §13.3 terminal (pure)."""
    if outcome is SelectedSourceCompilationOutcome.CONSUMED:
        if slot.input_root is None or slot.read_account_root is None:
            raise ValueError("consumed completion requires input and read roots")
        if slot.effective_policy_fingerprint is None:
            raise ValueError("consumed completion requires bound policy fingerprint")
        pop_root = (
            occurrence_population_root
            if occurrence_population_root is not None
            else slot.occurrence_population_root
        )
        owner_root = (
            occurrence_owner_commitment_root
            if occurrence_owner_commitment_root is not None
            else slot.occurrence_owner_commitment_root
        )
        pop_ids = occurrence_ids if occurrence_ids is not None else slot.occurrence_ids
        if pop_root is None or owner_root is None or not pop_ids:
            raise ValueError(
                "consumed completion requires bound complete occurrence population"
            )
        return build_selected_compilation_account_consumed(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            occurrence_population_root=pop_root,
            occurrence_owner_commitment_root=owner_root,
            occurrence_ids=pop_ids,
            detail=detail if detail is not None else slot.detail,
            staged_result=staged_result,
            read_account=read_account,
        )
    if outcome is SelectedSourceCompilationOutcome.READ_UNAVAILABLE:
        return build_selected_compilation_account_read_unavailable(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            read_account_root=slot.read_account_root,
            detail=detail if detail is not None else slot.detail,
            staged_result=staged_result,
            read_account=read_account,
        )
    if outcome is SelectedSourceCompilationOutcome.READ_CONTRADICTED:
        return build_selected_compilation_account_read_contradicted(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            read_account_root=slot.read_account_root,
            detail=detail if detail is not None else slot.detail,
            staged_result=staged_result,
            read_account=read_account,
        )
    if outcome is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD:
        return build_selected_compilation_account_compilation_withheld(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            detail=detail if detail is not None else slot.detail,
            staged_result=staged_result,
            read_account=read_account,
        )
    if outcome is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE:
        return build_selected_compilation_account_compilation_unavailable(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            detail=detail if detail is not None else slot.detail,
            staged_result=staged_result,
            read_account=read_account,
        )
    if outcome is SelectedSourceCompilationOutcome.COMPILATION_CONTRADICTED:
        return build_selected_compilation_account_compilation_contradicted(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            detail=detail if detail is not None else slot.detail,
            staged_result=staged_result,
            read_account=read_account,
        )
    raise ValueError(f"unsupported selected compilation outcome: {outcome!r}")
