"""Scoped original BODY contributions at their programme receiving cuts."""

from dataclasses import dataclass, fields, replace
from typing import cast

import pytest

from lawvm.core.address_closed_legal_state import AdmittedContentKind
from lawvm.finland.base_source_set.request import BaseSourceHorizon
from lawvm.finland.enactment_genesis import body_fragment_composition as body
from lawvm.finland.enactment_genesis.body_fragment_composition import FinlandBaseBodyFragmentComputation
from lawvm.finland.enactment_genesis import original_source_scope as regime
from lawvm.finland.enactment_genesis import whole_work_original_consumption as original
from lawvm.finland.enactment_genesis import fragment_programme_claims as claims
from lawvm.finland.enactment_genesis import fragment_programme_checked_reference as citation
from lawvm.finland.enactment_genesis.check import _check_enactment_genesis_given_topology_check, _recompute_topology_check
from lawvm.finland.corpus import get_corpus
from lawvm.finland.enactment_genesis.request import FinlandEnactmentGenesisRequest


@dataclass(frozen=True)
class OriginalBodyNative:
    request: FinlandEnactmentGenesisRequest
    composition: body.FinlandBaseBodyFragmentComputation
    payload: bytes


@pytest.fixture(scope="module")
def native() -> OriginalBodyNative:
    payload = get_corpus().read_source("2023/127")
    assert payload is not None, "native BODY qualification requires archive 2023/127"
    captures: list[body.FinlandBaseBodyFragmentComputation] = []
    real = body.compute_finland_body_fragment_composition

    def capture(request, **kwargs):
        value = real(request, **kwargs)
        if kwargs.get("checked_account_profile_id") is None:
            captures.append(value)
        return value

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(body, "compute_finland_body_fragment_composition", capture)
        receipt = original.compose_owned_whole_work_original(
            work_id="2023/127", payload=payload,
            source_universe=original.owned_original_source_universe("2023/127"),
        )
    assert len(captures) == 1
    composition = captures[0]
    assert composition.check_violations == ()
    assert composition.composition_profile_id == body.FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    assert receipt.checked_programme is not None
    assert len(receipt.checked_programme.temporal_projections) == 9
    return OriginalBodyNative(composition.request, composition, payload)


def _inputs(native: OriginalBodyNative):
    return original._construct_modern_original_inputs(native.composition.observation_genesis)


@pytest.fixture(scope="module")
def native_genesis_check(native: OriginalBodyNative):
    return _check_enactment_genesis_given_topology_check(
        native.request, native.composition.observation_genesis, _recompute_topology_check(native.request),
    )


def _reseal(account: body.FragmentElaborationAccount):
    values = {field.name: getattr(account, field.name) for field in fields(account) if field.name != "account_root"}
    return replace(account, account_root=body.fragment_elaboration_account_root_for(**values))


def test_native_body_contribution_cuts_cover_all_original_requirements(native: OriginalBodyNative, monkeypatch):
    from lawvm.core import address_closed_legal_state as owner

    def forbidden(*args, **kwargs):
        raise AssertionError("programme construction minted a timeless legal state")

    monkeypatch.setattr(owner, "_owned_state", forbidden)
    inputs = _inputs(native)
    cut2 = body._seal_cut2(native.request, native.composition.observation_genesis, original_inputs=inputs)
    assert cut2.outcome is body.FragmentElaborationOutcome.PRODUCED
    assert len(cut2.account.assignments) == 9
    assert cut2.account.int_p_contribution_count == 5
    assert [row.source_section_occurrence_id for row in cut2.account.assignments] == [row.occurrence.occurrence_id for row in inputs.sources]
    cut3 = body._seal_cut3(native.request, native.composition.observation_genesis, cut2, original_inputs=inputs)
    assert cut3.outcome is body.ContributionConstructionOutcome.PRODUCED
    assert cut3.product is not None
    assert cut3.product.claimed_scope == "original_body_section_contributions"
    assert len(cut3.product.contribution_keys) == 9
    assert not cut3.product.occupancy_asserted
    assert cut3.product.unresolved_temporal_applicability
    assert body.check_contribution_construction(
        native.request, native.composition.observation_genesis, cut2, cut3,
        expected_profile_id=body.FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1, original=inputs.original,
    ) == ()


@pytest.mark.parametrize("mutation", ("missing", "duplicate", "swap"))
def test_cut2_receives_exact_unfiltered_original_member_population(native: OriginalBodyNative, mutation):
    inputs = _inputs(native)
    good = body._seal_cut2(native.request, native.composition.observation_genesis, original_inputs=inputs)
    rows = good.account.assignments
    changed = {
        "missing": rows[1:],
        "duplicate": (rows[0], rows[0], *rows[2:]),
        "swap": (rows[1], rows[0], *rows[2:]),
    }[mutation]
    account = _reseal(replace(good.account, assignments=changed, ordered_contribution_keys=tuple(row.contribution_key for row in changed)))
    supplied = replace(good, account=account)
    issues = body.check_fragment_elaboration(
        native.request, native.composition.observation_genesis, supplied,
        expected_profile_id=body.FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1, original=inputs.original,
    )
    assert body.FragmentCompositionCheckViolation.ASSIGNMENT_COVERAGE in issues


def test_cut3_commits_actual_profile_and_its_comparison_is_live(native: OriginalBodyNative, monkeypatch):
    inputs = _inputs(native)
    cut2 = body._seal_cut2(native.request, native.composition.observation_genesis, original_inputs=inputs)
    good = body._seal_cut3(native.request, native.composition.observation_genesis, cut2, original_inputs=inputs)
    project = body._original_body_candidate_profile

    def wrong_kind(*args):
        value = project(*args)
        assert value is not None
        first = value.loci[0]
        altered = replace(first, content=(replace(first.content[0], kind=AdmittedContentKind.TEXT),))
        return replace(value, loci=(altered, *value.loci[1:]))

    monkeypatch.setattr(body, "_original_body_candidate_profile", wrong_kind)
    refused = body._seal_cut3(native.request, native.composition.observation_genesis, cut2, original_inputs=inputs)
    assert refused.outcome is body.ContributionConstructionOutcome.CONTRADICTED
    assert body.FragmentCompositionCheckViolation.LEGAL_CONSTRUCTION_PROFILE_REFUSED in refused.check_violations
    assert refused.product is None
    monkeypatch.setattr(body, "address_closed_profile_refusals", lambda *args: ())
    unsafe = body._seal_cut3(native.request, native.composition.observation_genesis, cut2, original_inputs=inputs)
    assert unsafe.outcome is body.ContributionConstructionOutcome.PRODUCED
    assert unsafe.product is not None
    assert good.product is not None
    assert unsafe.product.legal_value_root != good.product.legal_value_root


def test_original_input_receiver_keeps_missing_rich_member_required(native: OriginalBodyNative):
    receipt = native.composition.whole_work_original
    stripped = replace(receipt, sections=tuple(row for row in receipt.sections if row.section_eid != "sec_6"))
    assert original._receive_original_body_inputs(
        native.composition.observation_genesis, stripped,
    ) is None


def _public_cut4(value):
    return body.check_programme_closure(
        value.request, value.observation_genesis, value.cut2, value.cut3, value.cut4,
        checked_account=value.fpcp, expected_profile_id=value.fpcp.profile_id,
        original=value.whole_work_original,
    )


def test_default_owned_original_has_nine_received_programme_members(native: OriginalBodyNative, native_genesis_check):
    value = native.composition
    assert value.cut4.commitment is not None
    assert value.fpcp is not None
    assert len(value.cut2.account.assignments) == len(value.cut4.commitment.members) == 9
    assert len(value.fpcp.account.member_bundles) == 9
    assert len(value.fpcp.account.coverage_atoms) == 396
    assert len(value.fpcp.account.atom_dispositions) == 792
    assert value.source_construction_account is value.fpcp.account
    assert value.source_owned_closure.closed
    assert _public_cut4(value) == ()
    reference = value.whole_work_original.checked_programme
    assert reference is not None and len(reference.temporal_projections) == 9
    assert reference.calendar_dates == ("2023-01-31",)
    assert body._check_body_fragment_composition_given_genesis_check(native.request, value, native_genesis_check) == ()
    assert citation.check_fragment_programme_checked_reference(value.request, reference, value.observation_genesis, value) == ()
    assert value.account.checked_finland_base_origin is value.account.legal_state_value is value.account.base_history_origin is None


def _with_forged_account(native: OriginalBodyNative, account: claims.FragmentProgrammeClaimAccount):
    """Reseal the entire dependent programme/citation envelope for liveness."""
    value = native.composition
    coverage_root = claims.coverage_account_root_for(
        atom_roots=tuple(atom.atom_root for atom in account.coverage_atoms),
        disposition_witness_roots=tuple(row.witness_root for row in account.atom_dispositions),
    )
    empty = tuple(replace(row, coverage_account_root=coverage_root, coverage_root=claims._member_empty_coverage_root(
        relation_id=row.relation_id, empty_na_proposition_id=row.empty_na_proposition_id,
        coverage_account_root=coverage_root, relevant_claim_count=row.relevant_claim_count,
        blocking_unknown_count=row.blocking_unknown_count, member_cut2_root=value.cut2.account.account_root,
        member_keys=value.cut2.account.ordered_contribution_keys,
    )) for row in account.empty_coverages)
    grouping = account.grouping
    if grouping.empty_coverage is not None:
        row = next(row for row in empty if row.relation_id == grouping.empty_coverage.relation_id)
        grouping = replace(grouping, empty_coverage=row, grouping_evidence_root=row.coverage_root)
    account = replace(account, coverage_account_root=coverage_root, empty_coverages=empty, grouping=grouping)
    account = replace(account, account_root=claims._recomputed_account_root(account))
    cut4 = body._seal_cut4_from_account(
        value.request, value.observation_genesis, value.cut2, value.cut3,
        ready_account=account, original_inputs=_inputs(native),
    )
    assert cut4.outcome is body.ProgrammeClosureOutcome.PRODUCED
    root = body.body_fragment_composition_root_for(
        request_root=value.request.request_root, account_root=value.account.account_root, outcome=value.outcome,
        cut2_elaboration_root=value.cut2.elaboration_root, cut3_construction_root=value.cut3.construction_root,
        cut4_closure_root=cut4.closure_root, cut2_check_result_root=value.cut2.check_result_root,
        cut3_check_result_root=value.cut3.check_result_root, cut4_check_result_root=cut4.check_result_root,
        profile_id=value.composition_profile_id,
    )
    claim = body.body_fragment_composition_claim_root_for(
        request_root=value.request.request_root, outcome=value.outcome, account_root=value.account.account_root,
        composition_root=root, check_result_root=value.check_result_root, profile_id=value.composition_profile_id,
    )
    subject = claims.fpcp_checker_subject_root_for(
        account_root=account.account_root, request_root=value.request.request_root,
        int_p_bank_root=account.int_p_bank_root, cut2_account_root=value.cut2.account.account_root,
    )
    assert value.fpcp is not None
    fpcp = replace(value.fpcp, account=account, check_violations=(), checker_subject_root=subject,
                   check_result_root=claims.fpcp_check_result_root_for(subject_root=subject, verdict="pass", violations=()))
    changed = replace(value, fpcp=fpcp, cut4=cut4, composition_root=root, claim_root=claim)
    reference = citation._reference_from_subject(citation._citation_subject_from_received_composition(value.request, value.observation_genesis, changed, blockers=()))
    return replace(changed, whole_work_original=replace(changed.whole_work_original, checked_programme=reference))


def test_source5_owner_is_live_at_body_cut4_and_citation(native: OriginalBodyNative, monkeypatch):
    assert native.composition.fpcp is not None
    account = native.composition.fpcp.account
    index = next(index for index, row in enumerate(account.atom_dispositions) if row.retained_classification is not None)
    row = account.atom_dispositions[index]
    changed_row = claims._rewrite_disposition_row(
        row, disposition=row.disposition, irrelevance_rule_id=row.irrelevance_rule_id,
        residual_id=row.residual_id, consumed_span_start=row.consumed_span_start,
        consumed_span_end=row.consumed_span_end, retained_classification="forged-foreign-classification",
    )
    account = replace(account, atom_dispositions=tuple(changed_row if n == index else row for n, row in enumerate(account.atom_dispositions)))
    forged = _with_forged_account(native, account)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, forged)
    assert _public_cut4(forged)
    assert citation.check_fragment_programme_checked_reference(native.request, forged.whole_work_original.checked_programme, forged.observation_genesis, forged)
    monkeypatch.setattr(claims, "_check_original_body_claim_account", lambda *args, **kwargs: ())
    assert body.check_finland_body_fragment_composition(native.request, forged) == ()
    assert _public_cut4(forged) == ()
    assert citation.check_fragment_programme_checked_reference(native.request, forged.whole_work_original.checked_programme, forged.observation_genesis, forged) == ()


def test_default_programme_does_not_build_historical_outer_programme(native: OriginalBodyNative, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("modern BODY programme used an old outer predecessor")

    monkeypatch.setattr(claims, "_produce_source_revision_rich_account", forbidden)
    monkeypatch.setattr(body, "_project_source_owned_programme", forbidden)
    monkeypatch.setattr(body, "_seal_cut4", forbidden)
    received = original.compose_owned_whole_work_original(
        work_id="2023/127", payload=native.payload,
        source_universe=original.owned_original_source_universe("2023/127"),
    )
    assert received.checked_programme is not None
    assert len(received.checked_programme.temporal_projections) == 9


def test_actual_legal_profile_controls_owned_original_and_plan_citation(native: OriginalBodyNative, monkeypatch):
    """Native original; the separate plan fixture supplies synthetic plan time."""
    from lawvm.finland.actual_enacted_fixed_date_plan import (
        FinlandActualEnactedFixedDateProgrammeReceipt, FinlandPlanComputationStatus,
        Produced, produce_finland_actual_enacted_fixed_date_plan,
    )
    from tests.test_fi_actual_enacted_fixed_date_plan import _included_programme_on_plan_date

    _synthetic, produced, closed, committed, _rejected, history_for, _assemble = _included_programme_on_plan_date(work_id="2023/127")
    history = history_for(committed, affecting_work_id=committed.affecting_work_id, closure_root=produced.account.closed_input_root)

    def plan(receipt):
        value = produce_finland_actual_enacted_fixed_date_plan(
            closed, whole_work_programme=FinlandActualEnactedFixedDateProgrammeReceipt(programme=receipt, history_account=history),
        )
        assert type(value) is Produced
        assert value.account.whole_work_programme is value.account.base_origin is FinlandPlanComputationStatus.NOT_COMPUTED
        return value

    def owned():
        return original.compose_owned_whole_work_original(
            work_id="2023/127", payload=native.payload,
            source_universe=original.owned_original_source_universe("2023/127"),
        )

    healthy = plan(native.composition.whole_work_original)
    assert len(healthy.programme_consumption.programme.checked_programme.temporal_projections) == 9
    project = body._original_body_candidate_profile

    def wrong_family(*args):
        value = project(*args)
        assert value is not None
        first = value.loci[0]
        return replace(value, loci=(replace(first, content=(replace(first.content[0], kind=AdmittedContentKind.TEXT),)), *value.loci[1:]))

    monkeypatch.setattr(body, "_original_body_candidate_profile", wrong_family)
    rejected = owned()
    assert rejected.consumption_status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(rejected.sections) == 9
    assert rejected.checked_programme is None
    rejected_plan = plan(rejected)
    assert rejected_plan.programme_consumption.programme.checked_programme is None
    monkeypatch.setattr(body, "address_closed_profile_refusals", lambda *args: ())
    unsafe = owned()
    assert unsafe.checked_programme is not None
    unsafe_plan = plan(unsafe)
    assert unsafe_plan.programme_consumption.programme.checked_programme is unsafe.checked_programme
    assert unsafe.checked_programme.reference_root != healthy.programme_consumption.programme.checked_programme.reference_root
    assert unsafe_plan.plan.plan_value_root == healthy.plan.plan_value_root == rejected_plan.plan.plan_value_root


@pytest.mark.parametrize("mutation", ("bool_length", "counterfeit_channel", "missing_member_slot"))
def test_source5_receives_primitive_species_before_account_equality(native: OriginalBodyNative, mutation, monkeypatch):
    assert native.composition.fpcp is not None
    account = native.composition.fpcp.account
    if mutation == "missing_member_slot":
        first = replace(account.member_bundles[0])
        object.__delattr__(first, "contribution_key")
        changed = replace(account, member_bundles=(first, *account.member_bundles[1:]))
    else:
        index = next(index for index, row in enumerate(account.coverage_atoms) if row.text_length == 1)
        atom = account.coverage_atoms[index]
        if mutation == "bool_length":
            forged_atom = replace(atom, text_length=True)
        else:
            fake = str.__new__(claims.CoverageChannel, atom.channel.value)
            object.__setattr__(fake, "_value_", "foreign_channel")
            forged_atom = replace(atom, channel=fake)
        assert forged_atom == atom
        changed = replace(account, coverage_atoms=tuple(forged_atom if n == index else row for n, row in enumerate(account.coverage_atoms)))
    assert native.composition.fpcp is not None
    supplied = replace(native.composition, fpcp=replace(native.composition.fpcp, account=changed))
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, supplied)
    assert _public_cut4(supplied)
    assert supplied.whole_work_original.checked_programme is not None
    assert citation.check_fragment_programme_checked_reference(native.request, supplied.whole_work_original.checked_programme, supplied.observation_genesis, supplied)
    if mutation != "missing_member_slot":
        monkeypatch.setattr(claims, "_original_body_claim_species_holds", lambda *args: True)
        assert body.check_finland_body_fragment_composition(native.request, supplied) == ()
        assert _public_cut4(supplied) == ()
        assert supplied.whole_work_original.checked_programme is not None
        assert citation.check_fragment_programme_checked_reference(native.request, supplied.whole_work_original.checked_programme, supplied.observation_genesis, supplied) == ()


@pytest.mark.parametrize("mutation", ("bool_carriers", "missing_assignment_slot", "foreign_product_string", "missing_programme_member_slot"))
def test_actual_body_refuses_malformed_member_and_product_graphs(native: OriginalBodyNative, mutation):
    value = native.composition
    if mutation == "bool_carriers":
        account = _reseal(replace(value.cut2.account, qualifying_carrier_count=True))
        supplied = replace(value, cut2=replace(value.cut2, account=account))
    elif mutation == "missing_assignment_slot":
        row = replace(value.cut2.account.assignments[0])
        object.__delattr__(row, "source_section_occurrence_id")
        supplied = replace(value, cut2=replace(value.cut2, account=replace(value.cut2.account, assignments=(row, *value.cut2.account.assignments[1:]))))
    elif mutation == "foreign_product_string":
        class EqualString(str):
            def __eq__(self, other):
                return True

            def __ne__(self, other):
                return False

        assert value.cut3.product is not None
        product = replace(value.cut3.product, claimed_scope=EqualString("foreign_scope"))
        supplied = replace(value, cut3=replace(value.cut3, product=product))
    else:
        assert value.cut4.commitment is not None
        member = replace(value.cut4.commitment.members[0])
        object.__delattr__(member, "content_value_root")
        supplied = replace(value, cut4=replace(value.cut4, commitment=replace(value.cut4.commitment, members=(member, *value.cut4.commitment.members[1:]))))
    assert body.FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH in body.check_finland_body_fragment_composition(native.request, supplied)
    assert supplied.whole_work_original.checked_programme is not None
    assert citation.check_fragment_programme_checked_reference(native.request, supplied.whole_work_original.checked_programme, supplied.observation_genesis, supplied)


def test_explicit_source5_failure_does_not_fall_back_to_historical_profile():
    from tests.test_fi_fragment_programme_checked_reference import _request_for

    request, genesis = _request_for("2024/716")
    value = body.compute_finland_body_fragment_composition(
        request, observation_genesis=genesis,
        checked_account_profile_id=claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5,
    )
    assert value.composition_profile_id == body.FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    assert value.cut2.profile_id == body.FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    assert value.outcome is not body.FragmentCompositionOutcome.PRODUCED
    assert value.fpcp is None and value.whole_work_original.checked_programme is None


@pytest.mark.parametrize("mutation", ("summary", "attachment", "old_empty_coverage"))
def test_source5_owner_qualifies_complete_summary_attachment_and_member_coverage(native: OriginalBodyNative, mutation, monkeypatch):
    assert native.composition.fpcp is not None
    account = native.composition.fpcp.account
    if mutation == "summary":
        first = replace(account.member_bundles[0], summary_evidence_root=account.member_bundles[1].summary_evidence_root)
        changed = replace(account, member_bundles=(first, *account.member_bundles[1:]))
    elif mutation == "attachment":
        changed = replace(account, act_level_attachment=None)
    else:
        coverage = account.grouping.empty_coverage
        assert coverage is not None
        wrong = replace(coverage, empty_na_proposition_id=claims.FPCP_EMPTY_NA_EQUIVALENCE_V1)
        changed = replace(account, empty_coverages=(wrong,), grouping=replace(account.grouping, empty_coverage=wrong))
    supplied = _with_forged_account(native, changed)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(native.request, supplied)
    assert _public_cut4(supplied)
    assert citation.check_fragment_programme_checked_reference(native.request, supplied.whole_work_original.checked_programme, supplied.observation_genesis, supplied)
    monkeypatch.setattr(claims, "_check_original_body_claim_account", lambda *args, **kwargs: ())
    assert body.check_finland_body_fragment_composition(native.request, supplied) == ()
    assert _public_cut4(supplied) == ()
    assert citation.check_fragment_programme_checked_reference(native.request, supplied.whole_work_original.checked_programme, supplied.observation_genesis, supplied) == ()


def test_unavailable_ancestor_cannot_carry_an_unreceived_favourable_account(native: OriginalBodyNative):
    from lawvm.finland.base_source_set import compute_finland_base_source_set, make_base_source_set_request
    from lawvm.finland.base_source_set.roles import BaseSourceRole
    from lawvm.finland.enactment_genesis import compute_finland_enactment_genesis
    from tests.test_fi_enactment_genesis import _genesis_request

    parent = native.request.base_source_set.request
    request = make_base_source_set_request(
        work_id=parent.work_id, tip_pin=parent.tip_pin,
        selected_uses=tuple(use for use in parent.selected_uses if use.role is not BaseSourceRole.BODY_TEXT_EXPRESSION),
        read_bindings=tuple(binding for binding in parent.read_bindings if binding.role is not BaseSourceRole.BODY_TEXT_EXPRESSION),
        claimed_scope=parent.claimed_scope, source_horizon=parent.source_horizon,
    )
    bss = compute_finland_base_source_set(request)
    subject = _genesis_request(bss, native.payload, native.request.revision_syntax_bindings[0].revision_id)
    genesis = compute_finland_enactment_genesis(subject)
    assert genesis.outcome is not body.EnactmentGenesisOutcome.PRODUCED
    honest = body.compute_finland_body_fragment_composition(subject, observation_genesis=genesis)
    assert honest.check_violations == ()
    forged = replace(honest, fpcp=native.composition.fpcp)
    assert body.FragmentCompositionCheckViolation.SOURCE_OWNED_CLOSURE_MISMATCH in body.check_finland_body_fragment_composition(subject, forged)
    blockers = citation.citation_blockers(subject, genesis, forged)
    assert citation.FragmentProgrammeCitationBlocker.FPCP_NOT_READY in blockers


def test_modern_public_cuts_require_original_subject_and_reject_legacy_downgrade(native: OriginalBodyNative):
    value = native.composition
    profile = body.FI_ORIGINAL_BODY_GENESIS_PROGRAMME_V1
    assert value.fpcp is not None
    assert body.check_fragment_elaboration(native.request, value.observation_genesis, value.cut2, expected_profile_id=profile)
    assert body.check_contribution_construction(native.request, value.observation_genesis, value.cut2, value.cut3, expected_profile_id=profile)
    assert claims.check_fragment_programme_claims(
        native.request, value.observation_genesis, value.fpcp.account,
        cut2_account_root=value.cut2.account.account_root,
        ordered_contribution_keys=value.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload,
    )
    assert claims.check_fragment_programme_claims(
        native.request, value.observation_genesis, value.fpcp.account,
        cut2_account_root=value.cut2.account.account_root,
        ordered_contribution_keys=value.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload, body_cut2=value.cut2,
        body_original=value.whole_work_original,
    ) == ()
    historical = body.compute_finland_body_fragment_composition(
        native.request, observation_genesis=value.observation_genesis,
        checked_account_profile_id=claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    )
    assert len(historical.cut2.account.assignments) == 5
    assert body.check_finland_body_fragment_composition(
        native.request, historical,
        checked_account_profile_id=claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    ) == ()
    assert body.check_finland_body_fragment_composition(native.request, historical)
    assert historical.whole_work_original.checked_programme is not None
    assert citation.check_fragment_programme_checked_reference(
        native.request, historical.whole_work_original.checked_programme, historical.observation_genesis, historical,
    )
    assert body.check_fragment_elaboration(
        native.request, value.observation_genesis, historical.cut2,
        expected_profile_id=profile, original=value.whole_work_original,
    )


def test_coherent_revision_rekey_keeps_legal_contribution_without_inventing_programme_readiness(native: OriginalBodyNative):
    from tests.test_fi_enactment_genesis import _closed_bss, _genesis_request

    revision = "rev:coherent-body-programme-input"
    bss, raw, revision = _closed_bss(payload=native.payload, revision_id=revision)
    request = _genesis_request(bss, raw, revision)
    value = body.compute_finland_body_fragment_composition(request)
    assert value.check_violations == ()
    assert value.cut4.commitment is not None
    assert value.fpcp is not None
    assert value.cut3.product is not None
    assert native.composition.cut3.product is not None
    assert len(value.cut4.commitment.members) == 9
    assert {atom.revision_id for atom in value.fpcp.account.coverage_atoms} == {revision}
    assert all(revision in row.contribution_key for row in value.cut2.account.assignments)
    assert value.cut2.outcome is body.FragmentElaborationOutcome.PRODUCED
    assert value.cut3.outcome is body.ContributionConstructionOutcome.PRODUCED
    assert value.cut3.product.legal_value_root == native.composition.cut3.product.legal_value_root
    assert value.fpcp.profile_id == claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V5
    # The earlier exact-source claim owners do not qualify every revision
    # coordinate. Preserve their typed grouping frontier rather than widen it
    # merely because the legal contribution itself is unchanged.
    assert value.fpcp.account.outcome is claims.FragmentProgrammeClaimOutcome.WITHHELD
    assert value.fpcp.account.grouping.disposition is claims.GroupingArmDisposition.WITHHELD_RESIDUAL
    assert value.cut4.outcome is body.ProgrammeClosureOutcome.WITHHELD
    assert not value.source_owned_closure.closed
    assert _public_cut4(value) == ()
    assert value.whole_work_original.checked_programme is None
    assert value.account.checked_finland_base_origin is None


def test_body_programme_shares_local_value_work_and_freshly_receives_each_boundary(native: OriginalBodyNative, monkeypatch):
    import inspect
    from lawvm.finland.enactment_genesis import original_section_construction as source

    counts = dict(applications=0, rich_hashes=0, plain_hashes=0, source_checks=0, populations=0, profile_checks=0, readiness_laws=0)

    def count(module, name, key):
        real = getattr(module, name)

        def observed(*args, **kwargs):
            counts[key] += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, observed)

    for module, name, key in (
        (source, "construct_rich_section_ir", "applications"),
        (source, "structural_subtree_hash", "rich_hashes"),
        (original, "structural_subtree_hash", "plain_hashes"),
        (claims, "_check_original_body_claim_account", "source_checks"),
        (claims, "_span_table_baseline_and_residuals", "populations"),
        (body, "address_closed_profile_refusals", "profile_checks"),
        (claims, "_exact_checked_account_ready_laws", "readiness_laws"),
    ):
        count(module, name, key)
    historical_calls = dict(order=0, outcome=0)

    def historical_only(name, context_name, key):
        real = getattr(body, name)

        def observed(*args, **kwargs):
            frame = inspect.currentframe()
            assert frame is not None
            caller = frame.f_back
            del frame
            assert caller is not None
            assert caller.f_locals.get(context_name) is None, "discarded historical projection on modern inputs"
            historical_calls[key] += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(body, name, observed)

    historical_only("_ordered_contributions_under_single_carrier", "original_inputs", "order")
    historical_only("_cut2_outcome_from_source", "_original_inputs", "outcome")
    received = original.compose_owned_whole_work_original(
        work_id="2023/127", payload=native.payload,
        source_universe=original.owned_original_source_universe("2023/127"),
    )
    assert received.checked_programme is not None
    assert historical_calls["order"] > 0 and historical_calls["outcome"] > 0
    assert counts == dict(applications=12, rich_hashes=12, plain_hashes=10, source_checks=2, populations=3, profile_checks=2, readiness_laws=0)
    reference = native.composition.whole_work_original.checked_programme
    assert reference is not None
    for receive in (
        lambda: body.check_finland_body_fragment_composition(native.request, native.composition),
        lambda: _public_cut4(native.composition),
        lambda: citation.check_fragment_programme_checked_reference(
            native.request, reference,
            native.composition.observation_genesis, native.composition,
        ),
    ):
        for key in counts:
            counts[key] = 0
        assert receive() == ()
        assert counts == dict(applications=4, rich_hashes=4, plain_hashes=5, source_checks=1, populations=1, profile_checks=1, readiness_laws=0)


@pytest.mark.parametrize("slot", (
    "observation_genesis", "whole_work_original", "fpcp", "claim_root", "request",
    "cut2.outcome", "cut3.outcome", "cut4.outcome",
    "cut4.commitment", "cut4.closure_root", "fpcp.profile_id", "fpcp.account",
    "fpcp.account.account_root", "foreign_original", "foreign_composition",
))
def test_actual_receivers_refuse_malformed_composition_without_projecting_it(native: OriginalBodyNative, native_genesis_check, slot):
    value = native.composition
    supplied: FinlandBaseBodyFragmentComputation = replace(value)
    if slot == "foreign_composition":
        supplied = cast(FinlandBaseBodyFragmentComputation, object())
    elif slot == "foreign_original":
        class Foreign:
            def __eq__(self, other):
                raise AssertionError("foreign original protocol entered before species refusal")

        object.__setattr__(supplied, "whole_work_original", Foreign())
    elif slot.startswith("cut"):
        cut, name = slot.split(".")
        child = replace(getattr(value, cut))
        object.__delattr__(child, name)
        supplied = replace(supplied, **{cut: child})
    elif slot.startswith("fpcp."):
        assert value.fpcp is not None
        child = replace(value.fpcp)
        fields = slot.split(".")
        if len(fields) == 3:
            account = replace(child.account)
            object.__delattr__(account, fields[2])
            child = replace(child, account=account)
        else:
            object.__delattr__(child, fields[1])
        supplied = replace(supplied, fpcp=child)
    else:
        object.__delattr__(supplied, slot)
    violations = body.check_finland_body_fragment_composition(native.request, supplied)
    assert violations
    if slot in ("observation_genesis", "foreign_composition"):
        assert violations == (body.FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH,)
    assert body._check_body_fragment_composition_given_genesis_check(native.request, supplied, native_genesis_check) == violations
    subject = citation.fragment_programme_citation_subject(native.request, value.observation_genesis, supplied)
    assert subject.outcome is citation.FragmentProgrammeCitationOutcome.WITHHELD
    assert citation.FragmentProgrammeCitationBlocker.COMPOSITION_CHECK_NONEMPTY in subject.blockers
    assert citation.FragmentProgrammeCitationBlocker.FPCP_NOT_READY in subject.blockers
    assert subject.temporal_projections == subject.calendar_dates == ()
    assert subject.composition_root is subject.composition_claim_root is subject.cut4_closure_root is None
    assert subject.fpcp_profile_id is subject.fpcp_account_root is None
    assert subject.grouping_dependency_disposition is subject.grouping_dependency_evidence_root is None
    assert value.whole_work_original.checked_programme is not None
    assert citation.FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH in citation.check_fragment_programme_checked_reference(
        native.request, value.whole_work_original.checked_programme, value.observation_genesis, supplied,
    )


def test_outer_shape_refusal_precedes_the_observation_read(native: OriginalBodyNative, monkeypatch):
    supplied = replace(native.composition)
    object.__delattr__(supplied, "observation_genesis")
    assert body.FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH in body.check_finland_body_fragment_composition(native.request, supplied)
    monkeypatch.setattr(body, "_original_body_header_species_holds", lambda *args: True)
    with pytest.raises(AttributeError, match="observation_genesis"):
        citation.fragment_programme_citation_subject(native.request, native.composition.observation_genesis, supplied)


@pytest.mark.parametrize(("mode", "path"), (
    ("plain", ("claim_root",)),
    ("plain", ("cut2", "outcome")),
    ("plain", ("cut2", "account", "assignments")),
    ("plain", ("cut3", "outcome")),
    ("historical", ("claim_root",)),
    ("historical", ("cut4", "outcome")),
    ("historical", ("cut4", "commitment")),
    ("historical", ("cut4", "closure_root")),
    ("historical", ("fpcp", "account", "account_root")),
))
def test_plain_and_historical_receivers_refuse_before_reading_missing_slots(
    native: OriginalBodyNative, native_genesis_check, mode, path,
):
    if mode == "plain":
        from tests.test_fi_exact_source_topology_check_reuse import _act, _subject

        _, _, _, request, genesis = _subject(_act(1, 2))
        from lawvm.finland.enactment_genesis.check import (
            _check_enactment_genesis_given_topology_check,
            _recompute_topology_check,
        )

        checked = _check_enactment_genesis_given_topology_check(
            request, genesis, _recompute_topology_check(request),
        )
        value = body._compute_body_fragment_composition_given_genesis_check(request, genesis, checked)
        assert value.outcome is body.FragmentCompositionOutcome.OBSERVATION_ONLY_CONTINUATION
        profile = None
    else:
        request, genesis = native.request, native.composition.observation_genesis
        checked = native_genesis_check
        profile = claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
        value = body.compute_finland_body_fragment_composition(
            request, observation_genesis=genesis, checked_account_profile_id=profile,
        )
        assert value.outcome is body.FragmentCompositionOutcome.WITHHELD

    reference = citation.assemble_fragment_programme_checked_reference(
        request, genesis, value, checked_account_profile_id=profile,
    )
    assert reference.outcome is citation.FragmentProgrammeCitationOutcome.WITHHELD
    assert reference.composition_claim_root == value.claim_root
    assert citation.check_fragment_programme_checked_reference(
        request, reference, genesis, value, checked_account_profile_id=profile,
    ) == ()

    def without_slot(value, path):
        candidate = replace(value)
        slot, *children = path
        if children:
            object.__setattr__(candidate, slot, without_slot(getattr(value, slot), children))
        else:
            object.__delattr__(candidate, slot)
        return candidate

    supplied = without_slot(value, path)
    refusal = (body.FragmentCompositionCheckViolation.SUBJECT_IDENTITY_MISMATCH,)
    if path[0] == "cut2":
        refusal = (body.FragmentCompositionCheckViolation.CUT2_CHECK_FAILED, *refusal)
    assert body.check_finland_body_fragment_composition(
        request, supplied, checked_account_profile_id=profile,
    ) == refusal
    assert body._check_body_fragment_composition_given_genesis_check(request, supplied, checked) == refusal
    token = body._check_depth.set(1)
    try:
        assert body.check_finland_body_fragment_composition(
            request, supplied, checked_account_profile_id=profile,
        ) == refusal
    finally:
        body._check_depth.reset(token)

    subject = citation.fragment_programme_citation_subject(
        request, genesis, supplied, checked_account_profile_id=profile,
    )
    assert subject.outcome is citation.FragmentProgrammeCitationOutcome.WITHHELD
    assert subject.blockers == (
        citation.FragmentProgrammeCitationBlocker.COMPOSITION_CHECK_NONEMPTY,
        citation.FragmentProgrammeCitationBlocker.FPCP_NOT_READY,
    )
    assert subject.observation_programme_root == genesis.programme_root
    assert subject.temporal_projections == subject.calendar_dates == ()
    assert subject.composition_root is subject.composition_claim_root is subject.cut4_closure_root is None
    assert subject.fpcp_profile_id is subject.fpcp_account_root is None
    assert subject.grouping_dependency_disposition is subject.grouping_dependency_evidence_root is None
    assert subject.full_work_checked_origin is None and not subject.authorizes_mutation
    for supplied_reference in (reference, citation._reference_from_subject(subject)):
        assert citation.check_fragment_programme_checked_reference(
            request, supplied_reference, genesis, supplied, checked_account_profile_id=profile,
        ) == (citation.FragmentProgrammeReferenceCheckViolation.REFERENCE_MISMATCH,)


@pytest.mark.parametrize("parent", (None, "foreign-locus"))
def test_undeclared_construction_parent_remains_refused(native: OriginalBodyNative, parent):
    value = native.composition
    account = value.cut2.account
    changed = replace(account.loci[1], parent_locus_id=parent)
    account = _reseal(replace(account, loci=(account.loci[0], changed, *account.loci[2:])))
    assert body._original_body_candidate_profile(native.request, account, _inputs(native)) is None
    supplied = replace(value, cut2=replace(value.cut2, account=account))
    assert body.check_finland_body_fragment_composition(native.request, supplied)
    subject = citation.fragment_programme_citation_subject(native.request, value.observation_genesis, supplied)
    assert subject.outcome is citation.FragmentProgrammeCitationOutcome.WITHHELD
    assert subject.composition_root is subject.cut4_closure_root is None


def test_modern_programme_receives_j4_without_full_body_shape_reentry(native, monkeypatch):
    from lawvm.finland.original_enactment_source_completeness import compute as completeness

    def forbidden(*args, **kwargs):
        raise AssertionError("J4 reconstructed the full fragment composition")

    monkeypatch.setattr(completeness, "compute_finland_body_fragment_composition", forbidden, raising=False)
    real = body.compute_finland_body_fragment_composition
    def no_historical_shape(*args, **kwargs):
        if kwargs.get("checked_account_profile_id") == claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST:
            forbidden()
        return real(*args, **kwargs)
    monkeypatch.setattr(body, "compute_finland_body_fragment_composition", no_historical_shape)
    def interrupted(*args, **kwargs):
        raise RuntimeError("J4 shape interruption inside modern composition")
    with monkeypatch.context() as patch:
        patch.setattr(completeness, "_seal_cut3", interrupted)
        with pytest.raises(RuntimeError, match="J4 shape interruption"):
            body.compute_finland_body_fragment_composition(
                native.request, observation_genesis=native.composition.observation_genesis,
            )
    assert body._composition_depth.get() == 0
    assert body._source_owned_close_depth.get() == 0
    assert body._check_depth.get() == 0
    assert body._owner_check.get() is False
    value = body.compute_finland_body_fragment_composition(
        native.request, observation_genesis=native.composition.observation_genesis,
    )
    assert body.check_finland_body_fragment_composition(native.request, value) == ()
    assert value.fpcp is not None
    assert value.cut4.commitment is not None
    assert native.composition.fpcp is not None
    assert value.fpcp.account.account_root == native.composition.fpcp.account.account_root
    assert value.composition_root == native.composition.composition_root
    assert value.claim_root == native.composition.claim_root
    assert len(value.cut4.commitment.members) == 9
    assert value.account.checked_finland_base_origin is None
    assert value.account.legal_state_value is None
    assert value.account.base_history_origin is None
    reference = citation.assemble_fragment_programme_checked_reference(
        native.request, value.observation_genesis, value,
    )
    assert citation.check_fragment_programme_checked_reference(
        native.request, reference, value.observation_genesis, value,
    ) == ()


def _foreign_qualification():
    return regime.QualifiedFinnishOriginalRegime(
        work_id="2099/999",
        product=regime.SourceRegimeProductKind.FINNISH_ORIGINAL_EXPRESSION_AS_PUBLISHED,
        source_horizon=BaseSourceHorizon.ORIGINAL_ENACTMENT,
        revision_id="foreign-revision",
        fin_main_xml_digest="0" * 64,
        correction_collection_url="https://www.finlex.fi/fi/lainsaadanto/oikaisut",
        correction_collection_fetch_utc="2099-01-01",
        correction_collection_digest="0" * 64,
        correction_ledger_base="0" * 64,
    )


def test_genuine_body9_receipt_carries_no_qualification_and_passes_checker(native: OriginalBodyNative):
    assert native.composition.whole_work_original.consumption_status is original.WholeWorkOriginalConsumptionStatus.CONSUMED
    assert len(native.composition.whole_work_original.sections) == 9
    assert native.composition.whole_work_original.qualified_source_regime is None
    assert body.check_finland_body_fragment_composition(native.request, native.composition) == ()


def test_foreign_qualification_graft_fails_modern_body_checker(native: OriginalBodyNative):
    grafted = replace(
        native.composition,
        whole_work_original=replace(native.composition.whole_work_original, qualified_source_regime=_foreign_qualification()),
    )
    assert grafted.whole_work_original.qualified_source_regime is not None
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, grafted)


def test_foreign_qualification_graft_fails_historical_body_checker(native: OriginalBodyNative):
    historical = body.compute_finland_body_fragment_composition(
        native.request, observation_genesis=native.composition.observation_genesis,
        checked_account_profile_id=claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    )
    assert body.check_finland_body_fragment_composition(
        native.request, historical,
        checked_account_profile_id=claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    ) == ()
    grafted = replace(
        historical,
        whole_work_original=replace(historical.whole_work_original, qualified_source_regime=_foreign_qualification()),
    )
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(
        native.request, grafted,
        checked_account_profile_id=claims.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION_V4,
    )


def test_foreign_qualification_graft_fails_claims_body_original_receiver(native: OriginalBodyNative):
    value = native.composition
    assert value.fpcp is not None
    grafted_receipt = replace(value.whole_work_original, qualified_source_regime=_foreign_qualification())
    assert claims.check_fragment_programme_claims(
        native.request, value.observation_genesis, value.fpcp.account,
        cut2_account_root=value.cut2.account.account_root,
        ordered_contribution_keys=value.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload, body_cut2=value.cut2, body_original=value.whole_work_original,
    ) == ()
    assert claims.FpcpCheckViolation.SUBJECT_MISMATCH in claims.check_fragment_programme_claims(
        native.request, value.observation_genesis, value.fpcp.account,
        cut2_account_root=value.cut2.account.account_root,
        ordered_contribution_keys=value.cut2.account.ordered_contribution_keys,
        source_bytes=native.payload, body_cut2=value.cut2, body_original=grafted_receipt,
    )


def test_disabled_receipt_header_guard_admits_graft_proving_liveness(native: OriginalBodyNative, monkeypatch):
    grafted = replace(
        native.composition,
        whole_work_original=replace(native.composition.whole_work_original, qualified_source_regime=_foreign_qualification()),
    )
    assert body.FragmentCompositionCheckViolation.WHOLE_WORK_ORIGINAL_MISMATCH in body.check_finland_body_fragment_composition(native.request, grafted)
    monkeypatch.setattr(original, "_original_receipt_header_species_holds", lambda _candidate: True)
    assert body.check_finland_body_fragment_composition(native.request, grafted) == ()
