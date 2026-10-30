"""J3 receiving for the native 2023/127 source-construction graph.

The composition entry builds that graph under the readiness id, with both
extension tuples inside the readiness root domain. The source-construction
profile stays unready. Dropping either tuple stays unready. A hand account
with both tuples removed stays unready when the caller passes an empty
violation tuple. The predicate recomputes the checker, and that checker
rejects the account.
"""

from dataclasses import replace

import pytest

from lawvm.finland.enactment_genesis import (
    compute_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    _grouping_dependency_evidence_available,
    _source_owned_temporal_claim_available,
    _successor_profile_account,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
    FragmentProgrammeClaimComputation,
    FragmentProgrammeClaimOutcome,
    GroupingArmDisposition,
    _blocking_disposition_count,
    _recomputed_account_root,
    check_fragment_programme_claims,
    compute_fragment_programme_claims,
    fragment_programme_claim_account_root_for,
    shared_exact_checked_account_ready,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    GENESIS_GROUPING_DEPENDENCY_POPULATION,
    TEMPORAL_APPLICABILITY_POPULATION,
)


def _panel():
    from tests.test_fi_fragment_programme_claims import _span_native

    request, genesis, composition, _span, raw = _span_native()
    kwargs = {
        "cut2_account_root": composition.cut2.account.account_root,
        "ordered_contribution_keys": composition.cut2.account.ordered_contribution_keys,
        "source_bytes": raw,
    }
    source = compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION,
        **kwargs,
    )
    citation = compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION,
        **kwargs,
    )
    combined = compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE,
        **kwargs,
    )
    return request, genesis, composition, source, citation, combined


@pytest.fixture(scope="module")
def j3_panel():
    return _panel()


def _ready(account, violations, request, genesis, composition) -> bool:
    return shared_exact_checked_account_ready(
        account,
        violations,
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )


def _helpers(request, genesis, composition, checked):
    return (
        _source_owned_temporal_claim_available(request, genesis, composition.cut2, checked_account=checked),
        _grouping_dependency_evidence_available(request, genesis, composition.cut2, checked_account=checked),
    )


def _reseal(account, **changes):
    account = replace(account, **changes, account_root="")
    return replace(account, account_root=_recomputed_account_root(account))


def test_wrong_profile_is_not_ready(j3_panel):
    request, genesis, composition, source, citation, combined = j3_panel
    assert source.check_violations == ()
    assert source.account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
    assert source.account.grouping.disposition is GroupingArmDisposition.EVIDENCED_EMPTY_NA
    for computation in (source, citation, combined):
        assert computation.profile_id != (FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY)
        assert _successor_profile_account(computation) is None
        assert _ready(computation.account, computation.check_violations, request, genesis, composition) is False
        assert _helpers(request, genesis, composition, computation) == (False, False)
    first = replace(
        source,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        account=replace(
            source.account,
            profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        ),
    )
    assert _successor_profile_account(first) is None
    assert _ready(first.account, (), request, genesis, composition) is False
    assert (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION
        not in shared_exact_checked_account_ready.__code__.co_consts
    )


def test_source_profile_extension_drop_stays_unready(j3_panel, monkeypatch):
    """Extension edits do not make the source-construction profile ready.

    A readiness-id copy that keeps both tuples has a nonempty recomputed
    root. Leaving the source-construction root in place stays unready.
    Removing either tuple makes that root empty. Removing both tuples
    leaves a hand-built account whose checker is nonempty. A fabricated
    empty violation tuple does not make that account ready: the predicate
    recomputes the checker. The source computation's helpers stay false.
    """
    request, genesis, composition, source, _citation, _combined = j3_panel
    account = source.account
    assert account.table_extensions
    assert account.payment_list_extensions
    assert _ready(account, (), request, genesis, composition) is False
    for changes in (
        {"table_extensions": ()},
        {"payment_list_extensions": ()},
        {"table_extensions": (), "payment_list_extensions": ()},
    ):
        dropped = _reseal(account, **changes)
        assert dropped.profile_id == (FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION)
        assert _ready(dropped, (), request, genesis, composition) is False
    readiness_id = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    with_extensions = replace(account, profile_id=readiness_id)
    recomputed = _recomputed_account_root(with_extensions)
    assert recomputed != ""
    assert with_extensions.account_root != recomputed
    assert _ready(with_extensions, (), request, genesis, composition) is False
    kept = _reseal(account, profile_id=readiness_id)
    assert kept.account_root != ""
    assert kept.table_extensions
    assert kept.payment_list_extensions
    kept_violations = check_fragment_programme_claims(
        request,
        genesis,
        kept,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert kept_violations == ()
    assert _ready(kept, kept_violations, request, genesis, composition) is True
    for changes in (
        {"table_extensions": ()},
        {"payment_list_extensions": ()},
    ):
        one_family = _reseal(kept, **changes)
        assert one_family.account_root == ""
        assert _ready(one_family, (), request, genesis, composition) is False
    with pytest.raises(ValueError, match="fpcp_table_evidence_malformed"):
        fragment_programme_claim_account_root_for(
            profile_id=readiness_id,
            work_id=kept.work_id,
            bound_bss_claim_root=kept.bound_bss_claim_root,
            bound_bss_source_set_root=kept.bound_bss_source_set_root,
            int_p_bank_root=kept.int_p_bank_root,
            cut2_account_root=kept.cut2_account_root,
            ordered_contribution_keys=kept.ordered_contribution_keys,
            occurrence_evidence_roots=(),
            member_summary_roots=(),
            attachment_evidence_root=None,
            grouping_disposition=kept.grouping.disposition,
            grouping_evidence_root=kept.grouping.grouping_evidence_root,
            residual_roots=(),
            coverage_account_root=kept.coverage_account_root,
            empty_coverage_roots=(),
            outcome=kept.outcome,
            table_extensions=kept.table_extensions,
        )
    emptied = _reseal(
        account,
        profile_id=readiness_id,
        table_extensions=(),
        payment_list_extensions=(),
        outcome=FragmentProgrammeClaimOutcome.PRODUCED,
        named_residuals=(),
    )
    assert emptied.account_root != ""
    emptied_violations = check_fragment_programme_claims(
        request,
        genesis,
        emptied,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert emptied_violations
    assert _ready(emptied, (), request, genesis, composition) is False
    assert _ready(emptied, emptied_violations, request, genesis, composition) is False
    import lawvm.finland.enactment_genesis.fragment_programme_claims as claims

    monkeypatch.setattr(claims, "check_fragment_programme_claims", lambda *_args, **_kwargs: ())
    assert _ready(emptied, (), request, genesis, composition) is True
    assert _successor_profile_account(source) is None
    assert _helpers(request, genesis, composition, source) == (False, False)


def test_composition_opt_in_receives_the_native_graph(j3_panel, monkeypatch):
    request, genesis, composition, source, _citation, _combined = j3_panel
    readiness_id = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
    opted = compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=readiness_id,
    )
    assert opted.fpcp is not None
    assert opted.fpcp.profile_id == readiness_id
    assert opted.fpcp.check_violations == ()
    assert opted.fpcp.account.table_extensions
    assert opted.fpcp.account.payment_list_extensions
    assert opted.fpcp.account.account_root != ""
    assert opted.account.checked_finland_base_origin is None
    assert (
        _ready(
            opted.fpcp.account,
            opted.fpcp.check_violations,
            request,
            genesis,
            composition,
        )
        is True
    )
    assert _helpers(request, genesis, composition, opted.fpcp) == (True, True)
    assert _helpers(request, genesis, composition, source) == (False, False)
    kept = _reseal(source.account, profile_id=readiness_id)
    assert opted.fpcp.account == kept

    def forbidden(*_args, **_kwargs):
        raise AssertionError("readiness checker re-entered a producer")

    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.fragment_programme_claims._produce_j3_received_account",
        forbidden,
    )
    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.fragment_programme_claims._produce_source_construction_account",
        forbidden,
    )
    monkeypatch.setattr(
        "lawvm.finland.enactment_genesis.fragment_programme_claims._mark_source_construction",
        forbidden,
    )
    assert (
        check_fragment_programme_claims(
            request,
            genesis,
            opted.fpcp.account,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        )
        == ()
    )


def test_forged_produced_is_not_the_composition_join(j3_panel):
    request, genesis, composition, source, _citation, _combined = j3_panel
    forged_account = _reseal(
        source.account,
        outcome=FragmentProgrammeClaimOutcome.PRODUCED,
        named_residuals=(),
    )
    forged = FragmentProgrammeClaimComputation(
        profile_id=source.profile_id,
        account=forged_account,
        checker_subject_root=source.checker_subject_root,
        check_result_root=source.check_result_root,
        check_violations=(),
    )
    assert forged.account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
    assert _ready(forged.account, (), request, genesis, composition) is False
    assert _successor_profile_account(forged) is None
    opted = compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=(FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION),
    )
    assert opted.fpcp is not None
    assert opted.fpcp.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert _successor_profile_account(opted.fpcp) is None
    assert _helpers(request, genesis, composition, opted.fpcp) == (False, False)
    assert _helpers(request, genesis, composition, forged) == (False, False)


def test_helpers_are_the_predicate(j3_panel):
    request, genesis, composition, source, _citation, _combined = j3_panel
    predicate = _ready(source.account, source.check_violations, request, genesis, composition)
    assert predicate is False
    assert _helpers(request, genesis, composition, source) == (predicate, predicate)
    assert _helpers(request, genesis, composition, None) == (False, False)
    for helper in (
        _source_owned_temporal_claim_available,
        _grouping_dependency_evidence_available,
    ):
        assert "shared_exact_checked_account_ready" in helper.__code__.co_names


def test_zero_blockers_on_an_older_profile_stay_unready(j3_panel):
    request, genesis, composition, source, citation, combined = j3_panel
    assert _blocking_disposition_count(source.account, TEMPORAL_APPLICABILITY_POPULATION) == 0
    assert _blocking_disposition_count(source.account, GENESIS_GROUPING_DEPENDENCY_POPULATION) == 0
    assert _ready(source.account, (), request, genesis, composition) is False
    for older in (citation, combined):
        forced = _reseal(
            older.account,
            outcome=FragmentProgrammeClaimOutcome.PRODUCED,
            named_residuals=(),
        )
        assert forced.profile_id != (FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY)
        assert _ready(forced, (), request, genesis, composition) is False
        assert _successor_profile_account(replace(older, account=forced, check_violations=())) is None


def test_disposition_hash_payload_spells_keys_and_heading_root_keeps_order(monkeypatch):
    import lawvm.finland.enactment_genesis.fragment_programme_claims as claims

    first = claims.DispositionHashRow(
        atom_id="a",
        relation_id="rel",
        disposition="proved_irrelevant_whole_atom",
        residual_id=None,
        retained_classification="keep",
        witness_root="w",
    )
    second = claims.DispositionHashRow(
        atom_id="b",
        relation_id="rel",
        disposition="proved_irrelevant_whole_atom",
        residual_id="slot",
        retained_classification=None,
        witness_root="w2",
    )
    assert claims.disposition_hash_payload(first) == {
        "atom_id": "a",
        "relation_id": "rel",
        "disposition": "proved_irrelevant_whole_atom",
        "residual_id": None,
        "retained_classification": "keep",
        "witness_root": "w",
    }
    seen: list[claims.DispositionHashRow] = []
    real = claims.disposition_hash_payload

    def _wrapped(row: claims.DispositionHashRow) -> dict[str, str | None]:
        seen.append(row)
        return real(row)

    monkeypatch.setattr(claims, "disposition_hash_payload", _wrapped)

    def _root(rows: tuple[claims.DispositionHashRow, ...]) -> str:
        return claims.fragment_programme_claim_account_root_for(
            profile_id=claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION,
            work_id="2023/127",
            bound_bss_claim_root="bss",
            bound_bss_source_set_root=None,
            int_p_bank_root="bank",
            cut2_account_root="cut2",
            ordered_contribution_keys=("k",),
            occurrence_evidence_roots=(),
            member_summary_roots=(),
            attachment_evidence_root=None,
            grouping_disposition=claims.GroupingArmDisposition.EVIDENCED_EMPTY_NA,
            grouping_evidence_root=None,
            residual_roots=(),
            coverage_account_root="cov",
            empty_coverage_roots=(),
            outcome=claims.FragmentProgrammeClaimOutcome.WITHHELD,
            heading_construction_rows=rows,
        )

    forward = _root((first, second, second))
    assert seen == [first, second, second]
    seen.clear()
    reverse = _root((second, second, first))
    assert seen == [second, second, first]
    assert forward != reverse
