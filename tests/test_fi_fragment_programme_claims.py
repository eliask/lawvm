"""WITHHOLD-honest FPCP qualification panel (Q-N*/Q-H*/Q-Neg1).

Drives request → genesis → cuts 2–4 → public FPCP checker. Does not claim
helper True, positive cut-4 projection, mint, or serving.
"""

from dataclasses import replace

import pytest

from lawvm.finland.enactment_genesis import (
    FragmentTemporalClaimKind,
    ProgrammeClosureOutcome,
    check_fragment_programme_claims,
    compute_finland_body_fragment_composition,
    produce_fragment_programme_claims,
    shared_exact_subject_account_ready,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    MISSING_EMPTY_CLAIM_EVIDENCE,
    MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION,
    MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION,
    _grouping_dependency_evidence_available,
    _source_owned_temporal_claim_available,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    AtomDispositionKind,
    BindingKind,
    FPCP_IRREL_EMPTY_CHANNEL_V1,
    FragmentProgrammeClaimAccount,
    FragmentProgrammeClaimOutcome,
    FpcpCheckViolation,
    GENESIS_GROUPING_DEPENDENCY_POPULATION,
    MemberCompositionResult,
    OccurrenceDisposition,
    RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
    RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5,
    SummaryClaimKind,
    TEMPORAL_APPLICABILITY_POPULATION,
    _atom_text,
    atom_disposition_witness_root_for,
    coverage_account_root_for,
    fragment_programme_claim_account_root_for,
    occurrence_evidence_root_for,
)


def _native_composition(work_id: str):
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )

    bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    return request, genesis, composition


def _assert_helpers_literal_false(request, genesis, cut2) -> None:
    assert _source_owned_temporal_claim_available(request, genesis, cut2) is False
    assert _grouping_dependency_evidence_available(request, genesis, cut2) is False


def _assert_cut4_missing_semantics(composition) -> None:
    assert composition.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
    assert composition.cut4.commitment is not None
    assert all(
        row.claim_kind is FragmentTemporalClaimKind.MISSING_SEMANTICS
        and row.evidence_root is None
        for row in composition.cut4.commitment.temporal_claims
    )
    assert (
        composition.cut4.commitment.grouping_dependency_disposition
        == "missing_semantics"
    )
    assert composition.cut4.commitment.grouping_dependency_evidence_root is None


def _reseal_account_dispositions(
    account: FragmentProgrammeClaimAccount,
    dispositions: tuple,
) -> FragmentProgrammeClaimAccount:
    """Reseal disposition witnesses + coverage/account roots after a forge."""
    resealed_rows = []
    for row in dispositions:
        witness = atom_disposition_witness_root_for(
            atom_id=row.atom_id,
            relation_id=row.relation_id,
            disposition=row.disposition,
            irrelevance_rule_id=row.irrelevance_rule_id,
            residual_id=row.residual_id,
            consumed_span_start=row.consumed_span_start,
            consumed_span_end=row.consumed_span_end,
        )
        resealed_rows.append(replace(row, witness_root=witness))
    dispositions = tuple(resealed_rows)
    coverage_root = coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in account.coverage_atoms),
        disposition_witness_roots=tuple(d.witness_root for d in dispositions),
    )
    account_root = fragment_programme_claim_account_root_for(
        profile_id=account.profile_id,
        work_id=account.work_id,
        bound_bss_claim_root=account.bound_bss_claim_root,
        bound_bss_source_set_root=account.bound_bss_source_set_root,
        int_p_bank_root=account.int_p_bank_root,
        cut2_account_root=account.cut2_account_root,
        ordered_contribution_keys=account.ordered_contribution_keys,
        occurrence_evidence_roots=tuple(
            o.occurrence_evidence_root for o in account.temporal_occurrences
        ),
        member_summary_roots=tuple(
            b.summary_evidence_root for b in account.member_bundles
        ),
        attachment_evidence_root=(
            None
            if account.act_level_attachment is None
            else account.act_level_attachment.attachment_evidence_root
        ),
        grouping_disposition=account.grouping.disposition,
        grouping_evidence_root=account.grouping.grouping_evidence_root,
        residual_roots=tuple(r.residual_root for r in account.named_residuals),
        coverage_account_root=coverage_root,
        empty_coverage_roots=tuple(
            c.coverage_root for c in account.empty_coverages
        ),
        outcome=account.outcome,
    )
    return replace(
        account,
        atom_dispositions=dispositions,
        coverage_account_root=coverage_root,
        account_root=account_root,
    )


def _forge_empty_channel_irrel(row):
    return replace(
        row,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=FPCP_IRREL_EMPTY_CHANNEL_V1,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
    )


@pytest.mark.parametrize(
    ("work_id", "calendar_date", "member_count", "residual_id"),
    [
        (
            "2023/127",
            "2023-01-31",
            5,
            RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
        ),
        (
            "2024/716",
            "2025-01-01",
            4,
            RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5,
        ),
    ],
)
def test_q_n_native_withhold_honest_fpcp(
    work_id: str,
    calendar_date: str,
    member_count: int,
    residual_id: str,
) -> None:
    """Q-N1 / Q-N2 — native WITHHOLD + retained commencement + named residual."""
    request, genesis, composition = _native_composition(work_id)
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account

    _assert_cut4_missing_semantics(composition)
    _assert_helpers_literal_false(request, genesis, composition.cut2)

    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert fpcp.check_violations == ()
    assert {o.payload.calendar_date for o in account.temporal_occurrences} == {
        calendar_date
    }
    assert len(account.member_bundles) == member_count
    assert account.act_level_attachment is not None
    assert len(account.act_level_attachment.attached_occurrence_ids) >= 1
    assert all(
        b.composition_result
        is MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
        and b.summary_claim_kind is SummaryClaimKind.SOURCE_CLAIM_RETAINED
        for b in account.member_bundles
    )
    # Act-wide binding retained on every member; cut-4 must not erase via empty.
    assert not any(
        row.claim_kind is FragmentTemporalClaimKind.EVIDENCED_EMPTY_NA
        for row in composition.cut4.commitment.temporal_claims
    )
    residual_ids = {row.residual_id for row in account.named_residuals}
    assert residual_id in residual_ids
    assert any(
        n == f"fpcp_residual:{residual_id}"
        for n in composition.account.frontier_notes
    )
    assert shared_exact_subject_account_ready(account, fpcp.check_violations) is False

    # Public checker re-entry on the carried account stays clean.
    assert (
        check_fragment_programme_claims(
            request,
            genesis,
            account,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=(
                composition.cut2.account.ordered_contribution_keys
            ),
        )
        == ()
    )


def test_q_x1_commencement_crosswalk_and_forged_member_bind() -> None:
    """Q-X1 — commencement occurrence matches Int-P; wrong-member bind fails."""
    request, genesis, composition = _native_composition("2023/127")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account
    assert composition.cut4.commitment is not None

    # Commencement section occurrence appears in Int-P / programme crosswalk.
    commencement_keys = [
        key
        for key in composition.cut2.account.ordered_contribution_keys
        if "eid:sec_9" in key or "|eid:sec_9|" in key or "sec_9" in key
    ]
    assert commencement_keys
    member_ids = {row.member_id for row in composition.cut4.commitment.members}
    assert any(key in mid for key in commencement_keys for mid in member_ids)

    # Forged wrong-member binding: drop act-wide roots from one bundle.
    assert len(account.member_bundles) >= 2
    victim = account.member_bundles[0]
    forged_bundle = replace(
        victim,
        bound_occurrence_ids=(),
        bound_occurrence_evidence_roots=(),
        composition_result=MemberCompositionResult.WITHHELD_UNRESOLVED_COMPOSITION,
        summary_claim_kind=None,
        summary_evidence_root=None,
    )
    forged = replace(
        account,
        member_bundles=(forged_bundle,) + account.member_bundles[1:],
    )
    violations = check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert FpcpCheckViolation.OCCURRENCE_BINDING in violations
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_q_h1_forged_commencement_calendar_date() -> None:
    """Q-H1 — forged calendar_date → FPCP refuse / CONTRADICTED path."""
    request, genesis, composition = _native_composition("2024/716")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account
    assert account.temporal_occurrences
    occ = account.temporal_occurrences[0]
    forged_payload = replace(occ.payload, calendar_date="2099-12-31")
    forged_root = occurrence_evidence_root_for(
        construction_family_id=occ.construction_family_id,
        expression_kind=occ.expression_kind,
        calendar_date=forged_payload.calendar_date,
        temporal_qualifier=forged_payload.temporal_qualifier,
        binding_kind=occ.target_binding.kind,
        provision_ref=occ.target_binding.provision_ref,
        syntax_witness=occ.syntax_witness,
        disposition=occ.disposition,
    )
    forged_occ = replace(
        occ,
        payload=forged_payload,
        occurrence_evidence_root=forged_root,
    )
    forged = replace(account, temporal_occurrences=(forged_occ,))
    violations = check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert (
        FpcpCheckViolation.FORGED_DATE in violations
        or FpcpCheckViolation.OCCURRENCE_PAYLOAD in violations
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_q_h2_act_wide_bound_only_to_member_subset() -> None:
    """Q-H2 — act-wide claim attached only to a member subset is refused."""
    request, genesis, composition = _native_composition("2023/127")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account
    assert account.act_level_attachment is not None
    assert len(account.member_bundles) == 5

    # Keep attachment claiming act-wide, but bind only two members.
    trimmed = []
    for i, bundle in enumerate(account.member_bundles):
        if i < 2:
            trimmed.append(bundle)
        else:
            trimmed.append(
                replace(
                    bundle,
                    bound_occurrence_ids=(),
                    bound_occurrence_evidence_roots=(),
                    composition_result=(
                        MemberCompositionResult.WITHHELD_UNRESOLVED_COMPOSITION
                    ),
                    summary_claim_kind=None,
                    summary_evidence_root=None,
                )
            )
    forged = replace(account, member_bundles=tuple(trimmed))
    violations = check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert FpcpCheckViolation.OCCURRENCE_BINDING in violations
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_q_h3_empty_coverage_while_residual_undisposed() -> None:
    """Q-H3 — empty-cert while expiry/territorial residual remains → refuse."""
    request, genesis, composition = _native_composition("2023/127")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account
    assert account.named_residuals
    assert not account.empty_coverages

    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        EmptyClaimEvidenceCoverage,
        FPCP_EMPTY_NA_EQUIVALENCE_V1,
        TEMPORAL_APPLICABILITY_POPULATION,
        empty_claim_coverage_root_for,
    )

    forged_cov = EmptyClaimEvidenceCoverage(
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
        coverage_account_root=account.coverage_account_root,
        relevant_claim_count=0,
        blocking_unknown_count=0,
        coverage_root=empty_claim_coverage_root_for(
            relation_id=TEMPORAL_APPLICABILITY_POPULATION,
            empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
            coverage_account_root=account.coverage_account_root,
            relevant_claim_count=0,
            blocking_unknown_count=0,
        ),
    )
    forged = replace(
        account,
        named_residuals=(),
        empty_coverages=(forged_cov,),
    )
    violations = check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert FpcpCheckViolation.RESIDUAL_DROPPED in violations
    assert FpcpCheckViolation.EMPTY_COVERAGE_FORGED in violations
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_q_h8_checker_clean_withheld_keeps_both_helpers_false() -> None:
    """Q-H8 — checker-clean WITHHELD ⇒ SharedExactSubjectAccountReady False."""
    request, genesis, composition = _native_composition("2024/716")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account

    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert fpcp.check_violations == ()
    assert account.temporal_occurrences
    assert all(
        o.disposition is OccurrenceDisposition.ADMITTED_FIXED_DATE
        and o.target_binding.kind is BindingKind.ACT_WIDE
        for o in account.temporal_occurrences
    )
    # Grouping arm incomplete / residual under first profile.
    assert account.grouping.disposition.value == "withheld_residual"
    assert shared_exact_subject_account_ready(account, ()) is False
    # No arm-local True: both helpers stay literal False together.
    temporal = _source_owned_temporal_claim_available(
        request, genesis, composition.cut2
    )
    grouping = _grouping_dependency_evidence_available(
        request, genesis, composition.cut2
    )
    assert (temporal, grouping) == (False, False)


def test_q_neg1_lab_without_commencement_conserved() -> None:
    """Q-Neg1 — lab/abridged without commencement stays MISSING + WITHHOLD."""
    from tests.test_fi_enactment_genesis import _plain_section_composition_pair

    request, genesis, composition = _plain_section_composition_pair()
    fpcp = composition.fpcp
    assert fpcp is not None
    _assert_cut4_missing_semantics(composition)
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    assert fpcp.account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert fpcp.account.temporal_occurrences == ()
    assert MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION in (
        composition.account.frontier_notes
    )
    assert MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION in (
        composition.account.frontier_notes
    )
    assert MISSING_EMPTY_CLAIM_EVIDENCE in composition.account.frontier_notes


def test_helpers_remain_literal_false_bodies() -> None:
    """STOP: helper flip not authorized — bodies stay literal False."""
    import ast
    import inspect

    from lawvm.finland.enactment_genesis import body_fragment_composition as mod

    for fn in (
        mod._source_owned_temporal_claim_available,
        mod._grouping_dependency_evidence_available,
    ):
        src = inspect.getsource(fn)
        assert "return False" in src
        tree = ast.parse(src)
        calls = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Call)
        ]
        # No runtime call to the future SharedExactSubjectAccountReady predicate.
        for call in calls:
            if isinstance(call.func, ast.Name):
                assert call.func.id != "shared_exact_subject_account_ready"
            if isinstance(call.func, ast.Attribute):
                assert call.func.attr != "shared_exact_subject_account_ready"


def test_producer_does_not_claim_produced_under_first_profile_natives() -> None:
    """§7.4 — first-profile natives cannot reach account PRODUCED."""
    for work_id in ("2023/127", "2024/716"):
        request, genesis, composition = _native_composition(work_id)
        account = produce_fragment_programme_claims(
            request,
            genesis,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=(
                composition.cut2.account.ordered_contribution_keys
            ),
        )
        assert account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED


def test_a_i1_forged_empty_channel_on_expiry_residual_prose_refused() -> None:
    """A-I1 — invent empty-channel PROVED_IRRELEVANT on expiry prose → refuse."""
    request, genesis, composition = _native_composition("2023/127")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account
    assert fpcp.check_violations == ()

    residual_atom_ids = {
        row.atom_id
        for row in account.named_residuals
        if row.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    }
    assert residual_atom_ids
    atoms = {a.atom_id: a for a in account.coverage_atoms}
    for atom_id in residual_atom_ids:
        text = _atom_text(request, atoms[atom_id])
        assert text.strip(), "expiry residual prose must be nonempty"

    forged_rows = []
    flipped = 0
    for row in account.atom_dispositions:
        if row.atom_id in residual_atom_ids:
            forged_rows.append(_forge_empty_channel_irrel(row))
            flipped += 1
        else:
            forged_rows.append(row)
    assert flipped >= 1
    # Keep named residual rows; only disposition kinds are forged + resealed.
    forged = _reseal_account_dispositions(account, tuple(forged_rows))
    violations = check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in violations
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_a_i1_grouping_empty_channel_on_nonempty_consumed_atom_refused() -> None:
    """A-I1 — grouping-row empty-channel on commencement-consumed atom → refuse."""
    request, genesis, composition = _native_composition("2023/127")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account

    consumed = [
        row
        for row in account.atom_dispositions
        if row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
        and row.disposition
        is AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
    ]
    assert len(consumed) == 1
    target_atom_id = consumed[0].atom_id
    atoms = {a.atom_id: a for a in account.coverage_atoms}
    text = _atom_text(request, atoms[target_atom_id])
    assert text.strip()
    assert "voimaan" in text.casefold()

    forged_rows = []
    flipped = 0
    for row in account.atom_dispositions:
        if (
            row.atom_id == target_atom_id
            and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
        ):
            forged_rows.append(_forge_empty_channel_irrel(row))
            flipped += 1
        else:
            forged_rows.append(row)
    assert flipped == 1
    forged = _reseal_account_dispositions(account, tuple(forged_rows))
    violations = check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in violations
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_a_i1_honest_whitespace_only_empty_channel_still_passes() -> None:
    """A-I1 — honest whitespace-only empty-channel control remains checker-clean."""
    request, genesis, composition = _native_composition("2023/127")
    fpcp = composition.fpcp
    assert fpcp is not None
    account = fpcp.account
    assert fpcp.check_violations == ()

    atoms = {a.atom_id: a for a in account.coverage_atoms}
    whitespace_irrel = [
        row
        for row in account.atom_dispositions
        if row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        and row.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1
        and _atom_text(request, atoms[row.atom_id]) != ""
        and not _atom_text(request, atoms[row.atom_id]).strip()
    ]
    assert whitespace_irrel, "need a whitespace-only empty-channel control atom"
    # Public checker re-entry stays clean on the honest native account.
    assert (
        check_fragment_programme_claims(
            request,
            genesis,
            account,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=(
                composition.cut2.account.ordered_contribution_keys
            ),
        )
        == ()
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)
