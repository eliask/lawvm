"""Citation roots are not adopted from the candidate, and re-entry depth is per context."""

from contextvars import Context
from dataclasses import replace
from typing import cast

import pytest

from lawvm.finland.enactment_genesis.body_fragment_composition import (
    FinlandBaseBodyFragmentComputation,
    FragmentCompositionCheckViolation,
    FragmentElaborationComputation,
    _check_depth,
    _checked_programme_reference_payload,
    _composition_depth,
    _owner_check,
    _source_owned_close_depth,
    _withheld_source_owned_closure,
    check_finland_body_fragment_composition,
    close_source_owned_programme,
    compute_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.account import FinlandEnactmentGenesisComputation
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest
from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import (
    _reference_root,
)


def test_altered_citation_root_is_not_the_expected_programme() -> None:
    """One changed citation root is a whole-work mismatch. The honest receipt is not."""
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )
    from tests.test_fi_parser_denominator_eligibility import _farchive_available

    if not _farchive_available():
        pytest.skip("data/finlex.farchive not present; skipping citation root check")

    bss, payload, revision_id = _bss_and_bytes_for_work("2023/127")
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    programme = composition.whole_work_original.checked_programme
    assert programme is not None
    assert check_finland_body_fragment_composition(request, composition) == ()

    def _with_programme(cited):
        return replace(
            composition,
            whole_work_original=replace(
                composition.whole_work_original,
                checked_programme=cited,
            ),
        )

    stale_composition_root = replace(
        programme,
        composition_root="sha256:" + "ab" * 32,
    )
    assert FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in (
        check_finland_body_fragment_composition(
            request, _with_programme(stale_composition_root)
        )
    )

    rewritten_grouping = replace(
        programme,
        grouping_dependency_evidence_root="sha256:" + "cd" * 32,
    )
    rewritten_grouping = replace(
        rewritten_grouping,
        reference_root=_reference_root(
            _checked_programme_reference_payload(rewritten_grouping)
        ),
    )
    assert rewritten_grouping.reference_root != programme.reference_root
    assert FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in (
        check_finland_body_fragment_composition(
            request, _with_programme(rewritten_grouping)
        )
    )


def test_close_depth_does_not_cross_contexts() -> None:
    """Same-context re-entry withholds. Another context still runs the projection."""
    calls: list[str] = []

    def _project(request, genesis, cut2):
        calls.append("project")
        if calls == ["project"]:
            nested = close_source_owned_programme(request, genesis, cut2)
            assert nested == _withheld_source_owned_closure()
            Context().run(
                lambda: close_source_owned_programme(request, genesis, cut2)
            )
        return _withheld_source_owned_closure(), None

    original = (
        "lawvm.finland.enactment_genesis.body_fragment_composition"
        "._project_source_owned_programme"
    )
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(original, _project)
    try:
        close_source_owned_programme(
            cast(FinlandEnactmentGenesisRequest, None),
            cast(FinlandEnactmentGenesisComputation, None),
            cast(FragmentElaborationComputation, None),
        )
    finally:
        monkeypatch.undo()
    assert calls == ["project", "project"]


def test_composition_and_check_depth_do_not_cross_contexts(monkeypatch: pytest.MonkeyPatch) -> None:
    """A parent context's depth does not make another context look re-entered."""
    nested_flags: list[bool] = []

    def _compute(request, *, observation_genesis, checked_account_profile_id, nested, genesis_check):
        # The public entry never supplies a genesis check result.
        assert genesis_check is None
        nested_flags.append(nested)
        return "composition"

    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.body_fragment_composition"
        "._compute_finland_body_fragment_composition",
        _compute,
    )
    reentered_flags: list[bool] = []

    def _check(request, computation, *, reentered, checked_account_profile_id, genesis_check):
        assert checked_account_profile_id is None and genesis_check is None
        reentered_flags.append(reentered)
        return ()

    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.body_fragment_composition"
        "._check_finland_body_fragment_composition",
        _check,
    )
    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.body_fragment_composition"
        "._composition_shape_violations",
        lambda _computation: (),
    )
    composition_token = _composition_depth.set(1)
    try:
        assert compute_finland_body_fragment_composition(cast(FinlandEnactmentGenesisRequest, None)) == "composition"
        Context().run(lambda: compute_finland_body_fragment_composition(cast(FinlandEnactmentGenesisRequest, None)))
    finally:
        _composition_depth.reset(composition_token)
    assert nested_flags == [True, False]

    check_token = _check_depth.set(1)
    owner_token = _owner_check.set(False)
    try:
        check_finland_body_fragment_composition(
            cast(FinlandEnactmentGenesisRequest, None),
            cast(FinlandBaseBodyFragmentComputation, None),
        )
        Context().run(
            lambda: check_finland_body_fragment_composition(
                cast(FinlandEnactmentGenesisRequest, None),
                cast(FinlandBaseBodyFragmentComputation, None),
            )
        )
    finally:
        _check_depth.reset(check_token)
        _owner_check.reset(owner_token)
    assert reentered_flags == [True, False]
    assert _source_owned_close_depth.get() == 0
    assert _composition_depth.get() == 0
    assert _check_depth.get() == 0
    assert _owner_check.get() is False
