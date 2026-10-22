"""Exact selected-source read binding (Finland W3A step 4; no I/O owner yet).

Consumes a produced selected set plus supplied read attempts. Does not call
``read_source_staged`` or reselect after failure. Digest mismatch is derived
from evidence even when producer labels say PRODUCED.
See ``notes/LAWVM_COMPILER_SOURCE_SELECTION_PROGRAM.md`` §13 and §21 step 4.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.compiler_source_selection.selection import (
    FinlandSelectedCompilerSourceSet,
    FinlandSelectedCompilerSourceUse,
)
from lawvm.substrate.roots import leaf_hash


class SelectedSourceReadOutcome(StrEnum):
    PRODUCED = "SelectedSourceReadProduced"
    UNAVAILABLE = "SelectedSourceReadUnavailable"
    CONTRADICTED = "SelectedSourceReadContradicted"


class SelectedSourceAttemptOutcome(StrEnum):
    PRODUCED = "SelectedSourceAttemptProduced"
    UNAVAILABLE = "SelectedSourceAttemptUnavailable"
    CONTRADICTED = "SelectedSourceAttemptContradicted"


@dataclass(frozen=True, slots=True)
class SelectedSourceReadRequest:
    """Request for exact bytes of one already-selected use."""

    selected_use: FinlandSelectedCompilerSourceUse
    expected_content_digest: str
    request_root: str


@dataclass(frozen=True, slots=True)
class SelectedSourceReadAttempt:
    """One physical replica attempt for the same selected revision."""

    replica_id: str
    selected_amendment_id: str
    expected_digest: str
    observed_digest: str | None
    outcome: SelectedSourceAttemptOutcome


@dataclass(frozen=True, slots=True)
class SelectedSourceReadAccount:
    request: SelectedSourceReadRequest
    attempts: tuple[SelectedSourceReadAttempt, ...]
    outcome: SelectedSourceReadOutcome
    semantic_digest: str | None
    account_root: str


def make_selected_source_read_request(
    selected_use: FinlandSelectedCompilerSourceUse,
) -> SelectedSourceReadRequest:
    """Derive expected digest from the selected use — no free digest override."""
    expected_content_digest = selected_use.content_digest
    if not expected_content_digest:
        raise ValueError("selected use must commit a content digest")
    request_root = leaf_hash(
        "fi.w3a.selected_read_request",
        {
            "selected_use_root": selected_use.selected_use_root,
            "selected_amendment_id": selected_use.selected_amendment_id,
            "selected_revision_id": selected_use.selected_revision_id,
            "expected_content_digest": expected_content_digest,
            "expression_language": selected_use.expression_language,
        },
    )
    return SelectedSourceReadRequest(
        selected_use=selected_use,
        expected_content_digest=expected_content_digest,
        request_root=request_root,
    )


def _account_root(
    request: SelectedSourceReadRequest,
    attempts: tuple[SelectedSourceReadAttempt, ...],
    outcome: SelectedSourceReadOutcome,
    semantic_digest: str | None,
) -> str:
    attempt_leaves = [
        leaf_hash(
            "fi.w3a.selected_read_attempt",
            {
                "replica_id": attempt.replica_id,
                "selected_amendment_id": attempt.selected_amendment_id,
                "expected_digest": attempt.expected_digest,
                "observed_digest": attempt.observed_digest,
                "outcome": str(attempt.outcome),
            },
        )
        for attempt in attempts
    ]
    return leaf_hash(
        "fi.w3a.selected_read_account",
        {
            "request_root": request.request_root,
            "outcome": str(outcome),
            "semantic_digest": semantic_digest,
            "attempts": attempt_leaves,
        },
    )


def bind_selected_source_read(
    request: SelectedSourceReadRequest,
    attempts: tuple[SelectedSourceReadAttempt, ...],
) -> SelectedSourceReadAccount:
    """Derive the semantic read outcome from supplied attempts (no I/O)."""
    if not attempts:
        outcome = SelectedSourceReadOutcome.UNAVAILABLE
        return SelectedSourceReadAccount(
            request=request,
            attempts=(),
            outcome=outcome,
            semantic_digest=None,
            account_root=_account_root(request, (), outcome, None),
        )

    selected_id = request.selected_use.selected_amendment_id
    expected = request.expected_content_digest

    for attempt in attempts:
        if attempt.selected_amendment_id != selected_id:
            outcome = SelectedSourceReadOutcome.CONTRADICTED
            return SelectedSourceReadAccount(
                request=request,
                attempts=attempts,
                outcome=outcome,
                semantic_digest=None,
                account_root=_account_root(request, attempts, outcome, None),
            )
        if attempt.expected_digest != expected:
            outcome = SelectedSourceReadOutcome.CONTRADICTED
            return SelectedSourceReadAccount(
                request=request,
                attempts=attempts,
                outcome=outcome,
                semantic_digest=None,
                account_root=_account_root(request, attempts, outcome, None),
            )
        if (
            attempt.observed_digest is not None
            and attempt.observed_digest != expected
        ):
            # Evidence wins over producer PRODUCED labels.
            outcome = SelectedSourceReadOutcome.CONTRADICTED
            return SelectedSourceReadAccount(
                request=request,
                attempts=attempts,
                outcome=outcome,
                semantic_digest=None,
                account_root=_account_root(request, attempts, outcome, None),
            )

    produced = [
        attempt
        for attempt in attempts
        if attempt.outcome is SelectedSourceAttemptOutcome.PRODUCED
        and attempt.observed_digest == expected
    ]
    if produced:
        # Replica failover may change attempt accounting; semantic digest fixed.
        semantic = produced[0].observed_digest
        outcome = SelectedSourceReadOutcome.PRODUCED
        return SelectedSourceReadAccount(
            request=request,
            attempts=attempts,
            outcome=outcome,
            semantic_digest=semantic,
            account_root=_account_root(request, attempts, outcome, semantic),
        )

    if all(
        attempt.outcome is SelectedSourceAttemptOutcome.UNAVAILABLE
        for attempt in attempts
    ):
        outcome = SelectedSourceReadOutcome.UNAVAILABLE
        return SelectedSourceReadAccount(
            request=request,
            attempts=attempts,
            outcome=outcome,
            semantic_digest=None,
            account_root=_account_root(request, attempts, outcome, None),
        )

    outcome = SelectedSourceReadOutcome.CONTRADICTED
    return SelectedSourceReadAccount(
        request=request,
        attempts=attempts,
        outcome=outcome,
        semantic_digest=None,
        account_root=_account_root(request, attempts, outcome, None),
    )


def primary_selected_use(
    selected_set: FinlandSelectedCompilerSourceSet,
) -> FinlandSelectedCompilerSourceUse:
    if len(selected_set.selected_uses) != 1:
        raise ValueError("W3A v0 profiles expect exactly one selected use")
    return selected_set.selected_uses[0]
