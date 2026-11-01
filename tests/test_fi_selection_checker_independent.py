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
