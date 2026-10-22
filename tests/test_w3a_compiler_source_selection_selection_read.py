"""Real-owner tests for W3A pure selection + selected-read binding."""

import hashlib

from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAttempt,
    SelectedSourceReadOutcome,
    SelectionSetOutcome,
    bind_selected_source_read,
    build_pinned_candidate_universe,
    check_compiler_source_selection,
    check_selected_source_read_binding,
    make_selected_source_read_request,
    primary_selected_use,
    select_compiler_sources,
)


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _primary_universe(*, include_amending: bool = True, extra: tuple[tuple[str, str], ...] = ()):
    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    edges: list[tuple[str, str]] = list(extra)
    presence: dict[str, bool] = {aid: True for aid, _ in extra}
    if include_amending:
        edges.append(("2026/87", "amends"))
        presence["2026/87"] = True
    return build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
        child_edges=tuple(edges),
        archive_presence=presence,
        tip_pin=tip,
    )


def test_pure_selection_produces_set_for_primary_profile() -> None:
    universe = _primary_universe(extra=(("2025/1", "amends"),))
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    assert use.selected_amendment_id == "2026/87"
    assert check_compiler_source_selection(universe, computation) == ()


def test_pure_selection_unavailable_when_amending_absent() -> None:
    universe = _primary_universe(include_amending=False, extra=(("2025/1", "amends"),))
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.UNAVAILABLE
    assert computation.selected_set is None
    assert check_compiler_source_selection(universe, computation) == ()


def test_selected_read_digest_mismatch_contradicts_even_if_labeled_produced() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    good = _digest(b"<amendment id='2026/87'/>")
    request = make_selected_source_read_request(use, expected_content_digest=good)
    wrong = _digest(b"<tampered/>")
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=good,
                observed_digest=wrong,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert account.outcome is SelectedSourceReadOutcome.CONTRADICTED
    assert check_selected_source_read_binding(account) == ()


def test_selected_read_unavailable_no_reselection() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    good = _digest(b"<amendment id='2026/87'/>")
    request = make_selected_source_read_request(use, expected_content_digest=good)
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=good,
                observed_digest=None,
                outcome=SelectedSourceAttemptOutcome.UNAVAILABLE,
            ),
        ),
    )
    assert account.outcome is SelectedSourceReadOutcome.UNAVAILABLE
    assert account.semantic_digest is None
    # Selection remains historically produced; read does not rewrite it.
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert check_selected_source_read_binding(account) == ()


def test_selected_read_replica_failover_preserves_semantic_digest() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    good = _digest(b"<amendment id='2026/87'/>")
    request = make_selected_source_read_request(use, expected_content_digest=good)
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=good,
                observed_digest=None,
                outcome=SelectedSourceAttemptOutcome.UNAVAILABLE,
            ),
            SelectedSourceReadAttempt(
                replica_id="replica-b",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=good,
                observed_digest=good,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert account.outcome is SelectedSourceReadOutcome.PRODUCED
    assert account.semantic_digest == good
    assert check_selected_source_read_binding(account) == ()


def test_revision_substitution_attempt_is_contradicted() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    good = _digest(b"<amendment id='2026/87'/>")
    request = make_selected_source_read_request(use, expected_content_digest=good)
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id="2025/1",
                expected_digest=good,
                observed_digest=good,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert account.outcome is SelectedSourceReadOutcome.CONTRADICTED
    assert check_selected_source_read_binding(account) == ()
