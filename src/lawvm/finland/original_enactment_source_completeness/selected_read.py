"""Selected-read law for the original act, on the base-source carrier.

Same outcomes as the amendment read binder: empty attempts are unavailable,
digest or replica mismatch is contradicted, and a matching replica produces
one semantic digest. This binder does not reselect and does not accept an
amendment-instruction scope as a replica.
"""

from dataclasses import dataclass

from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceReadOutcome,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    ORIGINAL_ENACTMENT_BYTE_LENGTH,
    ORIGINAL_ENACTMENT_DIGEST,
    ORIGINAL_ENACTMENT_LOCATOR,
    ORIGINAL_ENACTMENT_WORK_ID,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.substrate.roots import leaf_hash


@dataclass(frozen=True, slots=True)
class OriginalEnactmentReadAttempt:
    """One physical span. ``owned_bytes is None`` means the span is unreadable."""

    replica_id: str
    work_id: str
    owned_bytes: bytes | None


@dataclass(frozen=True, slots=True)
class OriginalEnactmentReadAccount:
    outcome: SelectedSourceReadOutcome
    semantic_digest: str | None
    owned_bytes: bytes | None
    byte_length: int | None
    account_root: str
    rejected_replica_ids: tuple[str, ...]


def _root(
    outcome: SelectedSourceReadOutcome,
    semantic_digest: str | None,
    rejected: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.j4.original_enactment.selected_read",
        {
            "expected_digest": ORIGINAL_ENACTMENT_DIGEST,
            "locator": ORIGINAL_ENACTMENT_LOCATOR,
            "outcome": str(outcome),
            "semantic_digest": semantic_digest,
            "rejected_replica_ids": list(rejected),
        },
    )


def bind_original_enactment_read(
    attempts: tuple[OriginalEnactmentReadAttempt, ...],
) -> OriginalEnactmentReadAccount:
    """Bind the Finnish original replica. Other locators are not a second revision."""
    rejected = tuple(
        attempt.replica_id
        for attempt in attempts
        if attempt.replica_id != ORIGINAL_ENACTMENT_LOCATOR
    )
    if not attempts:
        outcome = SelectedSourceReadOutcome.UNAVAILABLE
        return OriginalEnactmentReadAccount(
            outcome=outcome,
            semantic_digest=None,
            owned_bytes=None,
            byte_length=None,
            account_root=_root(outcome, None, rejected),
            rejected_replica_ids=rejected,
        )
    replicas = tuple(
        attempt
        for attempt in attempts
        if attempt.replica_id == ORIGINAL_ENACTMENT_LOCATOR
    )
    if not replicas:
        outcome = SelectedSourceReadOutcome.CONTRADICTED
        return OriginalEnactmentReadAccount(
            outcome=outcome,
            semantic_digest=None,
            owned_bytes=None,
            byte_length=None,
            account_root=_root(outcome, None, rejected),
            rejected_replica_ids=rejected,
        )
    produced: list[bytes] = []
    saw_unreadable = False
    for attempt in replicas:
        if attempt.work_id != ORIGINAL_ENACTMENT_WORK_ID:
            outcome = SelectedSourceReadOutcome.CONTRADICTED
            return OriginalEnactmentReadAccount(
                outcome=outcome,
                semantic_digest=None,
                owned_bytes=None,
                byte_length=None,
                account_root=_root(outcome, None, rejected),
                rejected_replica_ids=rejected,
            )
        if attempt.owned_bytes is None:
            saw_unreadable = True
            continue
        observed = content_digest_witness(attempt.owned_bytes).digest
        if (
            observed != ORIGINAL_ENACTMENT_DIGEST
            or len(attempt.owned_bytes) != ORIGINAL_ENACTMENT_BYTE_LENGTH
        ):
            outcome = SelectedSourceReadOutcome.CONTRADICTED
            return OriginalEnactmentReadAccount(
                outcome=outcome,
                semantic_digest=None,
                owned_bytes=None,
                byte_length=len(attempt.owned_bytes),
                account_root=_root(outcome, None, rejected),
                rejected_replica_ids=rejected,
            )
        produced.append(bytes(attempt.owned_bytes))
    if not produced:
        outcome = (
            SelectedSourceReadOutcome.UNAVAILABLE
            if saw_unreadable
            else SelectedSourceReadOutcome.CONTRADICTED
        )
        return OriginalEnactmentReadAccount(
            outcome=outcome,
            semantic_digest=None,
            owned_bytes=None,
            byte_length=None,
            account_root=_root(outcome, None, rejected),
            rejected_replica_ids=rejected,
        )
    owned = produced[0]
    outcome = SelectedSourceReadOutcome.PRODUCED
    return OriginalEnactmentReadAccount(
        outcome=outcome,
        semantic_digest=ORIGINAL_ENACTMENT_DIGEST,
        owned_bytes=owned,
        byte_length=len(owned),
        account_root=_root(outcome, ORIGINAL_ENACTMENT_DIGEST, rejected),
        rejected_replica_ids=rejected,
    )
