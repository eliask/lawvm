"""Synthetic unit tests for §13.3 selected compilation account carrier."""

import pytest

from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    OpenSelectedCompilerSourceCompilationSlot,
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
    bind_occurrence_population_on_open_slot,
    bind_policy_on_open_slot,
    build_selected_compilation_account_compilation_contradicted,
    build_selected_compilation_account_compilation_unavailable,
    build_selected_compilation_account_compilation_withheld,
    build_selected_compilation_account_consumed,
    build_selected_compilation_account_read_contradicted,
    build_selected_compilation_account_read_unavailable,
    build_selected_compilation_account_refused_before_policy,
    complete_open_selected_compilation_account,
    recompute_occurrence_population_root,
    seed_open_selected_compilation_account,
    validate_selected_compiler_source_compilation_account,
)
from lawvm.finland.strict_profile import default_finland_strict_profile

_AMENDMENT = "2026/87"
_PARENT = "2023/127"
_INPUT_ROOT = "leaf:fi.selected_compiler_source_input:test"
_READ_ROOT = "leaf:fi.selected_read_account:test"
_OWNER_ROOT = "sha256:" + ("a" * 64)
_OCC_IDS = (
    "leaf:fi.source_expression.occurrence:a",
    "leaf:fi.source_expression.occurrence:b",
    "leaf:fi.source_expression.occurrence:c",
)
_OCC_ROOT = recompute_occurrence_population_root(
    _OCC_IDS,
    owner_commitment_root=_OWNER_ROOT,
)


def test_outcome_labels_match_program_section_13_3() -> None:
    assert set(SelectedSourceCompilationOutcome) == {
        SelectedSourceCompilationOutcome.CONSUMED,
        SelectedSourceCompilationOutcome.READ_UNAVAILABLE,
        SelectedSourceCompilationOutcome.READ_CONTRADICTED,
        SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
        SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
        SelectedSourceCompilationOutcome.COMPILATION_CONTRADICTED,
    }
    assert (
        str(SelectedSourceCompilationOutcome.CONSUMED)
        == "SelectedSourceConsumedByCompiler"
    )


def test_consumed_requires_complete_population() -> None:
    profile = default_finland_strict_profile().fingerprint_payload()
    account = build_selected_compilation_account_consumed(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
        input_root=_INPUT_ROOT,
        read_account_root=_READ_ROOT,
        effective_policy_fingerprint=profile,
        occurrence_population_root=_OCC_ROOT,
        occurrence_owner_commitment_root=_OWNER_ROOT,
        occurrence_ids=_OCC_IDS,
    )
    assert account.outcome is SelectedSourceCompilationOutcome.CONSUMED
    assert account.occurrence_population_kind == "complete"
    assert account.occurrence_count == 3
    assert account.occurrence_population_root == _OCC_ROOT
    assert account.occurrence_owner_commitment_root == _OWNER_ROOT
    assert account.occurrence_ids == _OCC_IDS
    assert account.account_root.startswith("sha256:")
    validate_selected_compiler_source_compilation_account(account)


def test_consumed_rejects_withheld_population_kind() -> None:
    profile = tuple(
        sorted(default_finland_strict_profile().fingerprint_payload().items())
    )
    with pytest.raises(ValueError, match="occurrence_population_kind"):
        SelectedCompilerSourceCompilationAccount(
            outcome=SelectedSourceCompilationOutcome.CONSUMED,
            selected_amendment_id=_AMENDMENT,
            parent_id=_PARENT,
            input_root=_INPUT_ROOT,
            read_account_root=_READ_ROOT,
            effective_policy_fingerprint=profile,
            occurrence_population_kind="withheld",
            occurrence_count=0,
            occurrence_population_root=None,
            occurrence_owner_commitment_root=None,
            occurrence_ids=(),
            detail=None,
            account_root="bogus",
        )


def test_consumed_rejects_omitted_population_root() -> None:
    profile = tuple(
        sorted(default_finland_strict_profile().fingerprint_payload().items())
    )
    with pytest.raises(ValueError, match="occurrence_population_root"):
        SelectedCompilerSourceCompilationAccount(
            outcome=SelectedSourceCompilationOutcome.CONSUMED,
            selected_amendment_id=_AMENDMENT,
            parent_id=_PARENT,
            input_root=_INPUT_ROOT,
            read_account_root=_READ_ROOT,
            effective_policy_fingerprint=profile,
            occurrence_population_kind="complete",
            occurrence_count=len(_OCC_IDS),
            occurrence_population_root=None,
            occurrence_owner_commitment_root=_OWNER_ROOT,
            occurrence_ids=_OCC_IDS,
            detail=None,
            account_root="bogus",
        )


def test_consumed_rejects_omitted_owner_commitment_root() -> None:
    profile = tuple(
        sorted(default_finland_strict_profile().fingerprint_payload().items())
    )
    with pytest.raises(ValueError, match="occurrence_owner_commitment_root"):
        SelectedCompilerSourceCompilationAccount(
            outcome=SelectedSourceCompilationOutcome.CONSUMED,
            selected_amendment_id=_AMENDMENT,
            parent_id=_PARENT,
            input_root=_INPUT_ROOT,
            read_account_root=_READ_ROOT,
            effective_policy_fingerprint=profile,
            occurrence_population_kind="complete",
            occurrence_count=len(_OCC_IDS),
            occurrence_population_root=_OCC_ROOT,
            occurrence_owner_commitment_root=None,
            occurrence_ids=_OCC_IDS,
            detail=None,
            account_root="bogus",
        )


def test_consumed_rejects_substituted_population_root() -> None:
    profile = default_finland_strict_profile().fingerprint_payload()
    with pytest.raises(ValueError, match="occurrence_population_root"):
        build_selected_compilation_account_consumed(
            selected_amendment_id=_AMENDMENT,
            parent_id=_PARENT,
            input_root=_INPUT_ROOT,
            read_account_root=_READ_ROOT,
            effective_policy_fingerprint=profile,
            occurrence_population_root="sha256:substituted",
            occurrence_owner_commitment_root=_OWNER_ROOT,
            occurrence_ids=_OCC_IDS,
        )


def test_consumed_rejects_same_count_different_population() -> None:
    profile = default_finland_strict_profile().fingerprint_payload()
    other_ids = (
        "leaf:fi.source_expression.occurrence:x",
        "leaf:fi.source_expression.occurrence:y",
        "leaf:fi.source_expression.occurrence:z",
    )
    other_root = recompute_occurrence_population_root(
        other_ids,
        owner_commitment_root=_OWNER_ROOT,
    )
    assert len(other_ids) == len(_OCC_IDS)
    assert other_root != _OCC_ROOT
    with pytest.raises(ValueError, match="occurrence_population_root"):
        SelectedCompilerSourceCompilationAccount(
            outcome=SelectedSourceCompilationOutcome.CONSUMED,
            selected_amendment_id=_AMENDMENT,
            parent_id=_PARENT,
            input_root=_INPUT_ROOT,
            read_account_root=_READ_ROOT,
            effective_policy_fingerprint=tuple(sorted(profile.items())),
            occurrence_population_kind="complete",
            occurrence_count=3,
            occurrence_population_root=other_root,
            occurrence_owner_commitment_root=_OWNER_ROOT,
            occurrence_ids=_OCC_IDS,
            detail=None,
            account_root="bogus",
        )


def test_refusal_outcomes_require_unavailable_or_withheld() -> None:
    read_unavail = build_selected_compilation_account_read_unavailable(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    assert read_unavail.occurrence_population_kind == "unavailable"
    assert read_unavail.occurrence_count == 0
    assert read_unavail.occurrence_ids == ()
    assert read_unavail.occurrence_owner_commitment_root is None
    withheld = build_selected_compilation_account_compilation_withheld(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    assert withheld.occurrence_population_kind == "withheld"
    assert withheld.effective_policy_fingerprint is None


def test_withheld_cannot_claim_complete_population() -> None:
    with pytest.raises(ValueError, match="unavailable\\|withheld|complete"):
        SelectedCompilerSourceCompilationAccount(
            outcome=SelectedSourceCompilationOutcome.COMPILATION_WITHHELD,
            selected_amendment_id=_AMENDMENT,
            parent_id=_PARENT,
            input_root=None,
            read_account_root=None,
            effective_policy_fingerprint=None,
            occurrence_population_kind="complete",
            occurrence_count=1,
            occurrence_population_root=_OCC_ROOT,
            occurrence_owner_commitment_root=_OWNER_ROOT,
            occurrence_ids=_OCC_IDS[:1],
            detail=None,
            account_root="bogus",
        )


def test_refused_before_policy_has_no_fingerprint() -> None:
    account = build_selected_compilation_account_refused_before_policy(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
        withheld=False,
    )
    assert account.effective_policy_fingerprint is None
    assert account.outcome is SelectedSourceCompilationOutcome.READ_UNAVAILABLE


def test_open_slot_seed_bind_complete_consumed() -> None:
    slot = seed_open_selected_compilation_account(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    assert type(slot) is OpenSelectedCompilerSourceCompilationSlot
    profile = default_finland_strict_profile()
    slot = bind_policy_on_open_slot(
        slot,
        strict_profile=profile,
        input_root=_INPUT_ROOT,
        read_account_root=_READ_ROOT,
    )
    single_ids = (_OCC_IDS[0],)
    slot = bind_occurrence_population_on_open_slot(
        slot,
        occurrence_population_root=recompute_occurrence_population_root(
            single_ids,
            owner_commitment_root=_OWNER_ROOT,
        ),
        occurrence_owner_commitment_root=_OWNER_ROOT,
        occurrence_ids=single_ids,
    )
    account = complete_open_selected_compilation_account(
        slot,
        outcome=SelectedSourceCompilationOutcome.CONSUMED,
    )
    assert account.occurrence_count == 1
    assert account.occurrence_ids == single_ids
    assert account.occurrence_owner_commitment_root == _OWNER_ROOT
    validate_selected_compiler_source_compilation_account(account)


def test_complete_consumed_rejects_missing_population() -> None:
    slot = seed_open_selected_compilation_account(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    slot = bind_policy_on_open_slot(
        slot,
        strict_profile=default_finland_strict_profile(),
        input_root=_INPUT_ROOT,
        read_account_root=_READ_ROOT,
    )
    with pytest.raises(ValueError, match="occurrence population"):
        complete_open_selected_compilation_account(
            slot,
            outcome=SelectedSourceCompilationOutcome.CONSUMED,
        )


def test_unavailable_and_contradicted_builders() -> None:
    unavailable = build_selected_compilation_account_compilation_unavailable(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    contradicted = build_selected_compilation_account_compilation_contradicted(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    read_contradicted = build_selected_compilation_account_read_contradicted(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    assert unavailable.outcome is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
    assert contradicted.outcome is SelectedSourceCompilationOutcome.COMPILATION_CONTRADICTED
    assert read_contradicted.outcome is SelectedSourceCompilationOutcome.READ_CONTRADICTED
