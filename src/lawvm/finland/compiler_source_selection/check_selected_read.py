"""Independent checker for selected-source read binding accounts."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
    SelectedSourceReadOutcome,
    bind_selected_source_read,
)


class SelectedReadCheckViolation(StrEnum):
    REQUEST_ROOT_REWRITE = "request_root_rewrite"
    REQUEST_DIGEST_NOT_FROM_USE = "request_digest_not_from_use"
    OUTCOME_MISMATCH = "outcome_mismatch"
    ACCOUNT_ROOT_MISMATCH = "account_root_mismatch"
    DIGEST_MISMATCH_NOT_CONTRADICTED = "digest_mismatch_not_contradicted"
    REVISION_SUBSTITUTION = "revision_substitution"
    SEMANTIC_DIGEST_DRIFT = "semantic_digest_drift"
    EMPTY_ATTEMPTS_NOT_UNAVAILABLE = "empty_attempts_not_unavailable"


def check_selected_source_read_binding(
    account: SelectedSourceReadAccount,
) -> tuple[SelectedReadCheckViolation, ...]:
    """Recompute binding from the account's request + attempts."""
    violations: list[SelectedReadCheckViolation] = []
    expected = bind_selected_source_read(account.request, account.attempts)

    if (
        account.request.expected_content_digest
        != account.request.selected_use.content_digest
    ):
        violations.append(SelectedReadCheckViolation.REQUEST_DIGEST_NOT_FROM_USE)
    if expected.outcome is not account.outcome:
        violations.append(SelectedReadCheckViolation.OUTCOME_MISMATCH)
    if expected.account_root != account.account_root:
        violations.append(SelectedReadCheckViolation.ACCOUNT_ROOT_MISMATCH)
    if expected.request.request_root != account.request.request_root:
        violations.append(SelectedReadCheckViolation.REQUEST_ROOT_REWRITE)

    selected_id = account.request.selected_use.selected_amendment_id
    expected_digest = account.request.expected_content_digest
    for attempt in account.attempts:
        # Substitution/digest mismatch are required to yield CONTRADICTED; they
        # are not themselves checker failures when the account already refuses.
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

    return tuple(dict.fromkeys(violations))
