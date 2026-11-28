"""PlannedGenesisOrigin carrier and independent partition/date checker."""

from dataclasses import replace

import pytest

from lawvm.core.timeline_plan import (
    GenesisMemberDateBinding,
    GenesisWave,
    PlannedGenesisOrigin,
    WithheldGenesisMember,
    WithheldGenesisTerminal,
    check_planned_genesis_origin,
)

_PROGRAMME = "sha256:" + "1" * 64
_POLICY = "sha256:" + "2" * 64
_APPLICABILITY = "sha256:" + "3" * 64
_REASON = "sha256:" + "4" * 64
_MEMBERS = tuple(f"sha256:{index:064x}" for index in range(1, 4))
_BINDINGS = tuple(
    GenesisMemberDateBinding(member_ref=member, calendar_date="2023-01-31")
    for member in _MEMBERS
)


def _origin(
    *,
    waves: tuple[GenesisWave, ...] | None = None,
    withheld: tuple[WithheldGenesisMember, ...] = (),
) -> PlannedGenesisOrigin:
    return PlannedGenesisOrigin(
        programme_reference_root=_PROGRAMME,
        member_refs=_MEMBERS,
        waves=waves
        if waves is not None
        else (GenesisWave(instant="2023-01-31", member_refs=_MEMBERS),),
        withheld_members=withheld,
        branch_id="enacted",
        applicability_root=_APPLICABILITY,
        policy_id="fi.planned_genesis.single_wave",
        policy_root=_POLICY,
    )


def _check(
    origin: PlannedGenesisOrigin,
    bindings: tuple[GenesisMemberDateBinding, ...] = _BINDINGS,
) -> tuple[str, ...]:
    return check_planned_genesis_origin(
        origin,
        programme_reference_root=_PROGRAMME,
        member_refs=_MEMBERS,
        member_date_bindings=bindings,
        closure_dates=("2023-01-31", "2023-06-01"),
        branch_id="enacted",
        applicability_root=_APPLICABILITY,
        policy_id="fi.planned_genesis.single_wave",
        policy_root=_POLICY,
    )


def test_one_wave_partitions_every_member_and_derives_its_root() -> None:
    origin = _origin()
    assert origin.member_population_root.startswith("sha256:")
    assert origin.origin_root.startswith("sha256:")
    assert origin.single_wave_instant() == "2023-01-31"
    assert _check(origin) == ()


def test_multi_wave_origin_keeps_source_owned_instants() -> None:
    origin = _origin(
        waves=(
            GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[:2]),
            GenesisWave(instant="2023-06-01", member_refs=_MEMBERS[2:]),
        )
    )
    assert origin.single_wave_instant() is None
    assert _check(
        origin,
        (
            *(
                GenesisMemberDateBinding(
                    member_ref=member, calendar_date="2023-01-31"
                )
                for member in _MEMBERS[:2]
            ),
            *(
                GenesisMemberDateBinding(
                    member_ref=member, calendar_date="2023-06-01"
                )
                for member in _MEMBERS[2:]
            ),
        ),
    ) == ()


def test_withheld_member_is_not_placed_in_a_wave() -> None:
    origin = _origin(
        waves=(GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[:2]),),
        withheld=(
            WithheldGenesisMember(
                member_ref=_MEMBERS[2],
                terminal=WithheldGenesisTerminal.UNRESOLVED,
                reason_root=_REASON,
            ),
        ),
    )
    assert origin.single_wave_instant() is None
    assert _check(origin, bindings=_BINDINGS[:2]) == ()


@pytest.mark.parametrize(
    "waves,withheld,expected",
    (
        (
            (GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[:2]),),
            (),
            "not total over the programme population",
        ),
        (
            (
                GenesisWave(instant="2023-01-31", member_refs=_MEMBERS),
                GenesisWave(instant="2023-06-01", member_refs=_MEMBERS[2:]),
            ),
            (),
            "a programme member may appear in only one wave",
        ),
    ),
)
def test_incomplete_or_duplicate_partition_refuses(
    waves, withheld, expected
) -> None:
    with pytest.raises(ValueError, match=expected):
        _origin(waves=waves, withheld=withheld)


def test_member_cannot_be_both_waved_and_withheld() -> None:
    with pytest.raises(ValueError, match="both waved and withheld"):
        _origin(
            waves=(GenesisWave(instant="2023-01-31", member_refs=_MEMBERS),),
            withheld=(
                WithheldGenesisMember(
                    member_ref=_MEMBERS[0],
                    terminal=WithheldGenesisTerminal.EXCLUDED,
                    reason_root=_REASON,
                ),
            ),
        )


def test_wave_instant_outside_the_source_closure_is_a_checker_violation() -> None:
    origin = replace(
        _origin(),
        waves=(GenesisWave(instant="2024-01-01", member_refs=_MEMBERS),),
    )
    assert "wave_instant_not_in_closure:2024-01-01" in _check(origin)


def test_branch_and_policy_operands_are_checked_not_assumed() -> None:
    origin = _origin()
    violations = check_planned_genesis_origin(
        origin,
        programme_reference_root=_PROGRAMME,
        member_refs=_MEMBERS,
        member_date_bindings=_BINDINGS,
        closure_dates=("2023-01-31",),
        branch_id="other-branch",
        applicability_root=_APPLICABILITY,
        policy_id="other-policy",
        policy_root=_POLICY,
    )
    assert "branch_mismatch" in violations
    assert "policy_id_mismatch" in violations


def test_coherently_wrong_origin_root_is_rejected() -> None:
    origin = _origin()
    object.__setattr__(origin, "origin_root", "sha256:" + "f" * 64)
    assert _check(origin) == ("origin_root_mismatch",)


def test_checker_retains_multiplicity_beyond_the_constructor() -> None:
    origin = _origin()
    object.__setattr__(
        origin,
        "waves",
        (
            GenesisWave(instant="2023-01-31", member_refs=_MEMBERS),
            GenesisWave(instant="2023-06-01", member_refs=_MEMBERS[:1]),
        ),
    )
    violations = _check(origin)
    assert "member_waved_more_than_once" in violations
    assert "origin_root_mismatch" in violations


def test_checker_recomputes_wave_order_and_unique_instants() -> None:
    origin = _origin(
        waves=(
            GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[:2]),
            GenesisWave(instant="2023-06-01", member_refs=_MEMBERS[2:]),
        )
    )
    object.__setattr__(
        origin,
        "waves",
        (
            GenesisWave(instant="2023-06-01", member_refs=_MEMBERS[:2]),
            GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[2:]),
        ),
    )
    assert "genesis_waves_not_strictly_increasing" in _check(origin)
    object.__setattr__(
        origin,
        "waves",
        (
            GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[:2]),
            GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[2:]),
        ),
    )
    assert "duplicate_genesis_wave_instant" in _check(origin)


def test_checker_rejects_duplicate_withheld_and_wrong_population_root() -> None:
    withheld = WithheldGenesisMember(
        member_ref=_MEMBERS[2],
        terminal=WithheldGenesisTerminal.UNAVAILABLE,
        reason_root=_REASON,
    )
    origin = _origin(
        waves=(GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[:2]),),
        withheld=(withheld,),
    )
    object.__setattr__(origin, "withheld_members", (withheld, withheld))
    assert "member_withheld_more_than_once" in _check(origin)

    origin = _origin()
    object.__setattr__(origin, "member_population_root", "sha256:" + "e" * 64)
    assert "member_population_root_mismatch" in _check(origin)


def test_withheld_terminal_must_be_the_exact_closed_enum() -> None:
    with pytest.raises(TypeError, match="exact enum"):
        WithheldGenesisMember(
            member_ref=_MEMBERS[0],
            terminal="unresolved",  # ty: ignore[invalid-argument-type]
            reason_root=_REASON,
        )


def test_genesis_roots_require_a_full_sha256_digest() -> None:
    with pytest.raises(ValueError, match="exact sha256 root"):
        GenesisMemberDateBinding(
            member_ref="sha256:x", calendar_date="2023-01-31"
        )
    with pytest.raises(ValueError, match="exact sha256 root"):
        GenesisMemberDateBinding(
            member_ref="sha256:" + "g" * 64, calendar_date="2023-01-31"
        )


def test_all_withheld_origin_still_requires_a_wave() -> None:
    withheld = tuple(
        WithheldGenesisMember(
            member_ref=member,
            terminal=WithheldGenesisTerminal.UNRESOLVED,
            reason_root=_REASON,
        )
        for member in _MEMBERS
    )
    with pytest.raises(ValueError, match="at least one wave"):
        PlannedGenesisOrigin(
            programme_reference_root=_PROGRAMME,
            member_refs=_MEMBERS,
            waves=(),
            withheld_members=withheld,
            branch_id="enacted",
            applicability_root=_APPLICABILITY,
            policy_id="fi.planned_genesis.single_wave",
            policy_root=_POLICY,
        )


def test_checker_detects_member_date_disagreement() -> None:
    origin = _origin()
    bindings = (
        GenesisMemberDateBinding(
            member_ref=_MEMBERS[0], calendar_date="2023-06-01"
        ),
        *_BINDINGS[1:],
    )
    assert (
        f"member_date_binding_disagrees:{_MEMBERS[0]}" in _check(origin, bindings)
    )


def test_wave_instants_must_be_strictly_increasing() -> None:
    with pytest.raises(ValueError, match="strictly increasing"):
        _origin(
            waves=(
                GenesisWave(instant="2023-06-01", member_refs=_MEMBERS[:2]),
                GenesisWave(instant="2023-01-31", member_refs=_MEMBERS[2:]),
            )
        )
