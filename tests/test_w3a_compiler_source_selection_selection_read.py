"""Real-owner tests for W3A pure selection + selected-read binding."""

import hashlib
from dataclasses import replace

from lawvm.finland.compiler_source_selection import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
    PinnedUniverseMember,
    SelectedSourceAttemptOutcome,
    SelectedSourceReadAccount,
    SelectedSourceReadAttempt,
    SelectedSourceReadOutcome,
    SelectionSetOutcome,
    bind_selected_source_read,
    build_pinned_candidate_universe,
    check_compiler_source_selection,
    check_selected_source_read_binding,
    make_selected_source_read_request,
    primary_selected_use,
    reviewed_farchive_revision_id,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.check_selected_read import (
    SelectedReadCheckViolation,
)
from lawvm.finland.compiler_source_selection.selected_read import _account_root

_LAB_REQ = replace(
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    claim=replace(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim,
        tip_pin="synthetic_w3a_lab_v0",
    ),
)


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _member(amendment_id: str, payload: bytes, *, language: str = "fi") -> PinnedUniverseMember:
    digest = _digest(payload)
    return PinnedUniverseMember(
        amendment_id=amendment_id,
        edge_kind="amends",
        archive_present=True,
        revision_id=f"rev:{amendment_id}:{digest[:16]}",
        content_digest=digest,
        expression_language=language,
    )


def _primary_universe(*extra: PinnedUniverseMember, include_amending: bool = True):
    tip = _LAB_REQ.claim.tip_pin
    members = list(extra)
    if include_amending:
        members.append(_member("2026/87", b"<amendment id='2026/87'/>"))
    return build_pinned_candidate_universe(
        _LAB_REQ,
        members=tuple(members),
        tip_pin=tip,
    )


def test_pure_selection_produces_set_for_primary_profile() -> None:
    universe = _primary_universe(_member("2025/1", b"<other/>"))
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    assert use.selected_amendment_id == "2026/87"
    assert use.content_digest == _digest(b"<amendment id='2026/87'/>")
    assert check_compiler_source_selection(universe, computation) == ()


def test_pure_selection_ambiguous_on_two_revision_commitments() -> None:
    tip = _LAB_REQ.claim.tip_pin
    a = _member("2026/87", b"<rev-a/>")
    b = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id="rev:2026/87:other",
        content_digest=_digest(b"<rev-b/>"),
        expression_language="fi",
    )
    universe = build_pinned_candidate_universe(
        _LAB_REQ,
        members=(a, b),
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.CONTRADICTED
    assert computation.selected_set is None
    assert check_compiler_source_selection(universe, computation) == ()


def test_pure_selection_refuses_when_required_amending_absent() -> None:
    # Incomplete universe (required amending missing) is refused before handoff.
    universe = _primary_universe(
        _member("2025/1", b"<other/>"), include_amending=False
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.CONTRADICTED
    assert computation.selected_set is None
    assert check_compiler_source_selection(universe, computation) == ()


def test_pure_selection_unavailable_when_expression_language_mismatches() -> None:
    tip = _LAB_REQ.claim.tip_pin
    # Universe closed (amending present), but no eligible FI expression → UNAVAILABLE.
    member = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id="rev:2026/87:sv",
        content_digest=_digest(b"<sv/>"),
        expression_language="sv",
    )
    universe = build_pinned_candidate_universe(
        _LAB_REQ,
        members=(member,),
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.UNAVAILABLE
    assert computation.selected_set is None
    assert check_compiler_source_selection(universe, computation) == ()


def test_pure_selection_refuses_latest_universe_basis() -> None:
    from lawvm.finland.compiler_source_selection.universe import PinnedCandidateUniverse

    tip = _LAB_REQ.claim.tip_pin
    good = _primary_universe()
    bad = PinnedCandidateUniverse(
        requirement_set=good.requirement_set,
        members=good.members,
        population_root=good.population_root,
        universe_basis="latest_cached_editorial",
    )
    computation = select_compiler_sources(bad)
    assert computation.outcome is SelectionSetOutcome.CONTRADICTED
    assert computation.selected_set is None


def test_sv_language_is_not_eligible_for_fi_requirement() -> None:
    tip = _LAB_REQ.claim.tip_pin
    universe = build_pinned_candidate_universe(
        _LAB_REQ,
        members=(_member("2026/87", b"<sv/>", language="sv"),),
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.UNAVAILABLE


def test_selected_read_digest_mismatch_contradicts_even_if_labeled_produced() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    request = make_selected_source_read_request(use)
    wrong = _digest(b"<tampered/>")
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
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
    request = make_selected_source_read_request(use)
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=None,
                outcome=SelectedSourceAttemptOutcome.UNAVAILABLE,
            ),
        ),
    )
    assert account.outcome is SelectedSourceReadOutcome.UNAVAILABLE
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert check_selected_source_read_binding(account) == ()


def test_selected_read_replica_failover_preserves_semantic_digest() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    request = make_selected_source_read_request(use)
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=None,
                outcome=SelectedSourceAttemptOutcome.UNAVAILABLE,
            ),
            SelectedSourceReadAttempt(
                replica_id="replica-b",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert account.outcome is SelectedSourceReadOutcome.PRODUCED
    assert account.semantic_digest == use.content_digest
    assert check_selected_source_read_binding(account) == ()


def test_revision_substitution_attempt_is_contradicted() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    request = make_selected_source_read_request(use)
    account = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id="2025/1",
                expected_digest=use.content_digest,
                observed_digest=use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert account.outcome is SelectedSourceReadOutcome.CONTRADICTED
    assert check_selected_source_read_binding(account) == ()


def test_unsupported_source_unit_scope_refuses_selection() -> None:
    tip = _LAB_REQ.claim.tip_pin
    req = replace(
        _LAB_REQ,
        requirements=(
            replace(
                _LAB_REQ.requirements[0],
                source_unit_scope="comparison_editorial_xml",
            ),
        ),
    )
    universe = build_pinned_candidate_universe(
        req,
        members=(_member("2026/87", b"<amendment id='2026/87'/>"),),
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.CONTRADICTED
    assert computation.selected_set is None
    assert check_compiler_source_selection(universe, computation) == ()


def test_claim_affected_disagreement_refuses_selection() -> None:
    tip = _LAB_REQ.claim.tip_pin
    req = replace(
        _LAB_REQ,
        claim=replace(_LAB_REQ.claim, affected_work_id="2099/1"),
    )
    universe = build_pinned_candidate_universe(
        req,
        members=(_member("2026/87", b"<amendment id='2026/87'/>"),),
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.CONTRADICTED
    assert check_compiler_source_selection(universe, computation) == ()


def test_fi_sv_same_digest_does_not_select_sv_for_fi_requirement() -> None:
    tip = _LAB_REQ.claim.tip_pin
    payload = b"<amendment id='2026/87'/>"
    digest = _digest(payload)
    fi = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=f"rev:2026/87:{digest[:16]}",
        content_digest=digest,
        expression_language="fi",
    )
    sv = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=f"rev:2026/87:{digest[:16]}",
        content_digest=digest,
        expression_language="sv",
    )
    universe = build_pinned_candidate_universe(
        _LAB_REQ,
        members=(fi, sv),
        tip_pin=tip,
    )
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    assert use.expression_language == "fi"
    assert check_compiler_source_selection(universe, computation) == ()


def test_checker_rejects_mutated_binder_that_ignores_contradicted_attempt() -> None:
    """Producer-only mutation: exact digest despite CONTRADICTED attempt.

    A binder that treats matching observed digest as PRODUCED even when the
    attempt status is CONTRADICTED must not pass the independent checker.
    Honest primary and replication accounts still accept.
    """
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    request = make_selected_source_read_request(use)
    contradicted_exact = SelectedSourceReadAttempt(
        replica_id="replica-a",
        selected_amendment_id=use.selected_amendment_id,
        expected_digest=use.content_digest,
        observed_digest=use.content_digest,
        outcome=SelectedSourceAttemptOutcome.CONTRADICTED,
    )
    honest = bind_selected_source_read(request, (contradicted_exact,))
    assert honest.outcome is SelectedSourceReadOutcome.CONTRADICTED
    assert check_selected_source_read_binding(honest) == ()

    # Mutated binder shape: ignore attempt CONTRADICTED when digest matches.
    forged = SelectedSourceReadAccount(
        request=request,
        attempts=(contradicted_exact,),
        outcome=SelectedSourceReadOutcome.PRODUCED,
        semantic_digest=use.content_digest,
        account_root=_account_root(
            request,
            (contradicted_exact,),
            SelectedSourceReadOutcome.PRODUCED,
            use.content_digest,
        ),
    )
    violations = check_selected_source_read_binding(forged)
    assert SelectedReadCheckViolation.OUTCOME_MISMATCH in violations
    assert SelectedReadCheckViolation.ACCOUNT_ROOT_MISMATCH in violations

    # Honest primary exact-produced still accepts.
    primary_ok = bind_selected_source_read(
        request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert primary_ok.outcome is SelectedSourceReadOutcome.PRODUCED
    assert check_selected_source_read_binding(primary_ok) == ()

    # Honest replication closed tip still accepts through the same checker.
    replication_digest = "5d3740a6cf311a05064ad4da902404502dcaac89193eded76de23ac3cd41de48"
    tip = FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0.claim.tip_pin
    replication_member = PinnedUniverseMember(
        amendment_id="2026/100",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(replication_digest),
        content_digest=replication_digest,
        expression_language="fi",
    )
    replication_u = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_REPLICATION_V0,
        members=(replication_member,),
        tip_pin=tip,
    )
    replication_sel = select_compiler_sources(replication_u)
    assert replication_sel.outcome is SelectionSetOutcome.PRODUCED
    assert replication_sel.selected_set is not None
    replication_use = primary_selected_use(replication_sel.selected_set)
    replication_req = make_selected_source_read_request(replication_use)
    replication_ok = bind_selected_source_read(
        replication_req,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=replication_use.selected_amendment_id,
                expected_digest=replication_use.content_digest,
                observed_digest=replication_use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert replication_ok.outcome is SelectedSourceReadOutcome.PRODUCED
    assert check_selected_source_read_binding(replication_ok) == ()


def test_arbitrary_request_root_is_checker_violation() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    request = make_selected_source_read_request(use)
    bad = replace(request, request_root="arbitrary-root")
    account = bind_selected_source_read(
        bad,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert check_selected_source_read_binding(account) != ()


def test_request_scope_substitution_under_stale_root_is_checker_violation() -> None:
    universe = _primary_universe()
    computation = select_compiler_sources(universe)
    assert computation.selected_set is not None
    use = primary_selected_use(computation.selected_set)
    # Change scope while retaining the old selected_use_root (Astra F4).
    forged_use = replace(use, source_unit_scope="comparison_editorial_xml")
    request = make_selected_source_read_request(use)
    forged_request = replace(request, selected_use=forged_use)
    account = bind_selected_source_read(
        forged_request,
        (
            SelectedSourceReadAttempt(
                replica_id="replica-a",
                selected_amendment_id=use.selected_amendment_id,
                expected_digest=use.content_digest,
                observed_digest=use.content_digest,
                outcome=SelectedSourceAttemptOutcome.PRODUCED,
            ),
        ),
    )
    assert check_selected_source_read_binding(account) != ()


def test_invented_historical_revision_label_refused_on_closed_tip() -> None:
    from lawvm.finland.compiler_source_selection import (
        PinnedUniverseViolation,
        check_pinned_candidate_universe,
        reviewed_farchive_revision_id,
    )
    from lawvm.finland.source_history_qualification import (
        FI_2026_87_AFFECTING_RAW_WITNESS_HASH,
    )

    tip = FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim.tip_pin
    digest = FI_2026_87_AFFECTING_RAW_WITNESS_HASH.removeprefix("sha256:")
    good = PinnedUniverseMember(
        amendment_id="2026/87",
        edge_kind="amends",
        archive_present=True,
        revision_id=reviewed_farchive_revision_id(digest),
        content_digest=digest,
        expression_language="fi",
    )
    bad = replace(good, revision_id="invented-historical-label")
    good_u = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0, members=(good,), tip_pin=tip
    )
    bad_u = build_pinned_candidate_universe(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0, members=(bad,), tip_pin=tip
    )
    assert check_pinned_candidate_universe(good_u) == ()
    assert (
        PinnedUniverseViolation.REVIEWED_REVISION_MISMATCH
        in check_pinned_candidate_universe(bad_u)
    )
