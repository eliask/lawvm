"""Historical exact-source readiness is received from one explicit source4 account.

This qualifies original 2023/127 only; it does not mint full-work origin or
legal-state/value authority. Historical J3 remains an explicit checked route.
"""

from dataclasses import fields, replace

import pytest

from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis import fragment_programme_checked_reference as citation
from lawvm.finland.enactment_genesis import fragment_programme_claims as f
from tests.test_fi_source_revision_inline_condition import NativeOriginal, native as native_source_fixture
from tests.test_fi_source_revision_rich_correspondence import _reseal

native = native_source_fixture
V4 = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4
J3 = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY


def _with_account(native, account):
    assert native.composition.fpcp is not None
    composition = replace(
        native.composition,
        fpcp=replace(native.composition.fpcp, profile_id=account.profile_id, account=account, check_violations=()),
    )
    reference = citation._reference_from_subject(
        citation._citation_subject_from_received_composition(
            native.request, composition.observation_genesis, composition, blockers=()
        )
    )
    return replace(
        composition, whole_work_original=replace(composition.whole_work_original, checked_programme=reference)
    )


def test_explicit_source4_shares_one_account_through_cut4_and_citation(native: NativeOriginal):
    c = native.composition
    assert c.fpcp is not None and c.fpcp.profile_id == V4
    assert c.source_construction_account is c.fpcp.account
    assert c.sentence3_supersession_observation is c.fpcp.account.span_supersession
    assert not {"source_construction_account", "source_owned_closure", "sentence3_supersession_observation"} & {
        field.name for field in fields(c)
    }
    assert c.outcome is body.FragmentCompositionOutcome.PRODUCED
    assert c.cut4.outcome is body.ProgrammeClosureOutcome.PRODUCED
    assert c.source_owned_closure.closed and c.source_owned_closure.value_query_withheld
    assert c.check_violations == body.check_finland_body_fragment_composition(native.request, c, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()
    assert c.cut4.commitment is not None
    assert len(c.cut4.commitment.members) == len(c.cut2.account.ordered_contribution_keys) == 5
    assert tuple(row.contribution_key for row in c.cut4.commitment.members) == c.cut2.account.ordered_contribution_keys
    assert len(c.fpcp.account.coverage_atoms) == 396
    assert len(native.receipt.sections) == 9
    reference = c.whole_work_original.checked_programme
    assert reference is not None and reference.outcome is citation.FragmentProgrammeCitationOutcome.CITED
    assert reference.fpcp_profile_id == V4 and reference.fpcp_account_root == c.fpcp.account.account_root
    assert reference.calendar_dates == ("2023-01-31",)
    assert c.observation_genesis.original_content_membership is not None
    assert (
        reference.consumed_original_content_population_root
        == c.observation_genesis.original_content_membership.population_root
    )
    assert reference.authorizes_mutation is False and reference.full_work_checked_origin is None
    assert c.account.checked_finland_base_origin is c.account.legal_state_value is c.account.base_history_origin is None
    assert (
        citation.check_fragment_programme_checked_reference(native.request, reference, c.observation_genesis, c, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()
    )
    assert not f.shared_exact_checked_account_ready(
        c.fpcp.account,
        (),
        native.request,
        c.observation_genesis,
        cut2_account_root=c.cut2.account.account_root,
        ordered_contribution_keys=c.cut2.account.ordered_contribution_keys,
    )


def test_explicit_source4_does_not_build_predecessor_or_readiness_copy(native: NativeOriginal, monkeypatch):
    real = f.compute_fragment_programme_claims
    calls = []

    def current(request, *args, **kwargs):
        if request is native.request and not body._source_owned_close_depth.get():
            calls.append(kwargs.get("profile_id", f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST))
            assert calls[-1] == V4
        return real(request, *args, **kwargs)

    def forbidden(*args, **kwargs):
        raise AssertionError("retired separate source/readiness composition reached")

    monkeypatch.setattr(f, "compute_fragment_programme_claims", current)
    monkeypatch.setattr(body, "_source_owned_programme_projection", forbidden)
    monkeypatch.setattr(f, "_produce_j3_received_account", forbidden)
    c = body.compute_finland_body_fragment_composition(
        native.request, observation_genesis=native.composition.observation_genesis
    , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert calls == [V4]
    assert c.check_violations == () and c.cut4.outcome is body.ProgrammeClosureOutcome.PRODUCED
    assert c.whole_work_original.checked_programme is not None


def test_each_untrusted_boundary_freshly_checks_owner_once(native: NativeOriginal, monkeypatch):
    calls = []
    populations = []
    readiness = []
    account_roots = []
    rehashes = []
    closures = []
    real_root = f.fragment_programme_claim_account_root_for
    real_recompute = f._recomputed_account_root
    real_closure = body._source_owned_closure_from_account
    real_laws = f._exact_checked_account_ready_laws
    real = f.check_fragment_programme_claims
    real_population = f._span_table_baseline_and_residuals

    def owner(*args, **kwargs):
        if args[2].profile_id == V4:
            calls.append(args[2])
        return real(*args, **kwargs)

    def population(*args, **kwargs):
        if args[0] is native.request:
            populations.append(1)
        return real_population(*args, **kwargs)

    def laws(*args, **kwargs):
        if args[0].profile_id == V4:
            readiness.append(args[0])
        return real_laws(*args, **kwargs)

    def root(**kwargs):
        if kwargs["profile_id"] == V4:
            account_roots.append(1)
        return real_root(**kwargs)

    def rehash(account):
        if account.profile_id == V4:
            rehashes.append(account)
        return real_recompute(account)

    def closure(account, **kwargs):
        if account.profile_id == V4:
            closures.append(account)
        return real_closure(account, **kwargs)

    monkeypatch.setattr(f, "fragment_programme_claim_account_root_for", root)
    monkeypatch.setattr(f, "_recomputed_account_root", rehash)
    monkeypatch.setattr(body, "_source_owned_closure_from_account", closure)
    monkeypatch.setattr(f, "_exact_checked_account_ready_laws", laws)
    monkeypatch.setattr(f, "check_fragment_programme_claims", owner)
    monkeypatch.setattr(f, "_span_table_baseline_and_residuals", population)
    c = body.compute_finland_body_fragment_composition(
        native.request, observation_genesis=native.composition.observation_genesis
    , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert c.check_violations == ()
    assert (
        len(calls) == len(readiness) == 2 and len(populations) == len(account_roots) == 3
    )  # producer population/check, then receiving join
    reference = c.whole_work_original.checked_programme
    assert reference is not None
    for action in (
        lambda: body.check_finland_body_fragment_composition(native.request, c, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4),
        lambda: body.check_programme_closure(
            native.request,
            c.observation_genesis,
            c.cut2,
            c.cut3,
            c.cut4,
            checked_account=c.fpcp,
            expected_profile_id=V4,
        ),
        lambda: citation.check_fragment_programme_checked_reference(
            native.request, reference, c.observation_genesis, c
        , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4),
    ):
        before = len(calls)
        assert action() == ()
        assert len(calls) == len(readiness) == before + 1 and len(populations) == len(account_roots) == before + 2
        assert closures == rehashes == []
    assert c.fpcp is not None
    assert all(account is c.fpcp.account for account in calls[1:])
    # The view is constructed only when the caller actually reads it.
    assert c.source_owned_closure.closed
    assert closures == [c.fpcp.account] and rehashes == []


@pytest.mark.parametrize(
    "mutation",
    [
        "work",
        "source_set",
        "cut2",
        "bank",
        "keys",
        "population",
        "summaries",
        "attachment",
        "occurrences",
        "empty_coverage",
        "rich_proof",
    ],
)
def test_resealed_account_cannot_supply_its_own_ready_population(native: NativeOriginal, mutation):
    assert native.composition.fpcp is not None
    a = native.composition.fpcp.account
    changes = {
        "work": {"work_id": "2024/716"},
        "source_set": {"bound_bss_source_set_root": "sha256:" + "ab" * 32},
        "cut2": {"cut2_account_root": "sha256:" + "ab" * 32},
        "bank": {"int_p_bank_root": "sha256:" + "ab" * 32},
        "keys": {"ordered_contribution_keys": tuple(reversed(a.ordered_contribution_keys))},
        "population": {"coverage_atoms": a.coverage_atoms[1:]},
        "summaries": {"member_bundles": ()},
        "attachment": {"act_level_attachment": None},
        "occurrences": {"temporal_occurrences": ()},
        "empty_coverage": {"empty_coverages": ()},
        "rich_proof": {"table_extensions": ()},
    }[mutation]
    forged = _with_account(native, _reseal(a, **changes))
    assert body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert body.check_programme_closure(
        native.request,
        forged.observation_genesis,
        forged.cut2,
        forged.cut3,
        forged.cut4,
        checked_account=forged.fpcp,
        expected_profile_id=V4,
    )
    assert citation.check_fragment_programme_checked_reference(
        native.request, forged.whole_work_original.checked_programme, forged.observation_genesis, forged
    , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)


def test_coherent_profile_downgrade_does_not_select_historical_receiver(native: NativeOriginal):
    assert native.composition.fpcp is not None
    forged = _with_account(native, _reseal(native.composition.fpcp.account, profile_id=J3))
    assert (
        body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    )
    assert citation.check_fragment_programme_checked_reference(
        native.request, forged.whole_work_original.checked_programme, forged.observation_genesis, forged
    , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)


def test_body_and_citation_rejection_observe_live_owner_not_carried_empty_tuple(native: NativeOriginal, monkeypatch):
    assert native.composition.fpcp is not None
    a = native.composition.fpcp.account
    from lawvm.finland.enactment_genesis.operative_source_construction import (
        SEC2_TEMPORAL_RETAINED,
        SEC3_TEMPORAL_RETAINED,
    )

    dispositions = tuple(
        replace(row, retained_classification=SEC3_TEMPORAL_RETAINED)
        if row.retained_classification == SEC2_TEMPORAL_RETAINED
        else row
        for row in a.atom_dispositions
    )
    assert dispositions != a.atom_dispositions
    forged = _with_account(native, _reseal(a, atom_dispositions=dispositions))
    ref = forged.whole_work_original.checked_programme
    assert forged.source_owned_closure.closed
    assert body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert citation.check_fragment_programme_checked_reference(native.request, ref, forged.observation_genesis, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    monkeypatch.setattr(f, "check_fragment_programme_claims", lambda *args, **kwargs: ())
    assert body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()
    assert (
        citation.check_fragment_programme_checked_reference(native.request, ref, forged.observation_genesis, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
        == ()
    )


def test_intended_source_with_invalid_custody_does_not_fall_back_to_first(native: NativeOriginal):
    binding = native.request.revision_syntax_bindings[0]
    request = replace(native.request, revision_syntax_bindings=(replace(binding, syntax=None),))
    assert body._source4_family_requested(request)
    c = body.compute_finland_body_fragment_composition(
        request, observation_genesis=native.composition.observation_genesis
    , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert c.fpcp is None
    assert c.whole_work_original.checked_programme is None
    assert c.source_construction_account is None
    assert c.source_owned_closure == body._withheld_source_owned_closure()
    assert any(note.startswith("source_construction_unavailable:") for note in c.account.frontier_notes)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in c.check_violations


@pytest.mark.parametrize("mutation", ["missing_original_section", "missing_original_membership"])
def test_citation_receives_original_membership_and_sections_independently(native: NativeOriginal, mutation):
    c = native.composition
    if mutation == "missing_original_section":
        changed = replace(
            c, whole_work_original=replace(c.whole_work_original, sections=c.whole_work_original.sections[1:])
        )
    else:
        changed = replace(c, observation_genesis=replace(c.observation_genesis, original_content_membership=None))
    assert (
        body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH
        in body.check_finland_body_fragment_composition(native.request, changed, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    )
    assert changed.whole_work_original.checked_programme is not None
    assert citation.check_fragment_programme_checked_reference(
        native.request, changed.whole_work_original.checked_programme, changed.observation_genesis, changed
    , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    assert changed.account.checked_finland_base_origin is None


def test_historical_source_shape_probe_keeps_its_own_withheld_proposition(native: NativeOriginal, monkeypatch):
    from lawvm.finland.original_enactment_source_completeness import compute as source
    from lawvm.finland.original_enactment_source_completeness import (
        OriginalEnactmentCompletenessRequest,
        OriginalEnactmentReadAttempt,
    )
    from lawvm.finland.original_enactment_source_completeness.check import check_original_enactment_source_completeness
    from lawvm.finland.original_enactment_source_completeness.pins import ORIGINAL_ENACTMENT_LOCATOR

    # The completeness compute aggregates its own shape-only cuts 2/3; a
    # descendant programme stage would arrive as a supplied cut4.
    calls = []
    real = source._fragment_composition_outcome

    def probe(request, genesis, cut2, cut3, cut4):
        outcome = real(request, genesis, cut2, cut3, cut4)
        calls.append((cut4, outcome))
        return outcome

    monkeypatch.setattr(source, "_fragment_composition_outcome", probe)
    result = source.compute_original_enactment_source_completeness(
        OriginalEnactmentCompletenessRequest(
            attempts=(
                OriginalEnactmentReadAttempt(
                    replica_id=ORIGINAL_ENACTMENT_LOCATOR, work_id="2023/127", owned_bytes=native.payload
                ),
            )
        )
    )
    assert check_original_enactment_source_completeness(result) == ()
    assert result.account is not None
    assert result.account == native.dependencies.j4
    assert result.account.fragment_composition_outcome == "FragmentCompositionWithheld"
    assert calls and all(
        cut4 is None and outcome is body.FragmentCompositionOutcome.WITHHELD
        for cut4, outcome in calls
    )
    assert native.composition.cut4.outcome is body.ProgrammeClosureOutcome.PRODUCED


@pytest.mark.parametrize("work_id", ["2024/716", "1990/1295"])
def test_current_citation_preserves_foreign_and_abridged_withholding(work_id):
    from tests.test_fi_fragment_programme_checked_reference import _request_for

    request, genesis = _request_for(work_id)
    assert not body._source4_family_requested(request)
    c = body.compute_finland_body_fragment_composition(request, observation_genesis=genesis)
    reference = citation.cite_fragment_programme_checked_reference(request)
    assert reference.outcome is citation.FragmentProgrammeCitationOutcome.WITHHELD
    assert reference.calendar_dates == reference.temporal_projections == ()
    assert reference.full_work_checked_origin is None and reference.authorizes_mutation is False
    assert c.source_construction_account is None and c.source_owned_closure == body._withheld_source_owned_closure()
    assert c.whole_work_original.checked_programme is None
    assert citation.check_fragment_programme_checked_reference(request, reference, genesis, c) == ()


def test_first_citation_cannot_lose_its_nonready_blocker_from_favorable_unreceived_evidence(
    native: NativeOriginal, monkeypatch
):
    """RD-FIRST-01: an unqualified account is not qualified by pure laws.

    Both citations remain withheld. The counterexample changes the readiness
    proposition received by the actual reference checker, not legal state.
    """
    first = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    old = body.compute_finland_body_fragment_composition(
        native.request, observation_genesis=native.composition.observation_genesis, checked_account_profile_id=first
    )
    assert native.composition.fpcp is not None
    a = _reseal(native.composition.fpcp.account, profile_id=first, table_extensions=(), payment_list_extensions=())
    assert old.fpcp is not None
    forged = replace(old, fpcp=replace(old.fpcp, account=a, check_violations=()))
    assert body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=first) == ()
    assert f.check_fragment_programme_claims(
        native.request,
        forged.observation_genesis,
        a,
        cut2_account_root=forged.cut2.account.account_root,
        ordered_contribution_keys=forged.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload,
    )
    # These are the structural laws alone. Their qualified-account premise
    # is precisely what the FIRST citation route does not possess.
    assert f._exact_checked_account_ready_laws(
        a, ordered_contribution_keys=forged.cut2.account.ordered_contribution_keys
    )
    first_laws = []
    real_laws = f._exact_checked_account_ready_laws

    def laws(*args, **kwargs):
        if args[0].profile_id == first:
            first_laws.append(args[0])
        return real_laws(*args, **kwargs)

    monkeypatch.setattr(f, "_exact_checked_account_ready_laws", laws)
    honest = citation.fragment_programme_citation_subject(
        native.request, old.observation_genesis, old, checked_account_profile_id=first
    )
    subject = citation.fragment_programme_citation_subject(
        native.request, forged.observation_genesis, forged, checked_account_profile_id=first
    )
    reference = citation.assemble_fragment_programme_checked_reference(
        native.request, forged.observation_genesis, forged, checked_account_profile_id=first
    )
    assert (
        honest.blockers
        == subject.blockers
        == (
            citation.FragmentProgrammeCitationBlocker.COMPOSITION_NOT_PRODUCED,
            citation.FragmentProgrammeCitationBlocker.FPCP_NOT_READY,
        )
    )
    assert (
        citation.check_fragment_programme_checked_reference(
            native.request, reference, forged.observation_genesis, forged, checked_account_profile_id=first
        )
        == ()
    )
    assert first_laws == []
    real_ready = body._ready_programme_account

    def missing_qualification_boundary(account, *, ordered_contribution_keys, expected_profile_id):
        if expected_profile_id == first and account is not None:
            # The laws above hold for this forged account, but its owner
            # rejects it. This restores the defective receiving relation.
            return account
        return real_ready(
            account, ordered_contribution_keys=ordered_contribution_keys, expected_profile_id=expected_profile_id
        )

    with monkeypatch.context() as disabled:
        disabled.setattr(body, "_ready_programme_account", missing_qualification_boundary)
        wrong = citation.assemble_fragment_programme_checked_reference(
            native.request, forged.observation_genesis, forged, checked_account_profile_id=first
        )
        assert wrong.blockers == (citation.FragmentProgrammeCitationBlocker.COMPOSITION_NOT_PRODUCED,)
        assert (
            citation.check_fragment_programme_checked_reference(
                native.request, wrong, forged.observation_genesis, forged, checked_account_profile_id=first
            )
            == ()
        )
    assert (
        citation.FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH
        in citation.check_fragment_programme_checked_reference(
            native.request, wrong, forged.observation_genesis, forged, checked_account_profile_id=first
        )
    )
    assert reference.outcome is wrong.outcome is citation.FragmentProgrammeCitationOutcome.WITHHELD
    assert reference.full_work_checked_origin is wrong.full_work_checked_origin is None
    assert reference.authorizes_mutation is wrong.authorizes_mutation is False


@pytest.mark.parametrize("field", ["profile", "work", "claim", "source_set", "bank", "cut2", "keys", "root"])
def test_public_historical_predicate_preserves_subject_and_root_early_refusals(
    native: NativeOriginal, monkeypatch, field
):
    """The standalone J3 boundary still owns its full integrity check."""
    c = native.composition
    assert c.fpcp is not None
    a = replace(c.fpcp.account, profile_id=J3)
    changes = {
        "profile": {"profile_id": V4},
        "work": {"work_id": "2024/716"},
        "claim": {"bound_bss_claim_root": "sha256:" + "ac" * 32},
        "source_set": {"bound_bss_source_set_root": "sha256:" + "ac" * 32},
        "bank": {"int_p_bank_root": "sha256:" + "ac" * 32},
        "cut2": {"cut2_account_root": "sha256:" + "ac" * 32},
        "keys": {"ordered_contribution_keys": ()},
        "root": {"account_root": "sha256:" + "ac" * 32},
    }[field]
    a = replace(a, **changes)

    def forbidden(*args, **kwargs):
        raise AssertionError("historical early refusal entered a later integrity/owner step")

    monkeypatch.setattr(f, "check_fragment_programme_claims", forbidden)
    if field != "root":
        monkeypatch.setattr(f, "_recomputed_account_root", forbidden)
    assert not f.shared_exact_checked_account_ready(
        a,
        (),
        native.request,
        c.observation_genesis,
        cut2_account_root=c.cut2.account.account_root,
        ordered_contribution_keys=c.cut2.account.ordered_contribution_keys,
    )


def test_modern_owner_independently_checks_root_without_post_owner_rehash(native: NativeOriginal, monkeypatch):
    assert native.composition.fpcp is not None
    a = replace(native.composition.fpcp.account, account_root="sha256:" + "bc" * 32)
    forged = _with_account(native, a)
    assert (
        body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH
        in body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    )
    assert citation.check_fragment_programme_checked_reference(
        native.request, forged.whole_work_original.checked_programme, forged.observation_genesis, forged
    , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
    monkeypatch.setattr(f, "check_fragment_programme_claims", lambda *args, **kwargs: ())
    assert body.check_finland_body_fragment_composition(native.request, forged, checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4) == ()
    assert (
        citation.check_fragment_programme_checked_reference(
            native.request, forged.whole_work_original.checked_programme, forged.observation_genesis, forged
        , checked_account_profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4)
        == ()
    )
