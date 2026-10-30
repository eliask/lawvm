"""Composition checker on the 2023/127 readiness opt-in.

The opt-in account is the account ``compute_finland_body_fragment_composition``
builds. The plain entry stays withheld. Neither path mints a checked origin.
"""

from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    FragmentCompositionOutcome,
    ProgrammeClosureOutcome,
    check_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
)


def test_opt_in_composition_check_is_empty_and_plain_path_stays_withheld() -> None:
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )

    bss, payload, revision_id = _bss_and_bytes_for_work("2023/127")
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    opted = compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=(
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        ),
    )
    plain = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    assert opted.fpcp is not None and plain.fpcp is not None
    assert opted.fpcp.profile_id == (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    )
    assert opted.outcome is FragmentCompositionOutcome.PRODUCED
    assert opted.cut4.outcome is ProgrammeClosureOutcome.PRODUCED
    assert opted.cut4.check_violations == ()
    assert opted.account.checked_finland_base_origin is None
    assert opted.account.legal_state_value is None
    assert opted.account.base_history_origin is None
    assert check_finland_body_fragment_composition(request, opted) == ()
    assert plain.fpcp.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert plain.outcome is FragmentCompositionOutcome.WITHHELD
    assert plain.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
    assert plain.account.checked_finland_base_origin is None
    assert check_finland_body_fragment_composition(request, plain) == ()
    assert [
        row.payload.calendar_date for row in opted.fpcp.account.temporal_occurrences
    ] == ["2023-01-31"]
