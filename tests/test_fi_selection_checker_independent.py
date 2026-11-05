"""Selection checker must not use the producer as its oracle."""

import hashlib
from dataclasses import replace

import pytest

from lawvm.finland.compiler_source_selection.check_selection import (
    SelectionCheckViolation,
    _recomputed_selected_set_root,
    check_compiler_source_selection,
)
from lawvm.finland.compiler_source_selection.requirement import (
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
)
from lawvm.finland.compiler_source_selection.selection import (
    FinlandCompilerSourceSelectionComputation,
    FinlandSelectedCompilerSourceUse,
    RequirementSelectionTerminal,
    SelectionSetOutcome,
    _decision_root,
    select_compiler_sources,
)
from lawvm.finland.compiler_source_selection.universe import (
    PinnedUniverseMember,
    build_pinned_candidate_universe,
)
from lawvm.substrate.roots import leaf_hash

_POLICY = "fi_amendment_instruction_w3a_select_exact_revision_v1"
_OUTSIDE_DIGEST = "f" * 64
_LAB_REQ = replace(
    FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0,
    claim=replace(
        FI_AMENDMENT_INSTRUCTION_W3A_PRIMARY_V0.claim,
        tip_pin="synthetic_w3a_lab_v0",
    ),
)


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _member(
    amendment_id: str, payload: bytes, *, language: str = "fi"
) -> PinnedUniverseMember:
    digest = _digest(payload)
    return PinnedUniverseMember(
        amendment_id=amendment_id,
        edge_kind="amends",
        archive_present=True,
        revision_id=f"rev:{amendment_id}:{digest[:16]}",
        content_digest=digest,
        expression_language=language,
    )


def _universe(*members: PinnedUniverseMember):
    return build_pinned_candidate_universe(
        _LAB_REQ,
        members=members,
        tip_pin=_LAB_REQ.claim.tip_pin,
    )


def _produced_universe():
    return _universe(
        _member("2026/87", b"<amendment id='2026/87'/>"),
        _member("2025/1", b"<other/>"),
    )


def _forbid_producer(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("select_compiler_sources called")

    monkeypatch.setattr(
        "lawvm.finland.compiler_source_selection.selection.select_compiler_sources",
        _boom,
    )
    monkeypatch.setattr(
        "lawvm.finland.compiler_source_selection.check_selection.select_compiler_sources",
        _boom,
        raising=False,
    )


def _echo_producer(
    monkeypatch: pytest.MonkeyPatch,
    computation: FinlandCompilerSourceSelectionComputation,
) -> None:
    def _echo(_universe: object) -> FinlandCompilerSourceSelectionComputation:
        return computation

    monkeypatch.setattr(
        "lawvm.finland.compiler_source_selection.selection.select_compiler_sources",
        _echo,
    )
    monkeypatch.setattr(
        "lawvm.finland.compiler_source_selection.check_selection.select_compiler_sources",
        _echo,
        raising=False,
    )


def _use_root(use: FinlandSelectedCompilerSourceUse, digest: str) -> str:
    return leaf_hash(
        "fi.w3a.selected_use",
        {
            "requirement_id": use.requirement_id,
            "selected_amendment_id": use.selected_amendment_id,
            "selected_revision_id": use.selected_revision_id,
            "content_digest": digest,
            "expression_language": use.expression_language,
            "source_unit_scope": use.source_unit_scope,
            "role": use.role,
            "amending": use.work_binding_amending,
            "affected": use.work_binding_affected,
            "policy": _POLICY,
        },
    )


def _with_outside_digest(
    computation: FinlandCompilerSourceSelectionComputation,
) -> FinlandCompilerSourceSelectionComputation:
    """Self-consistent roots around a digest that is not in the universe."""
    assert computation.selected_set is not None
    use = computation.selected_set.selected_uses[0]
    row = computation.account.requirement_rows[0]
    new_use = replace(
        use,
        content_digest=_OUTSIDE_DIGEST,
        selected_use_root=_use_root(use, _OUTSIDE_DIGEST),
    )
    selected_set = replace(computation.selected_set, selected_uses=(new_use,))
    new_set_root = _recomputed_selected_set_root(
        profile_id=selected_set.profile_id,
        tip_pin=selected_set.tip_pin,
        universe_population_root=computation.universe_population_root,
        selection_decision_root=selected_set.selection_decision_root,
        uses=selected_set.selected_uses,
    )
    selected_set = replace(selected_set, selected_set_root=new_set_root)
    account = replace(
        computation.account,
        requirement_rows=(replace(row, content_digest=_OUTSIDE_DIGEST),),
        selected_set_root=new_set_root,
    )
    return replace(computation, account=account, selected_set=selected_set)


def test_honest_selection_agrees_without_calling_producer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    produced = _produced_universe()
    ambiguous = _universe(
        _member("2026/87", b"<rev-a/>"),
        _member("2026/87", b"<rev-b/>"),
    )
    unavailable = _universe(_member("2026/87", b"<sv/>", language="sv"))
    refused = _universe(_member("2025/1", b"<other/>"))
    computations = [
        select_compiler_sources(universe)
        for universe in (produced, ambiguous, unavailable, refused)
    ]
    assert computations[0].outcome is SelectionSetOutcome.PRODUCED
    assert computations[1].outcome is SelectionSetOutcome.CONTRADICTED
    assert computations[2].outcome is SelectionSetOutcome.UNAVAILABLE
    assert computations[3].outcome is SelectionSetOutcome.CONTRADICTED

    _forbid_producer(monkeypatch)
    for universe, computation in zip(
        (produced, ambiguous, unavailable, refused),
        computations,
        strict=True,
    ):
        assert check_compiler_source_selection(universe, computation) == ()


def test_outside_digest_contradicts_when_producer_echoes_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    forged = _with_outside_digest(honest)
    assert _OUTSIDE_DIGEST not in {member.content_digest for member in universe.members}
    assert forged.selected_set is not None
    assert forged.selected_set.selected_uses[0].content_digest == _OUTSIDE_DIGEST
    assert forged.account.requirement_rows[0].content_digest == _OUTSIDE_DIGEST

    _echo_producer(monkeypatch, forged)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH in violations
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH in violations
    assert SelectionCheckViolation.SELECTED_USE_ROOT_MISMATCH not in violations
    assert SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH not in violations
    assert SelectionCheckViolation.UNIVERSE_ROOT_MISMATCH not in violations


def test_non_selecting_row_cannot_carry_selected_amendment_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _universe(
        _member("2026/87", b"<rev-a/>"),
        _member("2026/87", b"<rev-b/>"),
    )
    computation = select_compiler_sources(universe)
    row = computation.account.requirement_rows[0]
    assert row.terminal is RequirementSelectionTerminal.AMBIGUOUS
    assert row.selected_amendment_id is None
    forged = replace(
        computation,
        account=replace(
            computation.account,
            requirement_rows=(replace(row, selected_amendment_id="2026/87"),),
        ),
    )
    _forbid_producer(monkeypatch)
    assert (
        SelectionCheckViolation.ROW_TERMINAL_MISMATCH
        in check_compiler_source_selection(universe, forged)
    )


def _universe_of(requirement_set, *members: PinnedUniverseMember):
    return build_pinned_candidate_universe(
        requirement_set,
        members=members,
        tip_pin=requirement_set.claim.tip_pin,
    )


def _two_requirement_universe():
    first = _LAB_REQ.requirements[0]
    second = replace(first, requirement_id="req:fi_amendment_instruction:second")
    return _universe_of(
        replace(_LAB_REQ, requirements=(first, second)),
        _member("2026/87", b"<amendment id='2026/87'/>"),
    )


def _cleared_no_eligible(row):
    return replace(
        row,
        terminal=RequirementSelectionTerminal.NO_ELIGIBLE,
        eligible_revision_keys=(),
        selected_amendment_id=None,
        selected_revision_id=None,
        content_digest=None,
    )


def _count_fields(rows) -> dict[str, int]:
    return {
        "declared_requirement_count": len(rows),
        "selected_count": sum(
            row.terminal is RequirementSelectionTerminal.SELECTED for row in rows
        ),
        "no_eligible_count": sum(
            row.terminal is RequirementSelectionTerminal.NO_ELIGIBLE for row in rows
        ),
        "ambiguous_count": sum(
            row.terminal is RequirementSelectionTerminal.AMBIGUOUS for row in rows
        ),
        "contradicted_count": sum(
            row.terminal is RequirementSelectionTerminal.CONTRADICTED for row in rows
        ),
        "universe_refused_count": sum(
            row.terminal is RequirementSelectionTerminal.UNIVERSE_REFUSED for row in rows
        ),
    }


def _false_no_eligible(computation, *, recompute_roots: bool):
    rows = tuple(
        _cleared_no_eligible(row) for row in computation.account.requirement_rows
    )
    decision = computation.account.selection_decision_root
    selected_set = computation.selected_set
    set_root = computation.account.selected_set_root
    if recompute_roots:
        decision = _decision_root(
            computation.requirement_set.claim.profile_id,
            computation.universe_population_root,
            rows,
        )
        assert selected_set is not None
        selected_set = replace(selected_set, selection_decision_root=decision)
        set_root = _recomputed_selected_set_root(
            profile_id=selected_set.profile_id,
            tip_pin=selected_set.tip_pin,
            universe_population_root=computation.universe_population_root,
            selection_decision_root=decision,
            uses=selected_set.selected_uses,
        )
        selected_set = replace(selected_set, selected_set_root=set_root)
    account = replace(
        computation.account,
        requirement_rows=rows,
        selection_decision_root=decision,
        selected_set_root=set_root,
        **_count_fields(rows),
    )
    return replace(computation, account=account, selected_set=selected_set)


def _rehashed_uses(computation, uses):
    assert computation.selected_set is not None
    decision = computation.account.selection_decision_root
    selected_set = replace(
        computation.selected_set,
        selected_uses=uses,
        selection_decision_root=decision,
    )
    set_root = _recomputed_selected_set_root(
        profile_id=selected_set.profile_id,
        tip_pin=selected_set.tip_pin,
        universe_population_root=computation.universe_population_root,
        selection_decision_root=decision,
        uses=uses,
    )
    selected_set = replace(selected_set, selected_set_root=set_root)
    account = replace(computation.account, selected_set_root=set_root)
    return replace(computation, account=account, selected_set=selected_set)


def test_two_requirement_producer_output_agrees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _two_requirement_universe()
    computation = select_compiler_sources(universe)
    assert computation.outcome is SelectionSetOutcome.PRODUCED
    assert computation.selected_set is not None
    assert len(computation.selected_set.selected_uses) == 2
    _forbid_producer(monkeypatch)
    assert check_compiler_source_selection(universe, computation) == ()


def test_false_no_eligible_row_rejected_with_retained_roots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    forged = _false_no_eligible(honest, recompute_roots=False)
    assert forged.outcome is SelectionSetOutcome.PRODUCED
    assert forged.account.selection_decision_root == honest.account.selection_decision_root
    assert forged.selected_set == honest.selected_set
    assert forged.account.no_eligible_count == 1
    _echo_producer(monkeypatch, forged)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH in violations
    assert SelectionCheckViolation.DECISION_ROOT_MISMATCH not in violations


def test_false_no_eligible_row_rejected_when_roots_are_recomputed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    forged = _false_no_eligible(honest, recompute_roots=True)
    assert forged.account.selection_decision_root != honest.account.selection_decision_root
    assert forged.selected_set is not None
    assert honest.selected_set is not None
    assert forged.selected_set.selected_set_root != honest.selected_set.selected_set_root
    _echo_producer(monkeypatch, forged)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH in violations
    assert SelectionCheckViolation.DECISION_ROOT_MISMATCH in violations
    assert SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH not in violations


def test_withheld_outcome_cannot_keep_a_selected_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    forged = replace(
        honest,
        outcome=SelectionSetOutcome.WITHHELD,
        selected_set=None,
        account=replace(honest.account, selected_set_root=None),
    )
    assert forged.account.requirement_rows[0].terminal is (
        RequirementSelectionTerminal.SELECTED
    )
    _forbid_producer(monkeypatch)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.OUTCOME_MISMATCH in violations
    assert SelectionCheckViolation.SELECTED_SET_ABSENT in violations
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH not in violations


def test_arbitrary_decision_root_rejected_when_set_root_is_rehashed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    assert honest.selected_set is not None
    decision = "sha256:" + ("ab" * 32)
    selected_set = replace(honest.selected_set, selection_decision_root=decision)
    set_root = _recomputed_selected_set_root(
        profile_id=selected_set.profile_id,
        tip_pin=selected_set.tip_pin,
        universe_population_root=honest.universe_population_root,
        selection_decision_root=decision,
        uses=selected_set.selected_uses,
    )
    selected_set = replace(selected_set, selected_set_root=set_root)
    forged = replace(
        honest,
        selected_set=selected_set,
        account=replace(
            honest.account,
            selection_decision_root=decision,
            selected_set_root=set_root,
        ),
    )
    _echo_producer(monkeypatch, forged)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.DECISION_ROOT_MISMATCH in violations
    assert SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH not in violations
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH not in violations


def test_foreign_work_binding_rejected_on_rehashed_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    assert honest.selected_set is not None
    use = honest.selected_set.selected_uses[0]
    cases = (
        replace(use, work_binding_affected="1889/1"),
        replace(use, work_binding_amending="1889/1"),
    )
    for draft in cases:
        rebound = replace(draft, selected_use_root=_use_root(draft, draft.content_digest))
        forged = _rehashed_uses(honest, (rebound,))
        _echo_producer(monkeypatch, forged)
        violations = check_compiler_source_selection(universe, forged)
        assert SelectionCheckViolation.SELECTED_USE_FIELD_MISMATCH in violations
        assert SelectionCheckViolation.SELECTED_USE_ROOT_MISMATCH not in violations
        assert SelectionCheckViolation.DECISION_ROOT_MISMATCH not in violations


def test_omitted_selected_use_breaks_the_requirement_bijection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _two_requirement_universe()
    honest = select_compiler_sources(universe)
    assert honest.selected_set is not None
    assert len(honest.selected_set.selected_uses) == 2
    forged = _rehashed_uses(honest, honest.selected_set.selected_uses[:1])
    _echo_producer(monkeypatch, forged)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.ROW_POPULATION_MISMATCH in violations
    assert SelectionCheckViolation.DECISION_ROOT_MISMATCH not in violations
    assert SelectionCheckViolation.SELECTED_SET_ROOT_MISMATCH not in violations


def test_duplicate_selected_use_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    assert honest.selected_set is not None
    use = honest.selected_set.selected_uses[0]
    forged = replace(
        honest,
        selected_set=replace(honest.selected_set, selected_uses=(use, use)),
    )
    _forbid_producer(monkeypatch)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.ROW_POPULATION_MISMATCH in violations


def test_changed_eligible_population_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    row = honest.account.requirement_rows[0]
    phantom = row.eligible_revision_keys + (
        ("2026/87", "rev:phantom", "ab" * 32, "fi"),
    )
    false_row = replace(row, eligible_revision_keys=phantom)
    decision = _decision_root(
        honest.requirement_set.claim.profile_id,
        honest.universe_population_root,
        (false_row,),
    )
    assert honest.selected_set is not None
    selected_set = replace(honest.selected_set, selection_decision_root=decision)
    set_root = _recomputed_selected_set_root(
        profile_id=selected_set.profile_id,
        tip_pin=selected_set.tip_pin,
        universe_population_root=honest.universe_population_root,
        selection_decision_root=decision,
        uses=selected_set.selected_uses,
    )
    forged = replace(
        honest,
        selected_set=replace(selected_set, selected_set_root=set_root),
        account=replace(
            honest.account,
            requirement_rows=(false_row,),
            selection_decision_root=decision,
            selected_set_root=set_root,
        ),
    )
    _forbid_producer(monkeypatch)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.ROW_POPULATION_MISMATCH in violations
    assert SelectionCheckViolation.DECISION_ROOT_MISMATCH in violations
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH not in violations


def test_unsupported_relation_rejects_a_produced_forgery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    member = _member("2026/87", b"<amendment id='2026/87'/>")
    produced = select_compiler_sources(_universe(member))
    currentness = replace(
        _LAB_REQ, claim=replace(_LAB_REQ.claim, currentness_required=True)
    )
    foreign_scope = replace(
        _LAB_REQ.requirements[0], source_unit_scope="statute_body_xml"
    )
    scoped = replace(_LAB_REQ, requirements=(foreign_scope,))
    for requirement_set in (currentness, scoped):
        universe = _universe_of(requirement_set, member)
        refused = select_compiler_sources(universe)
        assert refused.outcome is SelectionSetOutcome.CONTRADICTED
        assert check_compiler_source_selection(universe, refused) == ()
        forged = replace(produced, requirement_set=requirement_set)
        _echo_producer(monkeypatch, forged)
        violations = check_compiler_source_selection(universe, forged)
        assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH in violations
        assert SelectionCheckViolation.OUTCOME_MISMATCH in violations


def test_foreign_selected_set_profile_is_rejected_after_rehash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = _produced_universe()
    honest = select_compiler_sources(universe)
    assert honest.selected_set is not None
    selected_set = replace(honest.selected_set, profile_id="fi_other_profile")
    set_root = _recomputed_selected_set_root(
        profile_id=selected_set.profile_id,
        tip_pin=selected_set.tip_pin,
        universe_population_root=honest.universe_population_root,
        selection_decision_root=selected_set.selection_decision_root,
        uses=selected_set.selected_uses,
    )
    forged = replace(
        honest,
        selected_set=replace(selected_set, selected_set_root=set_root),
        account=replace(honest.account, selected_set_root=set_root),
    )
    _forbid_producer(monkeypatch)
    violations = check_compiler_source_selection(universe, forged)
    assert SelectionCheckViolation.SELECTED_SET_PROFILE_MISMATCH in violations
    assert SelectionCheckViolation.DECISION_ROOT_MISMATCH not in violations
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH not in violations


def test_produced_over_archive_missing_universe_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    present = _produced_universe()
    produced = select_compiler_sources(present)
    missing = _universe(
        *(
            replace(member, archive_present=False)
            if member.amendment_id == "2026/87"
            else member
            for member in present.members
        )
    )
    refused = select_compiler_sources(missing)
    assert refused.outcome is SelectionSetOutcome.CONTRADICTED
    assert check_compiler_source_selection(missing, refused) == ()
    assert produced.selected_set is not None
    decision = _decision_root(
        produced.requirement_set.claim.profile_id,
        missing.population_root,
        produced.account.requirement_rows,
    )
    selected_set = replace(produced.selected_set, selection_decision_root=decision)
    set_root = _recomputed_selected_set_root(
        profile_id=selected_set.profile_id,
        tip_pin=selected_set.tip_pin,
        universe_population_root=missing.population_root,
        selection_decision_root=decision,
        uses=selected_set.selected_uses,
    )
    forged = replace(
        produced,
        universe_population_root=missing.population_root,
        selected_set=replace(selected_set, selected_set_root=set_root),
        account=replace(
            produced.account,
            selection_decision_root=decision,
            selected_set_root=set_root,
        ),
    )
    _echo_producer(monkeypatch, forged)
    violations = check_compiler_source_selection(missing, forged)
    assert SelectionCheckViolation.ROW_TERMINAL_MISMATCH in violations
    assert SelectionCheckViolation.OUTCOME_MISMATCH in violations
    assert SelectionCheckViolation.SELECTED_USE_ROOT_MISMATCH not in violations
