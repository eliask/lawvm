"""Independent checker for selected-source read binding accounts."""

from enum import StrEnum

from lawvm.finland.compiler_source_selection.selected_read import (
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
    SelectedSourceReadOutcome,
    bind_selected_source_read,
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

    expected = bind_selected_source_read(account.request, account.attempts)
    if expected.outcome is not account.outcome:
        violations.append(SelectedReadCheckViolation.OUTCOME_MISMATCH)
    if expected.account_root != account.account_root:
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
    if expected.semantic_digest != account.semantic_digest:
        violations.append(SelectedReadCheckViolation.SEMANTIC_DIGEST_DRIFT)

    return tuple(dict.fromkeys(violations))
