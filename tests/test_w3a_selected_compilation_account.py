"""Synthetic unit tests for §13.3 selected compilation account carrier (W3A C1 prep)."""

import pytest

from lawvm.finland.compiler_source_selection.selected_compilation_account import (
    OpenSelectedCompilerSourceCompilationSlot,
    SelectedCompilerSourceCompilationAccount,
    SelectedSourceCompilationOutcome,
    bind_policy_on_open_slot,
    build_selected_compilation_account_compilation_contradicted,
    build_selected_compilation_account_compilation_unavailable,
    build_selected_compilation_account_compilation_withheld,
    build_selected_compilation_account_consumed,
    build_selected_compilation_account_read_contradicted,
    build_selected_compilation_account_read_unavailable,
    build_selected_compilation_account_refused_before_policy,
    complete_open_selected_compilation_account,
    seed_open_selected_compilation_account,
    validate_selected_compiler_source_compilation_account,
)
from lawvm.finland.strict_profile import default_finland_strict_profile

_AMENDMENT = "2026/87"
_PARENT = "2023/127"
_INPUT_ROOT = "leaf:fi.w3a.selected_compiler_source_input:test"
_READ_ROOT = "leaf:fi.w3a.selected_read_account:test"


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
        occurrence_count=3,
    )
    assert account.outcome is SelectedSourceCompilationOutcome.CONSUMED
    assert account.occurrence_population_kind == "complete"
    assert account.occurrence_count == 3
    assert account.account_root.startswith("sha256:")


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
            detail=None,
            account_root="bogus",
        )


def test_refusal_outcomes_require_unavailable_or_withheld() -> None:
    read_unavail = build_selected_compilation_account_read_unavailable(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    assert read_unavail.occurrence_population_kind == "unavailable"
    withheld = build_selected_compilation_account_compilation_withheld(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    assert withheld.occurrence_population_kind == "withheld"
    assert withheld.effective_policy_fingerprint is None


def test_refused_before_policy_has_no_fingerprint() -> None:
    account = build_selected_compilation_account_refused_before_policy(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
        withheld=False,
    )
    assert account.effective_policy_fingerprint is None
    assert account.outcome is SelectedSourceCompilationOutcome.READ_UNAVAILABLE


def test_open_slot_completes_to_terminal() -> None:
    open_slot = seed_open_selected_compilation_account(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
    )
    assert type(open_slot) is OpenSelectedCompilerSourceCompilationSlot
    profile = default_finland_strict_profile()
    bound = bind_policy_on_open_slot(
        open_slot,
        strict_profile=profile,
        input_root=_INPUT_ROOT,
        read_account_root=_READ_ROOT,
    )
    completed = complete_open_selected_compilation_account(
        bound,
        outcome=SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE,
        detail="synthetic xml failure",
    )
    assert completed.outcome is SelectedSourceCompilationOutcome.COMPILATION_UNAVAILABLE
    assert completed.input_root == _INPUT_ROOT
    assert completed.effective_policy_fingerprint == tuple(
        sorted(profile.fingerprint_payload().items())
    )


def test_account_root_is_stable_under_recompute() -> None:
    account = build_selected_compilation_account_read_contradicted(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
        read_account_root=_READ_ROOT,
    )
    assert account.account_root == account.recompute_account_root()
    validate_selected_compiler_source_compilation_account(account)


def test_compilation_contradicted_and_unavailable_builders() -> None:
    profile = default_finland_strict_profile().fingerprint_payload()
    unavailable = build_selected_compilation_account_compilation_unavailable(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
        input_root=_INPUT_ROOT,
        read_account_root=_READ_ROOT,
        effective_policy_fingerprint=profile,
    )
    contradicted = build_selected_compilation_account_compilation_contradicted(
        selected_amendment_id=_AMENDMENT,
        parent_id=_PARENT,
        input_root=_INPUT_ROOT,
        read_account_root=_READ_ROOT,
        effective_policy_fingerprint=profile,
    )
    assert unavailable.occurrence_population_kind == "unavailable"
    assert contradicted.occurrence_population_kind == "unavailable"


def test_seed_rejects_empty_ids() -> None:
    with pytest.raises(ValueError):
        seed_open_selected_compilation_account(
            selected_amendment_id="",
            parent_id=_PARENT,
        )
