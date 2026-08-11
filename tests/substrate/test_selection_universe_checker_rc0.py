"""Production-seam tests for the independent FS5 RC0 selection checker."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import pytest

from lawvm.substrate.roots import set_root
from lawvm.substrate.selection_certification_rc import (
    SelectionCandidateUniverseMemberRC0,
    SelectionCompletenessTrustAnchorRC0,
    SelectionUniverseVerificationStatusRC0,
    build_selection_candidate_universe_root_rc0,
)
from lawvm.substrate.selection_universe_checker_rc0 import (
    SelectionAddressOwnershipRC0,
    SelectionCandidateUniverseCheckCodeRC0,
    SelectionCandidateUniverseCheckInputRC0,
    SelectionCandidateUniverseCheckerRC0,
    check_selection_candidate_universe_rc0,
)


def _member(cell: str, fact: str, node: str) -> SelectionCandidateUniverseMemberRC0:
    return SelectionCandidateUniverseMemberRC0(
        cell_id=cell,
        fact_id=fact,
        node_version_id=node,
        rail="permanent",
        effect_interval=("2020-01-01", None),
        scope_predicate_id="scope:total",
    )


def _input(
    members: tuple[SelectionCandidateUniverseMemberRC0, ...],
    *,
    expected_members: tuple[SelectionCandidateUniverseMemberRC0, ...] | None = None,
    selected_address_ids: tuple[str, ...] = (),
    profile_root: str | None = None,
    source_root: str | None = None,
) -> SelectionCandidateUniverseCheckInputRC0:
    expected_universe_root = build_selection_candidate_universe_root_rc0(members)
    expected_profile_root = set_root("selection_profile", ["sha256:profile-leaf"])
    expected_source_root = set_root("source_bundle", ["sha256:source-leaf"])
    return SelectionCandidateUniverseCheckInputRC0(
        members=members,
        expected_members=expected_members,
        trust_anchor=SelectionCompletenessTrustAnchorRC0(
            expected_universe_root=expected_universe_root,
            expected_selection_profile_root=expected_profile_root,
            expected_source_bundle_root=expected_source_root,
        ),
        selection_profile_root=expected_profile_root if profile_root is None else profile_root,
        source_bundle_root=expected_source_root if source_root is None else source_root,
        selected_address_ownership=tuple(
            SelectionAddressOwnershipRC0(cell_id=member.cell_id, address_id=address_id)
            for member, address_id in zip(members, selected_address_ids, strict=True)
        ),
        expected_selected_address_ownership=tuple(
            SelectionAddressOwnershipRC0(cell_id=member.cell_id, address_id=address_id)
            for member, address_id in zip(members, selected_address_ids, strict=True)
        ),
    )


@pytest.fixture
def baseline() -> tuple[
    tuple[SelectionCandidateUniverseMemberRC0, ...],
    SelectionCandidateUniverseCheckInputRC0,
]:
    members = (_member("cell:a", "fact:a", "node:a"), _member("cell:b", "fact:b", "node:b"))
    return members, _input(
        members,
        expected_members=members,
        selected_address_ids=("section:1", "section:2"),
    )


def test_production_checker_seam_verifies_exact_population_and_owner(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    _members, check_input = baseline
    result = check_selection_candidate_universe_rc0(check_input)

    assert result.status is SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
    assert result.derived_universe_root == check_input.trust_anchor.expected_universe_root
    assert result.checker_derived_selected_address_ids == ("section:1", "section:2")
    assert result.replay_authorized is False
    assert result.effect_execution_authorization is False
    assert result.valid


def test_checker_result_commitment_rejects_post_construction_status_tamper(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    _members, check_input = baseline
    result = check_selection_candidate_universe_rc0(check_input)

    object.__setattr__(
        result.verification,
        "selection_universe_status",
        SelectionUniverseVerificationStatusRC0.MISMATCH,
    )

    assert result.verification.result_root_matches_body() is False
    assert result.result_root_matches_body() is False
    assert result.valid is False


def test_named_checker_facade_is_the_same_production_seam(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    _members, check_input = baseline
    result = SelectionCandidateUniverseCheckerRC0.check(check_input)
    assert result.valid


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        ("missing", SelectionCandidateUniverseCheckCodeRC0.MISSING_CELL),
        ("surplus", SelectionCandidateUniverseCheckCodeRC0.SURPLUS_CELL),
        ("duplicate", SelectionCandidateUniverseCheckCodeRC0.DUPLICATE_CELL),
        ("rekeyed", SelectionCandidateUniverseCheckCodeRC0.REKEYED_CELL),
    ],
)
def test_population_mutations_are_named_and_do_not_own_addresses(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
    mutation: str,
    code: SelectionCandidateUniverseCheckCodeRC0,
) -> None:
    members, check_input = baseline
    if mutation == "missing":
        mutated = (members[0],)
    elif mutation == "surplus":
        mutated = (*members, _member("cell:c", "fact:c", "node:c"))
    elif mutation == "duplicate":
        mutated = (members[0], members[0])
    else:
        mutated = (members[0], replace(members[1], cell_id="cell:renamed"))
    # Keep the external expected root/census unchanged while only the checked
    # population mutates; this is the adversarial checker path.
    tampered = replace(check_input, members=mutated)

    result = check_selection_candidate_universe_rc0(tampered)

    assert result.status is SelectionUniverseVerificationStatusRC0.MISMATCH
    assert result.has_code(code)
    assert result.checker_derived_selected_address_ids == ()
    assert result.replay_authorized is False


def test_coherent_reroot_under_stale_anchor_still_fails(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    members, check_input = baseline
    changed = replace(members[0], fact_id="fact:forged")
    tampered = replace(check_input, members=(changed, members[1]))

    result = check_selection_candidate_universe_rc0(tampered)

    assert result.status is SelectionUniverseVerificationStatusRC0.MISMATCH
    assert result.has_code(SelectionCandidateUniverseCheckCodeRC0.CANDIDATE_ROOT_MISMATCH)
    assert result.checker_derived_selected_address_ids == ()


def test_profile_and_source_roots_are_external_bindings_not_producer_status(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    _members, check_input = baseline
    bad_profile = replace(check_input, selection_profile_root=set_root("selection_profile", ["sha256:other"]))
    bad_source = replace(check_input, source_bundle_root=set_root("source_bundle", ["sha256:other"]))

    profile_result = check_selection_candidate_universe_rc0(bad_profile)
    source_result = check_selection_candidate_universe_rc0(bad_source)

    assert profile_result.has_code(SelectionCandidateUniverseCheckCodeRC0.PROFILE_ROOT_MISMATCH)
    assert source_result.has_code(SelectionCandidateUniverseCheckCodeRC0.SOURCE_ROOT_MISMATCH)
    assert not profile_result.valid
    assert not source_result.valid


def test_input_order_does_not_change_root_status_or_issues(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    members, check_input = baseline
    reordered = replace(check_input, members=tuple(reversed(members)), expected_members=tuple(reversed(members)))
    first = check_selection_candidate_universe_rc0(check_input)
    second = check_selection_candidate_universe_rc0(reordered)

    assert second.status is first.status is SelectionUniverseVerificationStatusRC0.VERIFIED_EXACT
    assert second.derived_universe_root == first.derived_universe_root
    assert second.issues == first.issues == ()


def test_missing_observed_binding_is_not_computed_and_owns_no_address(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    _members, check_input = baseline
    missing = replace(check_input, source_bundle_root=None)

    result = check_selection_candidate_universe_rc0(missing)

    assert result.status is SelectionUniverseVerificationStatusRC0.NOT_COMPUTED
    assert result.has_code(SelectionCandidateUniverseCheckCodeRC0.INPUT_MISSING)
    assert result.checker_derived_selected_address_ids == ()
    assert result.replay_authorized is False


def test_producer_authored_status_fields_are_not_an_input_or_authority(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    _members, check_input = baseline
    producer_projection = SimpleNamespace(
        cell_id="cell:a",
        fact_id="fact:a",
        node_version_id="node:a",
        rail="permanent",
        effect_interval=("2020-01-01", None),
        scope_predicate_id="scope:total",
        selection_status="selected",
        eligible=True,
        complete=True,
    )

    with pytest.raises(TypeError):
        replace(check_input, members=(producer_projection,))


def test_checker_rejects_lookalike_input_at_typed_boundary(
    baseline: tuple[
        tuple[SelectionCandidateUniverseMemberRC0, ...],
        SelectionCandidateUniverseCheckInputRC0,
    ],
) -> None:
    _members, check_input = baseline
    lookalike = SimpleNamespace(
        members=check_input.members,
        trust_anchor=check_input.trust_anchor,
        expected_members=check_input.expected_members,
        selection_profile_root=check_input.selection_profile_root,
        source_bundle_root=check_input.source_bundle_root,
        selected_address_ownership=check_input.selected_address_ownership,
        expected_selected_address_ownership=(
            check_input.expected_selected_address_ownership
        ),
    )

    with pytest.raises(
        TypeError,
        match="check_input must be exactly SelectionCandidateUniverseCheckInputRC0",
    ):
        check_selection_candidate_universe_rc0(
            cast(SelectionCandidateUniverseCheckInputRC0, lookalike)
        )
