"""Composition checker on the 2023/127 readiness opt-in.

The opt-in account is the account ``compute_finland_body_fragment_composition``
builds. The default entry receives the nine-member Source5 programme. Neither path mints a checked origin.
"""

from lawvm.finland.enactment_genesis import compute_finland_body_fragment_composition
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    FragmentCompositionOutcome,
    ProgrammeClosureOutcome,
    check_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
)


def test_historical_opt_in_and_current_source_account_both_check_without_origin() -> None:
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
    assert check_finland_body_fragment_composition(request, opted, checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY) == ()
    # The candidate's valid old profile does not choose the current receiver.
    assert check_finland_body_fragment_composition(request, opted)
    from lawvm.finland.enactment_genesis.fragment_programme_checked_reference import assemble_fragment_programme_checked_reference, check_fragment_programme_checked_reference

    old_reference = assemble_fragment_programme_checked_reference(request, genesis, opted, checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY)
    assert check_fragment_programme_checked_reference(request, old_reference, genesis, opted, checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY) == ()
    assert check_fragment_programme_checked_reference(request, old_reference, genesis, opted)
    assert plain.fpcp.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    assert plain.cut4.commitment is not None
    assert opted.cut4.commitment is not None
    assert len(plain.cut2.account.assignments) == len(plain.cut4.commitment.members) == 9
    assert len(opted.cut2.account.assignments) == len(opted.cut4.commitment.members) == 5
    assert plain.outcome is FragmentCompositionOutcome.PRODUCED
    assert plain.cut4.outcome is ProgrammeClosureOutcome.PRODUCED
    assert plain.account.checked_finland_base_origin is None
    assert check_finland_body_fragment_composition(request, plain) == ()
    assert [
        row.payload.calendar_date for row in opted.fpcp.account.temporal_occurrences
    ] == ["2023-01-31"]
