"""Selected compiler-source compilation account (W3A §13.3; pre-cutover).

Observation/handoff prep only — does not wire ``process_pipeline`` or mint
replay authority. Supports an open slot (seed before resolve) that completes
to exactly one handoff outcome with an occurrence-population disposition.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Literal, Mapping, cast

from lawvm.core.compile_result import StrictProfile
from lawvm.substrate.roots import leaf_hash

SelectedCompilationPopulationKind = Literal["complete", "unavailable", "withheld"]

PolicyFingerprint = tuple[tuple[str, bool | str], ...]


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
) -> str:
    return leaf_hash(
        "fi.w3a.selected_compiler_source_compilation_account",
        _account_root_payload(
            outcome=outcome,
            selected_amendment_id=selected_amendment_id,
            parent_id=parent_id,
            input_root=input_root,
            read_account_root=read_account_root,
            effective_policy_fingerprint=effective_policy_fingerprint,
            occurrence_population_kind=occurrence_population_kind,
            occurrence_count=occurrence_count,
        ),
    )


def _validate_population(
    outcome: SelectedSourceCompilationOutcome,
    occurrence_population_kind: SelectedCompilationPopulationKind,
    occurrence_count: int,
) -> None:
    if occurrence_count < 0:
        raise ValueError("occurrence_count must be non-negative")
    if outcome is SelectedSourceCompilationOutcome.CONSUMED:
        if occurrence_population_kind != "complete":
            raise ValueError(
                "consumed outcome requires occurrence_population_kind='complete'"
            )
        if occurrence_count < 1:
            raise ValueError("consumed outcome requires positive occurrence_count")
        return
    if occurrence_population_kind not in ("unavailable", "withheld"):
        raise ValueError(
            "non-consumed outcomes require occurrence_population_kind "
            "unavailable|withheld"
        )
    if occurrence_population_kind == "complete" and occurrence_count > 0:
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
    detail: str | None
    account_root: str

    def __post_init__(self) -> None:
        if not self.selected_amendment_id:
            raise ValueError("selected_amendment_id required")
        if not self.parent_id:
            raise ValueError("parent_id required")
        _validate_population(
            self.outcome,
            self.occurrence_population_kind,
            self.occurrence_count,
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
        )


def validate_selected_compiler_source_compilation_account(
    account: SelectedCompilerSourceCompilationAccount,
) -> None:
    if account.account_root != account.recompute_account_root():
        raise ValueError("selected compilation account_root does not recompute")


def _build_account(
    *,
    outcome: SelectedSourceCompilationOutcome,
    selected_amendment_id: str,
    parent_id: str,
    occurrence_population_kind: SelectedCompilationPopulationKind,
    occurrence_count: int = 0,
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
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
        detail=detail,
        account_root=root,
    )


def build_selected_compilation_account_consumed(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str,
    read_account_root: str,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint,
    occurrence_count: int,
    detail: str | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.CONSUMED,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="complete",
        occurrence_count=occurrence_count,
        input_root=input_root,
        read_account_root=read_account_root,
        effective_policy_fingerprint=effective_policy_fingerprint,
        detail=detail,
    )


def build_selected_compilation_account_read_unavailable(
    *,
    selected_amendment_id: str,
    parent_id: str,
    read_account_root: str | None = None,
    detail: str | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.READ_UNAVAILABLE,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="unavailable",
        read_account_root=read_account_root,
        detail=detail,
    )


def build_selected_compilation_account_read_contradicted(
    *,
    selected_amendment_id: str,
    parent_id: str,
    read_account_root: str | None = None,
    detail: str | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    return _build_account(
        outcome=SelectedSourceCompilationOutcome.READ_CONTRADICTED,
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        occurrence_population_kind="unavailable",
        read_account_root=read_account_root,
        detail=detail,
    )


def build_selected_compilation_account_compilation_withheld(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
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
    )


def build_selected_compilation_account_compilation_unavailable(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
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
    )


def build_selected_compilation_account_compilation_contradicted(
    *,
    selected_amendment_id: str,
    parent_id: str,
    input_root: str | None = None,
    read_account_root: str | None = None,
    effective_policy_fingerprint: Mapping[str, bool | str] | PolicyFingerprint | None = None,
    detail: str | None = None,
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
    )


def build_selected_compilation_account_refused_before_policy(
    *,
    selected_amendment_id: str,
    parent_id: str,
    withheld: bool = False,
    detail: str | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    if withheld:
        return build_selected_compilation_account_compilation_withheld(
            selected_amendment_id=selected_amendment_id,
            parent_id=parent_id,
            detail=detail,
        )
    return build_selected_compilation_account_read_unavailable(
        selected_amendment_id=selected_amendment_id,
        parent_id=parent_id,
        detail=detail,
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


def complete_open_selected_compilation_account(
    slot: OpenSelectedCompilerSourceCompilationSlot,
    *,
    outcome: SelectedSourceCompilationOutcome,
    detail: str | None = None,
    occurrence_count: int | None = None,
) -> SelectedCompilerSourceCompilationAccount:
    """Close an open slot to one §13.3 terminal (pure)."""
    if outcome is SelectedSourceCompilationOutcome.CONSUMED:
        if slot.input_root is None or slot.read_account_root is None:
            raise ValueError("consumed completion requires input and read roots")
        if slot.effective_policy_fingerprint is None:
            raise ValueError("consumed completion requires bound policy fingerprint")
        count = 1 if occurrence_count is None else occurrence_count
        return build_selected_compilation_account_consumed(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            occurrence_count=count,
            detail=detail if detail is not None else slot.detail,
        )
    if outcome is SelectedSourceCompilationOutcome.READ_UNAVAILABLE:
        return build_selected_compilation_account_read_unavailable(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            read_account_root=slot.read_account_root,
            detail=detail if detail is not None else slot.detail,
        )
    if outcome is SelectedSourceCompilationOutcome.READ_CONTRADICTED:
        return build_selected_compilation_account_read_contradicted(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            read_account_root=slot.read_account_root,
            detail=detail if detail is not None else slot.detail,
        )
    if outcome is SelectedSourceCompilationOutcome.COMPILATION_WITHHELD:
        return build_selected_compilation_account_compilation_withheld(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            detail=detail if detail is not None else slot.detail,
        )
    if outcome is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE:
        return build_selected_compilation_account_compilation_unavailable(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            detail=detail if detail is not None else slot.detail,
        )
    if outcome is SelectedSourceCompilationOutcome.COMPILATION_CONTRADICTED:
        return build_selected_compilation_account_compilation_contradicted(
            selected_amendment_id=slot.selected_amendment_id,
            parent_id=slot.parent_id,
            input_root=slot.input_root,
            read_account_root=slot.read_account_root,
            effective_policy_fingerprint=slot.effective_policy_fingerprint,
            detail=detail if detail is not None else slot.detail,
        )
    raise ValueError(f"unsupported selected compilation outcome: {outcome!r}")
