"""Independent checker for selected-source read binding accounts.

Derives the current bounded read aggregation law from carried attempt
evidence. Does not call ``bind_selected_source_read`` as an oracle.
Preserves diagnostic vocabulary and commitment domains.
"""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
    SelectedSourceReadOutcome,
    make_selected_source_read_request,
)
from lawvm.substrate.roots import leaf_hash


class SelectedReadCheckViolation(StrEnum):
    REQUEST_ROOT_REWRITE = "request_root_rewrite"
    REQUEST_DIGEST_NOT_FROM_USE = "request_digest_not_from_use"
    REQUEST_ROOT_NOT_FROM_FIELDS = "request_root_not_from_fields"
    OUTCOME_MISMATCH = "outcome_mismatch"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"
    DIGEST_MISMATCH_NOT_CONTRADICTED = "digest_mismatch_not_contradicted"
    REVISION_SUBSTITUTION = "revision_substitution"
    SEMANTIC_DIGEST_DRIFT = "semantic_digest_drift"
    EMPTY_ATTEMPTS_NOT_UNAVAILABLE = "empty_attempts_not_unavailable"


def check_selected_source_read_binding(
    account: SelectedSourceReadAccount,
) -> tuple[SelectedReadCheckViolation, ...]:
    """Recompute binding and request commitments from carried fields."""
    violations: list[SelectedReadCheckViolation] = []
    use = account.request.selected_use
    expected_request = make_selected_source_read_request(use)
    if account.request.expected_content_digest != use.content_digest:
        violations.append(SelectedReadCheckViolation.REQUEST_DIGEST_NOT_FROM_USE)
    recomputed_use_root = leaf_hash(
        "fi.w3a.selected_use",
        {
            "requirement_id": use.requirement_id,
            "selected_amendment_id": use.selected_amendment_id,
            "selected_revision_id": use.selected_revision_id,
            "content_digest": use.content_digest,
            "expression_language": use.expression_language,
            "source_unit_scope": use.source_unit_scope,
            "role": use.role,
            "amending": use.work_binding_amending,
            "affected": use.work_binding_affected,
            "policy": "fi_amendment_instruction_w3a_select_exact_revision_v1",
        },
    )
    if use.selected_use_root != recomputed_use_root:
        violations.append(SelectedReadCheckViolation.REQUEST_ROOT_NOT_FROM_FIELDS)
    recomputed_root = leaf_hash(
        "fi.w3a.selected_read_request",
        {
            "selected_use_root": use.selected_use_root,
            "selected_amendment_id": use.selected_amendment_id,
            "selected_revision_id": use.selected_revision_id,
            "expected_content_digest": account.request.expected_content_digest,
            "expression_language": use.expression_language,
        },
    )
    if account.request.request_root != recomputed_root:
        violations.append(SelectedReadCheckViolation.REQUEST_ROOT_NOT_FROM_FIELDS)
    if account.request.request_root != expected_request.request_root:
        # Free digest override or field drift vs the selected use.
        violations.append(SelectedReadCheckViolation.REQUEST_ROOT_REWRITE)

    # Independently restate the existing bounded aggregation law. Do not call
    # the producer's bind_selected_source_read for the expected account.
    binding_contradiction = any(
        attempt.selected_amendment_id != use.selected_amendment_id
        or attempt.expected_digest != account.request.expected_content_digest
        or (
            attempt.observed_digest is not None
            and attempt.observed_digest != account.request.expected_content_digest
        )
        for attempt in account.attempts
    )
    exact_produced_present = any(
        attempt.outcome is SelectedSourceAttemptOutcome.PRODUCED
        and attempt.observed_digest == account.request.expected_content_digest
        for attempt in account.attempts
    )
    all_attempts_unavailable = all(
        attempt.outcome is SelectedSourceAttemptOutcome.UNAVAILABLE
        for attempt in account.attempts
    )
    if not account.attempts:
        expected_outcome = SelectedSourceReadOutcome.UNAVAILABLE
    elif binding_contradiction:
        expected_outcome = SelectedSourceReadOutcome.CONTRADICTED
    elif exact_produced_present:
        expected_outcome = SelectedSourceReadOutcome.PRODUCED
    elif all_attempts_unavailable:
        expected_outcome = SelectedSourceReadOutcome.UNAVAILABLE
    else:
        expected_outcome = SelectedSourceReadOutcome.CONTRADICTED

    expected_semantic_digest = (
        account.request.expected_content_digest
        if expected_outcome is SelectedSourceReadOutcome.PRODUCED
        else None
    )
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
        for attempt in account.attempts
    ]
    expected_account_root = leaf_hash(
        "fi.w3a.selected_read_account",
        {
            "request_root": account.request.request_root,
            "outcome": str(expected_outcome),
            "semantic_digest": expected_semantic_digest,
            "attempts": attempt_leaves,
        },
    )
    if expected_outcome is not account.outcome:
        violations.append(SelectedReadCheckViolation.OUTCOME_MISMATCH)
    if expected_account_root != account.account_root:
        violations.append(SelectedReadCheckViolation.ACCOUNT_ROOT_MISMATCH)

    selected_id = use.selected_amendment_id
    expected_digest = account.request.expected_content_digest
    for attempt in account.attempts:
        if (
            attempt.selected_amendment_id != selected_id
            and account.outcome is not SelectedSourceReadOutcome.CONTRADICTED
        ):
            violations.append(SelectedReadCheckViolation.REVISION_SUBSTITUTION)
        if (
            attempt.observed_digest is not None
            and attempt.observed_digest != expected_digest
            and account.outcome is not SelectedSourceReadOutcome.CONTRADICTED
        ):
            violations.append(
                SelectedReadCheckViolation.DIGEST_MISMATCH_NOT_CONTRADICTED
            )
        if (
            attempt.outcome is SelectedSourceAttemptOutcome.PRODUCED
            and attempt.observed_digest is not None
            and attempt.observed_digest != expected_digest
            and account.outcome is SelectedSourceReadOutcome.PRODUCED
        ):
            violations.append(
                SelectedReadCheckViolation.DIGEST_MISMATCH_NOT_CONTRADICTED
            )

    if not account.attempts and account.outcome is not SelectedSourceReadOutcome.UNAVAILABLE:
        violations.append(SelectedReadCheckViolation.EMPTY_ATTEMPTS_NOT_UNAVAILABLE)

    if (
        account.outcome is SelectedSourceReadOutcome.PRODUCED
        and account.semantic_digest != expected_digest
    ):
        violations.append(SelectedReadCheckViolation.SEMANTIC_DIGEST_DRIFT)
    if (
        account.outcome is not SelectedSourceReadOutcome.PRODUCED
        and account.semantic_digest is not None
    ):
        violations.append(SelectedReadCheckViolation.SEMANTIC_DIGEST_DRIFT)
    if expected_semantic_digest != account.semantic_digest:
        violations.append(SelectedReadCheckViolation.SEMANTIC_DIGEST_DRIFT)

    return tuple(dict.fromkeys(violations))
