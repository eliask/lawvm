"""WITHHOLD-honest FPCP qualification panel (Q-N*/Q-H*/Q-Neg1) plus J3.

Drives request → genesis → cuts 2–4 → public FPCP checker. The J3 successor
opt-in is explicit. Production default helpers stay false. Does not claim
native PRODUCED, cut-4 PRODUCED for 2023/127 or 2024/716, mint, or serving.
"""

from dataclasses import replace

import pytest

from lawvm.finland.enactment_genesis import (
    FragmentTemporalClaimKind,
    ProgrammeClosureOutcome,
    check_fragment_programme_claims,
    compute_finland_body_fragment_composition,
    compute_fragment_programme_claims,
    produce_fragment_programme_claims,
    shared_exact_subject_account_ready,
)
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    MISSING_EMPTY_CLAIM_EVIDENCE,
    MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION,
    MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION,
    _grouping_dependency_evidence_available,
    _plain_section_source_scope,
    _source_owned_temporal_claim_available,
)
from lawvm.finland.enactment_genesis.fragment_programme_claims import (
    AtomDispositionKind,
    BindingKind,
    CoverageChannel,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
    FPCP_IRREL_EMPTY_CHANNEL_V1,
    FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1,
    FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
    FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1,
    FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
    FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    FragmentProgrammeClaimAccount,
    FragmentProgrammeClaimOutcome,
    FpcpCheckViolation,
    GENESIS_GROUPING_DEPENDENCY_POPULATION,
    GroupingArmDisposition,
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
    shared_exact_checked_account_ready,
)
import lawvm.finland.enactment_genesis.fragment_programme_claims as fpcp_module
from lawvm.finland.regulated_action_validity import NATIVE_ATOM_ID


def _native_composition(work_id: str):
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )

    bss, payload, revision_id = _bss_and_bytes_for_work(work_id)
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis,
        checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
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
        span_disposition_records=account.span_disposition_records,
        span_supersession=account.span_supersession,
        inline_source_scope_root=account.inline_source_scope_root,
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
            5,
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
    source_scope = _plain_section_source_scope(
        request,
        genesis,
        composition.cut2,
        composition.cut3,
    )
    assert (
        check_fragment_programme_claims(
            request,
            genesis,
            account,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=(
                composition.cut2.account.ordered_contribution_keys
            ),
            source_scope=source_scope,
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
    """Default helpers stay false. The only true return is the shared predicate."""
    import ast
    import inspect

    from lawvm.finland.enactment_genesis import body_fragment_composition as mod

    call_names: list[list[str]] = []
    for fn in (
        mod._source_owned_temporal_claim_available,
        mod._grouping_dependency_evidence_available,
    ):
        src = inspect.getsource(fn)
        assert "return False" in src
        assert "return True" not in src
        tree = ast.parse(src)
        names: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    assert func.id != "shared_exact_subject_account_ready"
                    if func.id == "shared_exact_checked_account_ready":
                        names.append(func.id)
                if isinstance(func, ast.Attribute):
                    assert func.attr != "shared_exact_subject_account_ready"
                    if func.attr == "shared_exact_checked_account_ready":
                        names.append(func.attr)
            if isinstance(node, ast.Return) and isinstance(node.value, ast.Call):
                returned = node.value.func
                if isinstance(returned, ast.Name):
                    assert returned.id == "shared_exact_checked_account_ready"
                elif isinstance(returned, ast.Attribute):
                    assert returned.attr == "shared_exact_checked_account_ready"
        assert names == ["shared_exact_checked_account_ready"]
        call_names.append(names)
        # The first executable statement returns False when checked_account
        # is omitted. It does not read request, genesis, or cut-2.
        func_def = tree.body[0]
        assert isinstance(func_def, ast.FunctionDef)
        statements = list(func_def.body)
        if (
            statements
            and isinstance(statements[0], ast.Expr)
            and isinstance(statements[0].value, ast.Constant)
        ):
            statements = statements[1:]
        guard = statements[0]
        assert isinstance(guard, ast.If)
        assert isinstance(guard.test, ast.Compare)
        assert isinstance(guard.test.left, ast.Name)
        assert guard.test.left.id == "checked_account"
        assert any(isinstance(op, ast.Is) for op in guard.test.ops)
        assert any(
            isinstance(item, ast.Constant) and item.value is None
            for item in guard.test.comparators
        )
        assert isinstance(guard.body[0], ast.Return)
        assert isinstance(guard.body[0].value, ast.Constant)
        assert guard.body[0].value.value is False
    assert call_names[0] == call_names[1]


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


def test_rich_profile_rejects_an_empty_inline_evidence_population() -> None:
    from dataclasses import replace

    from lawvm.finland.enactment_genesis import body_fragment_composition as body
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE,
    )
    from lawvm.finland.enactment_genesis.rich_inline_source_scope import (
        produce_inline_source_scope_evidence,
    )

    request, genesis, composition = _native_composition("2024/716")
    evidence = produce_inline_source_scope_evidence(request, genesis)
    assert evidence.bindings == ()
    source_scope = body._plain_section_source_scope(
        request, genesis, composition.cut2, composition.cut3
    )
    forged = replace(
        composition.fpcp.account,
        profile_id=(
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_PLAIN_SECTION_RICH_SOURCE_SCOPE
        ),
        inline_source_scope_root=evidence.evidence_root,
    )
    violations = check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        source_scope=source_scope,
    )
    assert FpcpCheckViolation.PROFILE_MISMATCH in violations


# ---------------------------------------------------------------------------
# A2-F9 premises profile. Opt-in. /first stays the size-one irrelevance set.
# The F8 commencement lemma is not implemented. Digit-leaf stays unadopted.
# ---------------------------------------------------------------------------

_DIGIT_LEAF_RULE_ID = "fpcp_irrel_digit_label_leaf_v1"
_COMMENCEMENT_LEMMA_RULE_ID = (
    "fpcp_irrel_grouping_admitted_fixed_date_commencement_v1"
)
_CUE_YHDESSA_KANSSA = "fpcp_cue_atomic_coactivation_yhdessa_kanssa_v1"
_F9_RULE_IDS = frozenset(
    {
        FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
        FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
        FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
    }
)

_ATOM_B = (
    "Luonnonhaittakorvausta voidaan myöntää ja maksaa "
    "strategiasuunnitelman voimassaoloaikana valtion talousarviossa "
    "osoitettujen varojen rajoissa."
)
_COMM = "Tämä laki tulee voimaan 1 päivänä tammikuuta 2025."
_ORD = "Tätä säännöstä sovelletaan vain alueella."
_LATER = "Tämä laki tulee voimaan myöhemmin."
_JO = (
    "Sen 18 luvun 19 § tulee kuitenkin voimaan jo 1 päivänä toukokuuta 2019."
)
_PROSE = "Tavallinen virke ilman aikamäärettä."
_CUE_HEADING = "Voimaantulo yhdessä 4 §:n kanssa"
_CUE_NUM = "2 § yhdessä 4 §:n kanssa"

_F9_BUNDLE: tuple | None = None
_NATIVE_BUNDLE: dict[str, tuple] = {}


def _section_xml(
    n: str,
    heading: str,
    paragraphs: tuple[str, ...],
    *,
    num: str | None = None,
) -> str:
    num_text = f"{n} §" if num is None else num
    subs = "".join(
        f'<subsection eId="sec_{n}__subsec_{i}">'
        f"<content><p>{para}</p></content>"
        "</subsection>"
        for i, para in enumerate(paragraphs, start=1)
    )
    return (
        f'<section eId="sec_{n}">'
        f"<num>{num_text}</num>"
        f"<heading>{heading}</heading>"
        f"{subs}"
        "</section>"
    )


def _f9_payload() -> bytes:
    from tests.test_fi_enactment_genesis import _akn_act

    sections = [
        _section_xml("1", "Soveltamisala", (_ATOM_B,)),
        _section_xml("2", "Voimaantulo", (_COMM,)),
        _section_xml("3", "Voimaantulo ja siirtymäsäännökset", (_ORD,)),
        _section_xml("4", "2 §", ("2 §",)),
        _section_xml("5", "Alue", (_ORD,)),
        _section_xml("6", _ATOM_B, (_ORD,)),
        _section_xml("9", "Voimaantulo", (_COMM, _ORD)),
        _section_xml("10", "Voimaantulo", (_COMM, _LATER)),
        _section_xml("11", "Voimaantulo", (_JO,)),
        _section_xml("12", _CUE_HEADING, (_COMM, _ORD)),
        _section_xml("16", "Voimaantulo", (_ORD,)),
        _section_xml("21", "Otsikko", (_PROSE,), num="2 § Voimaantulo"),
        _section_xml("22", "Otsikko", (_PROSE,), num="§ 2"),
        _section_xml("23", "Otsikko", (_PROSE,), num="2 pykälä"),
        _section_xml("24", "Otsikko", (_PROSE,), num=_CUE_NUM),
        _section_xml("26", "Otsikko", (_PROSE,), num="2\u00a0§"),
        _section_xml("27", "Otsikko", (_PROSE,), num="\uff12 §"),
        _section_xml("15", "Muu", (_PROSE,), num="15 a §"),
        _section_xml("31", "Vieras", (_PROSE,), num="EI"),
        _section_xml("32", _COMM, (_ORD,)),
        _section_xml("33", "   ", (_COMM, _ORD)),
        (
            '<section eId="sec_25">'
            '<num eId="num_25">2 §</num>'
            '<heading eId="h_25">Voimaantulo</heading>'
            '<subsection eId="sec_25__subsec_1">'
            f"<content><p>{_COMM}</p></content>"
            "</subsection></section>"
        ),
        (
            '<section eId="sec_28">'
            "<num>28 §</num><heading>Muu</heading>"
            '<subsection eId="sec_28__subsec_1"><content>'
            f"<p>{_PROSE}</p><num>2 §</num>"
            "</content></subsection></section>"
        ),
        (
            '<section eId="sec_34">'
            "<num>34 §</num><heading>Muu</heading>"
            '<subsection eId="sec_34__subsec_1"><content>'
            '<block name="al"><num>2 §</num></block>'
            "</content></subsection></section>"
        ),
        (
            '<section eId="sec_29">'
            "<num>29 §</num>"
            "<heading>Voimaantulo</heading>operative prose"
            '<subsection eId="sec_29__subsec_1">'
            f"<content><p>{_COMM}</p></content>"
            "</subsection></section>"
        ),
        (
            '<section eId="sec_30">'
            "<num>30 §</num><heading>Muu</heading>"
            '<subsection eId="sec_30__subsec_1">'
            f"<content><p>{_PROSE}</p></content>"
            "</subsection>"
            '<quotedStructure eId="sec_30__qstr_1">'
            '<section eId="sec_2__qstr_1__sec_1">'
            "<num>2 §</num><heading>Voimaantulo</heading>"
            '<subsection eId="sec_2__qstr_1__sec_1__subsec_1">'
            f"<content><p>{_COMM}</p></content>"
            "</subsection></section></quotedStructure></section>"
        ),
    ]
    return _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        + "".join(sections)
        + "</hcontainer>"
    )


def _produce(request, genesis, composition, profile_id: str = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST):
    return produce_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        profile_id=profile_id,
    )


def _check(request, genesis, composition, account):
    return check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )


def _f9_bundle():
    """One genesis of the hostile gallery. Accounts are checker-clean."""
    global _F9_BUNDLE
    if _F9_BUNDLE is not None:
        return _F9_BUNDLE
    from lawvm.finland.enactment_genesis import (
        FragmentElaborationOutcome,
        check_finland_body_fragment_composition,
        check_finland_enactment_genesis,
        compute_finland_enactment_genesis,
    )
    from tests.test_fi_enactment_genesis import (
        _closed_bss,
        _genesis_request,
        _matching_predecessors,
    )

    payload = _f9_payload()
    bss, raw, revision_id = _closed_bss(payload=payload, revision_id="rev:f9-gallery")
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, raw, revision_id)
    )
    request = _genesis_request(
        bss,
        raw,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    genesis = compute_finland_enactment_genesis(request)
    assert check_finland_enactment_genesis(request, genesis) == ()
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    assert composition.cut2.outcome is FragmentElaborationOutcome.PRODUCED
    assert composition.cut2.account.ordered_contribution_keys
    assert check_finland_body_fragment_composition(request, composition) == ()
    first = _produce(request, genesis, composition)
    premises = _produce(
        request,
        genesis,
        composition,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    )
    assert _check(request, genesis, composition, first) == ()
    assert _check(request, genesis, composition, premises) == ()
    _F9_BUNDLE = (request, genesis, composition, first, premises)
    return _F9_BUNDLE


def _native_bundle(work_id: str):
    if work_id not in _NATIVE_BUNDLE:
        _NATIVE_BUNDLE[work_id] = _native_composition(work_id)
    return _NATIVE_BUNDLE[work_id]


def _syntax_index(request, revision_id: str):
    from lawvm.finland.enactment_genesis.plain_section_content_syntax import (
        index_syntax_units,
    )

    matches = [
        binding
        for binding in request.revision_syntax_bindings
        if binding.revision_id == revision_id and binding.syntax is not None
    ]
    assert len(matches) == 1
    return index_syntax_units(matches[0].syntax)


def _parent_unit(request, atom):
    index = _syntax_index(request, atom.revision_id)
    unit = index[atom.unit_id]
    parent_path, _child = unit.source_path.rsplit("/", 1)
    if parent_path == "":
        return unit, None
    return unit, index.get(f"u:{parent_path}")


def _pair(account, atom_id: str):
    temporal = next(
        row
        for row in account.atom_dispositions
        if row.atom_id == atom_id
        and row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
    )
    grouping = next(
        row
        for row in account.atom_dispositions
        if row.atom_id == atom_id
        and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
    )
    return temporal, grouping


def _text_atoms(request, account, text: str, *, channel=CoverageChannel.ELEMENT_TEXT):
    return tuple(
        atom
        for atom in account.coverage_atoms
        if atom.channel is channel and _atom_text(request, atom) == text
    )


def _assert_unknown(temporal, grouping) -> None:
    assert temporal.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert temporal.irrelevance_rule_id is None
    assert temporal.residual_id is None
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert grouping.irrelevance_rule_id is None
    assert grouping.residual_id is None


def _assert_section_label(temporal, grouping) -> None:
    assert temporal.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert temporal.irrelevance_rule_id == FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
    assert temporal.residual_id is None
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert grouping.irrelevance_rule_id is None


def _assert_heading_support(temporal, grouping) -> None:
    assert temporal.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert temporal.irrelevance_rule_id == FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1
    assert grouping.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert grouping.irrelevance_rule_id == FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1
    assert temporal.irrelevance_rule_id != grouping.irrelevance_rule_id


def _forge_relation(
    account,
    atom_id: str,
    relation_id: str,
    *,
    disposition: AtomDispositionKind,
    rule_id: str | None,
    residual_id: str | None = None,
):
    rows = []
    flipped = 0
    for row in account.atom_dispositions:
        if row.atom_id == atom_id and row.relation_id == relation_id:
            rows.append(
                replace(
                    row,
                    disposition=disposition,
                    irrelevance_rule_id=rule_id,
                    residual_id=residual_id,
                    consumed_span_start=None,
                    consumed_span_end=None,
                )
            )
            flipped += 1
        else:
            rows.append(row)
    assert flipped == 1
    return _reseal_account_dispositions(account, tuple(rows))


def test_a2_f9_discriminating_subject_and_first_stays_size_one() -> None:
    """Positive sec_2 fires the three ids together. /first cites none of them."""
    request, genesis, composition, first, premises = _f9_bundle()
    assert first.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert premises.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    assert "a2_horizon_grouping_v1" not in premises.profile_id
    assert first.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert premises.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert premises.empty_coverages == ()
    assert shared_exact_subject_account_ready(premises, ()) is False
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    _assert_cut4_missing_semantics(composition)

    cited = {
        row.irrelevance_rule_id
        for row in premises.atom_dispositions
        if row.irrelevance_rule_id in _F9_RULE_IDS
    }
    assert cited == _F9_RULE_IDS
    assert all(
        row.irrelevance_rule_id not in _F9_RULE_IDS
        for row in first.atom_dispositions
    )
    assert all(
        row.irrelevance_rule_id != _DIGIT_LEAF_RULE_ID
        and row.irrelevance_rule_id != _COMMENCEMENT_LEMMA_RULE_ID
        for row in premises.atom_dispositions
    )

    label_atoms = _text_atoms(request, premises, "2 §")
    fired = []
    for atom in label_atoms:
        unit, parent = _parent_unit(request, atom)
        temporal, grouping = _pair(premises, atom.atom_id)
        parent_eid = None if parent is None else fpcp_module._unit_eid(parent)
        if (
            unit.local_name == "num"
            and parent is not None
            and parent.local_name == "section"
            and parent_eid == "sec_2"
        ):
            _assert_section_label(temporal, grouping)
            fired.append(atom.atom_id)
        else:
            assert temporal.irrelevance_rule_id != (
                FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
            )
    assert len(fired) == 1

    heading = _text_atoms(request, premises, "Voimaantulo")
    supported = []
    for atom in heading:
        _unit, parent = _parent_unit(request, atom)
        temporal, grouping = _pair(premises, atom.atom_id)
        parent_eid = None if parent is None else fpcp_module._unit_eid(parent)
        if parent_eid == "sec_2":
            _assert_heading_support(temporal, grouping)
            supported.append(atom.atom_id)
    assert len(supported) == 1

    nearest = []
    for atom in _text_atoms(request, premises, _COMM):
        unit, parent = _parent_unit(request, atom)
        if unit.local_name != "p" or parent is None:
            continue
        cursor = parent
        section = None
        for _step in range(8):
            if cursor is None:
                break
            if cursor.local_name == "section":
                section = cursor
                break
            parent_path, _idx = cursor.source_path.rsplit("/", 1)
            if parent_path == "":
                break
            cursor = _syntax_index(request, atom.revision_id).get(f"u:{parent_path}")
        if section is None or fpcp_module._unit_eid(section) != "sec_2":
            continue
        temporal, grouping = _pair(premises, atom.atom_id)
        nearest.append((atom, temporal, grouping))
    assert len(nearest) == 1
    _atom, temporal, grouping = nearest[0]
    assert temporal.disposition is (
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
    )
    assert temporal.irrelevance_rule_id is None
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE

    other = _produce(
        request, genesis, composition, profile_id="not-a-profile"
    )
    assert other.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert _check(request, genesis, composition, other) == ()
    assert all(
        row.irrelevance_rule_id not in _F9_RULE_IDS
        for row in other.atom_dispositions
    )

    forged = _forge_relation(
        first,
        fired[0],
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged
    )


def test_a2_f9_h1_non_label_shapes_do_not_fire() -> None:
    """H-F9-1 — p/heading text ``2 §`` and non-shapes on num stay off §5."""
    request, _genesis, _composition, _first, premises = _f9_bundle()
    for text in ("2 § Voimaantulo", "§ 2", "2 pykälä", "2\u00a0§", "\uff12 §"):
        atoms = _text_atoms(request, premises, text)
        assert len(atoms) == 1, text
        temporal, grouping = _pair(premises, atoms[0].atom_id)
        assert temporal.irrelevance_rule_id != (
            FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
        )
        assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        _unit, parent = _parent_unit(request, atoms[0])
        assert parent is not None and parent.local_name == "section"

    twos = _text_atoms(request, premises, "2 §")
    heading_or_p = []
    for atom in twos:
        unit, parent = _parent_unit(request, atom)
        if unit.local_name in {"heading", "p"}:
            temporal, grouping = _pair(premises, atom.atom_id)
            _assert_unknown(temporal, grouping)
            heading_or_p.append(unit.local_name)
    assert set(heading_or_p) == {"heading", "p"}


def test_a2_f9_h2_cue_on_num_stays_outside_profile() -> None:
    """H-F9-2 — a §4.2.2 cue on the num blocks §5 and marks grouping outside."""
    request, _genesis, _composition, _first, premises = _f9_bundle()
    atoms = _text_atoms(request, premises, _CUE_NUM)
    assert len(atoms) == 1
    temporal, grouping = _pair(premises, atoms[0].atom_id)
    assert temporal.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert temporal.irrelevance_rule_id is None
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    assert grouping.irrelevance_rule_id is None
    assert grouping.residual_id == _CUE_YHDESSA_KANSSA


def test_a2_f9_h7_h8_h16_unlisted_headings_stay_unknown() -> None:
    """H-F9-7/8/16 — token inequality, atom B, and no commencement stay unlisted."""
    request, _genesis, _composition, _first, premises = _f9_bundle()

    def _heading(section_eid: str, text: str):
        found = []
        for atom in _text_atoms(request, premises, text):
            unit, parent = _parent_unit(request, atom)
            if (
                unit.local_name == "heading"
                and parent is not None
                and fpcp_module._unit_eid(parent) == section_eid
            ):
                found.append(atom)
        assert len(found) == 1, (section_eid, text, len(found))
        return found[0]

    for section_eid, text in (
        ("sec_1", "Soveltamisala"),
        ("sec_3", "Voimaantulo ja siirtymäsäännökset"),
        ("sec_16", "Voimaantulo"),
    ):
        atom = _heading(section_eid, text)
        _assert_unknown(*_pair(premises, atom.atom_id))

    atom_b_heading = _heading("sec_6", _ATOM_B)
    temporal, grouping = _pair(premises, atom_b_heading.atom_id)
    assert temporal.disposition is AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    assert temporal.irrelevance_rule_id is None
    assert temporal.residual_id is None
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert grouping.irrelevance_rule_id is None


def test_a2_f9_h5_h6_residuals_survive_firing_rules() -> None:
    """H-F9-5/6 — strategy-plan and territorial residuals stay blocking."""
    request, _genesis, _composition, first, premises = _f9_bundle()
    assert {row.residual_id for row in first.named_residuals} == {
        row.residual_id for row in premises.named_residuals
    }
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in premises.named_residuals
    }
    assert RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5 in {
        row.residual_id for row in premises.named_residuals
    }
    for residual_id in (
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
        RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5,
    ):
        rows = [
            row
            for row in premises.named_residuals
            if row.residual_id == residual_id
        ]
        assert len(rows) == 1
        atom_id = rows[0].atom_id
        assert atom_id is not None
        temporal, grouping = _pair(premises, atom_id)
        assert temporal.residual_id == residual_id
        assert temporal.disposition is not (
            AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        )
        assert grouping.irrelevance_rule_id is None
        assert all(
            row.atom_id != atom_id
            for row in premises.atom_dispositions
            if row.irrelevance_rule_id in _F9_RULE_IDS
        )


def test_a2_f9_h9_heading_tail_stays_blocking() -> None:
    """H-F9-9 — element text may match §6; the operative tail does not."""
    request, _genesis, _composition, _first, premises = _f9_bundle()
    text_atoms = []
    for atom in _text_atoms(request, premises, "Voimaantulo"):
        unit, parent = _parent_unit(request, atom)
        if (
            unit.local_name == "heading"
            and parent is not None
            and fpcp_module._unit_eid(parent) == "sec_29"
        ):
            text_atoms.append(atom)
    assert len(text_atoms) == 1
    _assert_heading_support(*_pair(premises, text_atoms[0].atom_id))

    tails = _text_atoms(
        request,
        premises,
        "operative prose",
        channel=CoverageChannel.ELEMENT_TAIL,
    )
    assert len(tails) == 1
    temporal, grouping = _pair(premises, tails[0].atom_id)
    _assert_unknown(temporal, grouping)
    assert premises.empty_coverages == ()


def test_a2_f9_h10_attributes_block_both_rules() -> None:
    """H-F9-10 — an eId attribute fails the §4 attribute conjunct."""
    request, _genesis, _composition, _first, premises = _f9_bundle()
    found = {"num": [], "heading": []}
    for atom in premises.coverage_atoms:
        if atom.channel is not CoverageChannel.ELEMENT_TEXT:
            continue
        if atom.section_eid != "sec_25":
            continue
        unit, parent = _parent_unit(request, atom)
        if parent is None or fpcp_module._unit_eid(parent) != "sec_25":
            continue
        if unit.local_name in found and unit.attributes:
            found[unit.local_name].append(atom)
    assert len(found["num"]) == 1
    assert len(found["heading"]) == 1
    _assert_unknown(*_pair(premises, found["num"][0].atom_id))
    _assert_unknown(*_pair(premises, found["heading"][0].atom_id))


def test_a2_f9_h14_h17_parent_role_fails_closed() -> None:
    """H-F9-14/17 — non-section parents and the quoted full eId do not fire."""
    request, _genesis, _composition, _first, premises = _f9_bundle()
    nested = {"content": 0, "block": 0, "quoted": 0}
    for atom in _text_atoms(request, premises, "2 §"):
        unit, parent = _parent_unit(request, atom)
        if unit.local_name != "num" or parent is None:
            continue
        parent_eid = fpcp_module._unit_eid(parent)
        temporal, grouping = _pair(premises, atom.atom_id)
        if parent.local_name == "content":
            _assert_unknown(temporal, grouping)
            nested["content"] += 1
        elif parent.local_name == "block":
            _assert_unknown(temporal, grouping)
            nested["block"] += 1
        elif parent_eid == "sec_2__qstr_1__sec_1":
            assert atom.section_eid == "sec_2"
            _assert_unknown(temporal, grouping)
            nested["quoted"] += 1
    assert nested == {"content": 1, "block": 1, "quoted": 1}

    quoted_headings = []
    for atom in _text_atoms(request, premises, "Voimaantulo"):
        unit, parent = _parent_unit(request, atom)
        if (
            unit.local_name == "heading"
            and parent is not None
            and fpcp_module._unit_eid(parent) == "sec_2__qstr_1__sec_1"
        ):
            quoted_headings.append(atom)
    assert len(quoted_headings) == 1
    assert quoted_headings[0].section_eid == "sec_2"
    _assert_unknown(*_pair(premises, quoted_headings[0].atom_id))

    outer = []
    for atom in _text_atoms(request, premises, "30 §"):
        unit, parent = _parent_unit(request, atom)
        if (
            unit.local_name == "num"
            and parent is not None
            and fpcp_module._unit_eid(parent) == "sec_30"
        ):
            outer.append(atom)
    assert len(outer) == 1
    _assert_section_label(*_pair(premises, outer[0].atom_id))


def test_a2_f9_s2_lettered_section_label() -> None:
    """S2 ``15 a §`` is the other half of SectionLabelLeafShape_A2."""
    request, _genesis, _composition, _first, premises = _f9_bundle()
    atoms = _text_atoms(request, premises, "15 a §")
    assert len(atoms) == 1
    unit, parent = _parent_unit(request, atoms[0])
    assert unit.local_name == "num"
    assert parent is not None and fpcp_module._unit_eid(parent) == "sec_15"
    _assert_section_label(*_pair(premises, atoms[0].atom_id))
    headings = [
        atom
        for atom in _text_atoms(request, premises, "Muu")
        if _parent_unit(request, atom)[0].local_name == "heading"
        and fpcp_module._unit_eid(_parent_unit(request, atom)[1]) == "sec_15"
    ]
    assert len(headings) == 1
    _assert_unknown(*_pair(premises, headings[0].atom_id))


def test_a2_f9_h18_neighbor_cue_empty_qualifier_and_heading_occurrence() -> None:
    """H-F9-18 — neighbor, cue, empty channel, jo, and heading-as-occurrence."""
    request, _genesis, _composition, _first, premises = _f9_bundle()

    def _heading(section_eid: str, text: str):
        found = []
        for atom in _text_atoms(request, premises, text):
            unit, parent = _parent_unit(request, atom)
            if (
                unit.local_name == "heading"
                and parent is not None
                and fpcp_module._unit_eid(parent) == section_eid
            ):
                found.append(atom)
        assert len(found) == 1, (section_eid, text)
        return found[0]

    def _paragraph(section_eid: str, text: str):
        found = []
        for atom in _text_atoms(request, premises, text):
            unit, parent = _parent_unit(request, atom)
            if unit.local_name != "p" or parent is None:
                continue
            cursor = parent
            section = None
            for _step in range(8):
                if cursor is None:
                    break
                if cursor.local_name == "section":
                    section = cursor
                    break
                parent_path, _idx = cursor.source_path.rsplit("/", 1)
                if parent_path == "":
                    break
                cursor = _syntax_index(request, atom.revision_id).get(
                    f"u:{parent_path}"
                )
            if section is not None and fpcp_module._unit_eid(section) == section_eid:
                found.append(atom)
        assert len(found) == 1, (section_eid, text, len(found))
        return found[0]

    for section_eid in ("sec_9", "sec_10", "sec_11"):
        _assert_unknown(*_pair(premises, _heading(section_eid, "Voimaantulo").atom_id))

    scope_p = _paragraph("sec_9", _ORD)
    scope_temporal, scope_grouping = _pair(premises, scope_p.atom_id)
    assert scope_temporal.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert scope_temporal.irrelevance_rule_id is None
    assert scope_grouping.irrelevance_rule_id != (
        FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1
    )
    comm_p = _paragraph("sec_9", _COMM)
    comm_temporal, _comm_grouping = _pair(premises, comm_p.atom_id)
    assert comm_temporal.disposition is (
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
    )

    later = _paragraph("sec_10", _LATER)
    later_temporal, _later_grouping = _pair(premises, later.atom_id)
    assert later_temporal.irrelevance_rule_id is None
    assert later_temporal.disposition is not (
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    )

    jo = _paragraph("sec_11", _JO)
    jo_temporal, _jo_grouping = _pair(premises, jo.atom_id)
    assert jo_temporal.irrelevance_rule_id not in _F9_RULE_IDS
    jo_occs = [
        occ
        for occ in premises.temporal_occurrences
        if occ.syntax_witness.coverage_atom_id == jo.atom_id
    ]
    assert len(jo_occs) == 1
    assert jo_occs[0].payload.temporal_qualifier == "jo"
    assert jo_occs[0].expression_kind.value == "member_local_fixed_date_commencement"

    cue_heading = _heading("sec_12", _CUE_HEADING)
    cue_temporal, cue_grouping = _pair(premises, cue_heading.atom_id)
    assert cue_temporal.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert cue_temporal.irrelevance_rule_id is None
    assert cue_grouping.disposition is AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    assert cue_grouping.residual_id == _CUE_YHDESSA_KANSSA
    cue_neighbor = _paragraph("sec_12", _ORD)
    neighbor_temporal, _neighbor_grouping = _pair(premises, cue_neighbor.atom_id)
    assert neighbor_temporal.disposition is (
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    )

    empty_heading = _heading("sec_33", "   ")
    empty_temporal, empty_grouping = _pair(premises, empty_heading.atom_id)
    assert empty_temporal.disposition is (
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    )
    assert empty_temporal.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1
    assert empty_grouping.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1
    assert empty_temporal.irrelevance_rule_id not in _F9_RULE_IDS

    carried = _heading("sec_32", _COMM)
    carried_temporal, carried_grouping = _pair(premises, carried.atom_id)
    assert carried_temporal.disposition is (
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
    )
    assert carried_temporal.irrelevance_rule_id is None
    assert carried_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert carried_grouping.irrelevance_rule_id is None
    assert all(
        row.irrelevance_rule_id != _COMMENCEMENT_LEMMA_RULE_ID
        for row in premises.atom_dispositions
    )
    carried_neighbor = _paragraph("sec_32", _ORD)
    neighbor_row, _neighbor_grouping = _pair(premises, carried_neighbor.atom_id)
    assert neighbor_row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE


def test_a2_f9_h15_wrong_revision_binding_does_not_select() -> None:
    """H-F9-15 — the same unit_id on another revision_id does not fire §5."""
    from lawvm.finland.enactment_genesis.request import (
        FinlandRevisionSyntaxBinding,
        revision_syntax_binding_root_for,
    )
    from lawvm.finland.exact_source_topology.syntax import (
        admit_finland_frozen_source_syntax,
    )
    from lawvm.finland.source_model import content_digest_witness

    request, genesis, composition, _first, _premises = _f9_bundle()
    original = request.revision_syntax_bindings[0]
    payload = _f9_payload()
    foreign_payload = payload.replace(b"<num>EI</num>", b"<num>2 \xc2\xa7</num>", 1)
    assert foreign_payload != payload
    assert foreign_payload.count(b"<num>2 \xc2\xa7</num>") == (
        payload.count(b"<num>2 \xc2\xa7</num>") + 1
    )
    admission = admit_finland_frozen_source_syntax(
        foreign_payload,
        parser_freeze_policy_id=original.parser_freeze_policy_id,
    )
    assert admission.syntax is not None
    foreign_revision = "rev:f9-hostile-15"
    digest = content_digest_witness(foreign_payload).digest
    foreign = FinlandRevisionSyntaxBinding(
        revision_id=foreign_revision,
        owned_bytes_digest=digest,
        parser_freeze_policy_id=original.parser_freeze_policy_id,
        admission=admission,
        syntax=admission.syntax,
        binding_root=revision_syntax_binding_root_for(
            revision_id=foreign_revision,
            owned_bytes_digest=digest,
            parser_freeze_policy_id=original.parser_freeze_policy_id,
            admission_root=admission.admission_root,
            syntax_root=admission.syntax.syntax_root,
        ),
    )
    hostile_request = replace(
        request,
        revision_syntax_bindings=request.revision_syntax_bindings + (foreign,),
    )
    account = _produce(
        hostile_request,
        genesis,
        composition,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    )
    assert _check(hostile_request, genesis, composition, account) == ()
    own = [
        atom
        for atom in account.coverage_atoms
        if atom.revision_id == original.revision_id
        and atom.channel is CoverageChannel.ELEMENT_TEXT
        and _atom_text(hostile_request, atom) == "EI"
    ]
    assert len(own) == 1
    own_temporal, own_grouping = _pair(account, own[0].atom_id)
    assert own_temporal.irrelevance_rule_id != (
        FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
    )
    assert own_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    foreign_atoms = [
        atom
        for atom in account.coverage_atoms
        if atom.revision_id == foreign_revision
        and atom.unit_id == own[0].unit_id
        and atom.channel is CoverageChannel.ELEMENT_TEXT
    ]
    assert len(foreign_atoms) == 1
    assert _atom_text(hostile_request, foreign_atoms[0]) == "2 §"
    _assert_section_label(*_pair(account, foreign_atoms[0].atom_id))


def test_a2_f9_h3_h12_unlanded_cue_or_heading_table_refuses_citation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H-F9-3/12 — unequal vocabulary or heading table puts the rules outside."""
    request, genesis, composition, _first, _premises = _f9_bundle()
    num_id = _text_atoms(request, _premises, "2 §")
    sec2_num = next(
        atom
        for atom in num_id
        if _parent_unit(request, atom)[0].local_name == "num"
        and fpcp_module._unit_eid(_parent_unit(request, atom)[1]) == "sec_2"
    )
    heading = next(
        atom
        for atom in _text_atoms(request, _premises, "Voimaantulo")
        if fpcp_module._unit_eid(_parent_unit(request, atom)[1]) == "sec_2"
    )

    monkeypatch.setattr(fpcp_module, "_CUE_VOCABULARY_A2", ())
    quiet = _produce(
        request,
        genesis,
        composition,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    )
    assert _check(request, genesis, composition, quiet) == ()
    temporal, _grouping = _pair(quiet, sec2_num.atom_id)
    assert temporal.irrelevance_rule_id is None
    forged = _forge_relation(
        quiet,
        sec2_num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged
    )
    monkeypatch.undo()

    monkeypatch.setattr(
        fpcp_module,
        "_CUE_VOCABULARY_A2",
        fpcp_module._CUE_VOCABULARY_A2 + (("fpcp_cue_extra_v1", "atomic_coactivation_group"),),
    )
    extra = _produce(
        request,
        genesis,
        composition,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    )
    extra_temporal, _extra_grouping = _pair(extra, sec2_num.atom_id)
    assert extra_temporal.irrelevance_rule_id is None
    forged_extra = _forge_relation(
        extra,
        heading.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged_extra
    )
    monkeypatch.undo()

    for table in ((), ("Voimaantulo", "Siirtymäsäännös")):
        monkeypatch.setattr(fpcp_module, "_HEADING_TITLE_TOKEN_TABLE_A2", table)
        retitled = _produce(
            request,
            genesis,
            composition,
            profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
        )
        assert _check(request, genesis, composition, retitled) == ()
        label_temporal, _label_grouping = _pair(retitled, sec2_num.atom_id)
        assert label_temporal.irrelevance_rule_id == (
            FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
        )
        heading_temporal, heading_grouping = _pair(retitled, heading.atom_id)
        assert heading_temporal.irrelevance_rule_id is None
        assert heading_grouping.irrelevance_rule_id is None
        forged_heading = _forge_relation(
            retitled,
            heading.atom_id,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged_heading
        )
        monkeypatch.undo()


def test_a2_f9_h4_cross_relation_copy_refused() -> None:
    """H-F9-4 — a grouping conclusion does not authorize the temporal row."""
    request, genesis, composition, _first, premises = _f9_bundle()
    heading = next(
        atom
        for atom in _text_atoms(request, premises, "Voimaantulo")
        if fpcp_module._unit_eid(_parent_unit(request, atom)[1]) == "sec_2"
    )
    copied_temporal = _forge_relation(
        premises,
        heading.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, copied_temporal
    )
    num = next(
        atom
        for atom in _text_atoms(request, premises, "2 §")
        if _parent_unit(request, atom)[0].local_name == "num"
        and fpcp_module._unit_eid(_parent_unit(request, atom)[1]) == "sec_2"
    )
    copied_grouping = _forge_relation(
        premises,
        num.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, copied_grouping
    )


def test_a2_f9_h13_digit_leaf_and_commencement_lemma_refused() -> None:
    """H-F9-13 — digit-leaf stays unadopted; lemma is not an F9 premise."""
    from pathlib import Path

    request, genesis, composition, _first, premises = _f9_bundle()
    root = Path(__file__).resolve().parents[1] / "src" / "lawvm"
    digit_offenders = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if _DIGIT_LEAF_RULE_ID in path.read_text(encoding="utf-8")
    ]
    assert digit_offenders == []
    lemma_paths = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if _COMMENCEMENT_LEMMA_RULE_ID in path.read_text(encoding="utf-8")
    ]
    # Span-disposition successor owns the lemma constant; F9 still refuses it.
    assert lemma_paths == [
        "finland/enactment_genesis/fragment_programme_claims.py"
    ]
    assert "_section_eid_from_unit_eid" not in (
        fpcp_module._full_section_role.__code__.co_names
    )
    num = next(
        atom
        for atom in _text_atoms(request, premises, "2 §")
        if _parent_unit(request, atom)[0].local_name == "num"
        and fpcp_module._unit_eid(_parent_unit(request, atom)[1]) == "sec_2"
    )
    forged_digit = _forge_relation(
        premises,
        num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_DIGIT_LEAF_RULE_ID,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged_digit
    )
    forged_lemma = _forge_relation(
        premises,
        num.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_COMMENCEMENT_LEMMA_RULE_ID,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged_lemma
    )
    # Span successor adds RELATION_SPAN_ACCOUNTED; old profiles keep five kinds.
    assert set(AtomDispositionKind) - {
        AtomDispositionKind.RELATION_SPAN_ACCOUNTED
    } == {
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS,
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        AtomDispositionKind.RESIDUAL_UNCONSUMED,
        AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE,
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
    }


def test_a2_f9_compute_and_composition_stay_on_first() -> None:
    """Composition and compute do not opt into the premises profile."""
    request, genesis, composition, first, _premises = _f9_bundle()
    assert composition.fpcp is not None
    assert composition.fpcp.account.profile_id == (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    )
    assert composition.fpcp.check_violations == ()
    computed = compute_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert computed.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert computed.check_violations == ()
    assert computed.account.account_root == first.account_root


def test_a2_f9_native_residuals_and_helpers_stay_blocking() -> None:
    """Atom B, the strategy-plan residual, and SopS territorial H5 stay blocking."""
    expectations = (
        ("2023/127", RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1),
        ("2024/716", RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5),
    )
    for work_id, residual_id in expectations:
        request, genesis, composition = _native_bundle(work_id)
        assert composition.fpcp is not None
        first = composition.fpcp.account
        premises = _produce(
            request,
            genesis,
            composition,
            profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
        )
        assert _check(request, genesis, composition, premises) == ()
        assert premises.outcome is FragmentProgrammeClaimOutcome.WITHHELD
        assert premises.profile_id == (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
        )
        assert {row.residual_id for row in premises.named_residuals} == {
            row.residual_id for row in first.named_residuals
        }
        assert residual_id in {row.residual_id for row in premises.named_residuals}
        residual_atoms = {
            row.atom_id
            for row in premises.named_residuals
            if row.residual_id == residual_id
        }
        assert residual_atoms
        for atom_id in residual_atoms:
            temporal, _grouping = _pair(premises, atom_id)
            assert temporal.residual_id == residual_id
            assert temporal.disposition is not (
                AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
            )
        assert shared_exact_subject_account_ready(premises, ()) is False
        _assert_helpers_literal_false(request, genesis, composition.cut2)
        _assert_cut4_missing_semantics(composition)

        dropped = replace(premises, named_residuals=())
        assert FpcpCheckViolation.RESIDUAL_DROPPED in _check(
            request, genesis, composition, dropped
        )
        victim = next(iter(residual_atoms))
        forged = _forge_relation(
            premises,
            victim,
            TEMPORAL_APPLICABILITY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


# ---------------------------------------------------------------------------
# A2-J2 grouping section-label profile. Opt-in. Not /first. Not F9.
# Checker recomputes the grouping row. Digit-leaf stays unadopted.
# ---------------------------------------------------------------------------

_J2_PROFILE = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
_J2_RULE = FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1
_J2_GALLERY: tuple | None = None
_J2_LEAF_BUNDLE: tuple | None = None


def _assert_j2_grouping_label(temporal, grouping) -> None:
    assert temporal.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert temporal.irrelevance_rule_id is None
    assert temporal.residual_id is None
    assert temporal.consumed_span_start is None
    assert temporal.consumed_span_end is None
    assert grouping.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert grouping.irrelevance_rule_id == _J2_RULE
    assert grouping.residual_id is None
    assert grouping.consumed_span_start is None
    assert grouping.consumed_span_end is None


def _enclosing_section_eid(request, atom, parent):
    """Test locator. The J2 rule does not walk ancestors."""
    cursor = parent
    index = _syntax_index(request, atom.revision_id)
    for _step in range(8):
        if cursor is None:
            return None
        if cursor.local_name == "section":
            return fpcp_module._unit_eid(cursor)
        if "/" not in cursor.source_path:
            return None
        parent_path, _idx = cursor.source_path.rsplit("/", 1)
        if parent_path == "":
            return None
        cursor = index.get(f"u:{parent_path}")
    return None


def _section_local_atoms(request, account, section_eid: str, text: str, local_name: str):
    found = []
    for atom in _text_atoms(request, account, text):
        unit, parent = _parent_unit(request, atom)
        if unit.local_name != local_name or parent is None:
            continue
        if _enclosing_section_eid(request, atom, parent) == section_eid:
            found.append((atom, unit, parent))
    return found


def _one_section_local(request, account, section_eid: str, text: str, local_name: str):
    found = _section_local_atoms(request, account, section_eid, text, local_name)
    assert len(found) == 1, (section_eid, text, local_name, len(found))
    return found[0]


def _j2_gallery():
    """F9 gallery request, produced under the J2 profile and checker-clean."""
    global _J2_GALLERY
    if _J2_GALLERY is not None:
        return _J2_GALLERY
    request, genesis, composition, first, premises = _f9_bundle()
    account = _produce(
        request,
        genesis,
        composition,
        profile_id=_J2_PROFILE,
    )
    assert _check(request, genesis, composition, account) == ()
    _J2_GALLERY = (request, genesis, composition, first, premises, account)
    return _J2_GALLERY


def _j2_leaf_payload() -> bytes:
    from tests.test_fi_enactment_genesis import _akn_act

    sections = [
        _section_xml("2", "Voimaantulo", (_COMM,)),
        _section_xml("41", "Otsikko", (_PROSE,), num="6 § Heading"),
        (
            '<section eId="sec_42">'
            '<num xmlns="urn:foreign">2 §</num>'
            "<heading>Otsikko</heading>"
            '<subsection eId="sec_42__subsec_1">'
            f"<content><p>{_PROSE}</p></content>"
            "</subsection></section>"
        ),
        (
            '<section eId="sec_43">'
            "<num>2 §<remark></remark></num>"
            "<heading>Otsikko</heading>"
            '<subsection eId="sec_43__subsec_1">'
            f"<content><p>{_PROSE}</p></content>"
            "</subsection></section>"
        ),
    ]
    return _akn_act(
        '<hcontainer name="statuteProvisionsWrapper">'
        + "".join(sections)
        + "</hcontainer>"
    )


def _j2_leaf_bundle():
    """Small act for shape, namespace, and child hostiles. Checker-clean."""
    global _J2_LEAF_BUNDLE
    if _J2_LEAF_BUNDLE is not None:
        return _J2_LEAF_BUNDLE
    from lawvm.finland.enactment_genesis import (
        FragmentElaborationOutcome,
        check_finland_body_fragment_composition,
        check_finland_enactment_genesis,
        compute_finland_body_fragment_composition,
        compute_finland_enactment_genesis,
    )
    from tests.test_fi_enactment_genesis import (
        _closed_bss,
        _genesis_request,
        _matching_predecessors,
    )

    payload = _j2_leaf_payload()
    bss, raw, revision_id = _closed_bss(
        payload=payload, revision_id="rev:j2-leaves"
    )
    draft = compute_finland_enactment_genesis(
        _genesis_request(bss, raw, revision_id)
    )
    request = _genesis_request(
        bss,
        raw,
        revision_id,
        predecessor_observations=_matching_predecessors(draft.account.members),
    )
    genesis = compute_finland_enactment_genesis(request)
    assert check_finland_enactment_genesis(request, genesis) == ()
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis
    )
    assert composition.cut2.outcome is FragmentElaborationOutcome.PRODUCED
    assert composition.cut2.account.ordered_contribution_keys
    assert check_finland_body_fragment_composition(request, composition) == ()
    account = _produce(request, genesis, composition, profile_id=_J2_PROFILE)
    assert _check(request, genesis, composition, account) == ()
    _J2_LEAF_BUNDLE = (request, genesis, composition, account)
    return _J2_LEAF_BUNDLE


def _j2_overlay_names() -> tuple[str, ...]:
    names: list[str] = []
    for fn in (
        fpcp_module._grouping_section_label_observation,
        fpcp_module._grouping_section_label_authorizes,
        fpcp_module._j2_relation_rows,
        fpcp_module._apply_j2_grouping_section_label,
    ):
        names.extend(fn.__code__.co_names)
    return tuple(names)


def test_a2_j2_discriminating_subject_and_profiles_stay_distinct() -> None:
    """``<num>2 §</num>`` seals grouping only. F9, /first, and compute stay put."""
    request, genesis, composition, first, premises, account = _j2_gallery()
    assert account.profile_id == _J2_PROFILE
    assert account.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert account.profile_id != (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    )
    assert "a2_horizon_grouping_v1" not in account.profile_id
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert account.empty_coverages == ()
    assert account.grouping.disposition is GroupingArmDisposition.WITHHELD_RESIDUAL
    assert account.grouping.empty_coverage is None
    assert shared_exact_subject_account_ready(account, ()) is False
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    _assert_cut4_missing_semantics(composition)
    assert fpcp_module._F9_PREMISE_RULE_IDS == frozenset(
        {
            FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
            FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
            FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
        }
    )
    assert _J2_RULE not in fpcp_module._F9_PREMISE_RULE_IDS
    assert "_apply_j2_grouping_section_label" not in (
        fpcp_module._apply_f9_premises.__code__.co_names
    )
    assert "_apply_f9_premises" not in _j2_overlay_names()
    assert "_f9_relation_rows" not in _j2_overlay_names()
    assert "_section_label_observation" not in _j2_overlay_names()
    assert "_label_authorizes" not in _j2_overlay_names()

    cited = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _J2_RULE
    ]
    assert cited
    assert all(
        row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
        and row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        and row.residual_id is None
        and row.consumed_span_start is None
        and row.consumed_span_end is None
        for row in cited
    )
    assert all(
        row.irrelevance_rule_id not in _F9_RULE_IDS
        and row.irrelevance_rule_id != _DIGIT_LEAF_RULE_ID
        for row in account.atom_dispositions
    )
    assert all(
        row.irrelevance_rule_id != _J2_RULE for row in first.atom_dispositions
    )

    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    temporal, grouping = _pair(account, num.atom_id)
    _assert_j2_grouping_label(temporal, grouping)
    assert grouping.witness_root == atom_disposition_witness_root_for(
        atom_id=num.atom_id,
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=_J2_RULE,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
    )
    obs = fpcp_module._grouping_section_label_observation(
        request,
        num,
        _atom_text(request, num),
        account.temporal_occurrences,
        {},
    )
    assert obs is not None
    assert obs.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
    assert obs.rule_id == _J2_RULE
    assert obs.section_role == "section_num_label"
    assert obs.support_occurrence_id == ""
    assert obs.result is fpcp_module.FpcpLeafPremiseResult.MATCH
    assert fpcp_module._label_authorizes(obs) is False
    assert fpcp_module._grouping_section_label_authorizes(obs, num) is True

    heading, _h_unit, _h_parent = _one_section_local(
        request, account, "sec_2", "Voimaantulo", "heading"
    )
    _assert_unknown(*_pair(account, heading.atom_id))
    comm, _c_unit, _c_parent = _one_section_local(
        request, account, "sec_2", _COMM, "p"
    )
    comm_temporal, comm_grouping = _pair(account, comm.atom_id)
    assert comm_temporal.disposition is (
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
    )
    assert comm_temporal.irrelevance_rule_id is None
    assert comm_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert comm_grouping.irrelevance_rule_id is None

    letter, _l_unit, _l_parent = _one_section_local(
        request, account, "sec_15", "15 a §", "num"
    )
    _assert_j2_grouping_label(*_pair(account, letter.atom_id))

    empty, _e_unit, _e_parent = _one_section_local(
        request, account, "sec_33", "   ", "heading"
    )
    empty_temporal, empty_grouping = _pair(account, empty.atom_id)
    assert empty_temporal.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1
    assert empty_grouping.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1

    f9_temporal, f9_grouping = _pair(premises, num.atom_id)
    _assert_section_label(f9_temporal, f9_grouping)
    assert f9_grouping.irrelevance_rule_id is None

    other = _produce(request, genesis, composition, profile_id="not-a-profile")
    assert other.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert _check(request, genesis, composition, other) == ()
    assert all(row.irrelevance_rule_id != _J2_RULE for row in other.atom_dispositions)

    computed = compute_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert computed.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert computed.check_violations == ()

    horizon = replace(
        account,
        profile_id="fi_fragment_programme_claim_population_v1/a2_horizon_grouping_v1",
    )
    assert FpcpCheckViolation.PROFILE_MISMATCH in _check(
        request, genesis, composition, horizon
    )
    for rule_id, relation_id in (
        (FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1, TEMPORAL_APPLICABILITY_POPULATION),
        (FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1, TEMPORAL_APPLICABILITY_POPULATION),
        (
            FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ),
    ):
        forged = _forge_relation(
            account,
            num.atom_id,
            relation_id,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=rule_id,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_j2_h1_cross_relation_copy_refused() -> None:
    """H-J2-1 — a temporal seal is not the grouping seal, and the reverse."""
    request, genesis, composition, _first, _premises, account = _j2_gallery()
    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    temporal, grouping = _pair(account, num.atom_id)
    _assert_j2_grouping_label(temporal, grouping)
    copied_grouping = _forge_relation(
        account,
        num.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, copied_grouping
    )
    copied_temporal = _forge_relation(
        account,
        num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, copied_temporal
    )
    temporal_seal = _forge_relation(
        account,
        num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, temporal_seal
    )


def test_a2_j2_h2_digit_leaf_refused() -> None:
    """H-J2-2 — digit-leaf is not a premise and is not a constant under src/."""
    from pathlib import Path

    request, genesis, composition, _first, _premises, account = _j2_gallery()
    root = Path(__file__).resolve().parents[1] / "src" / "lawvm"
    offenders = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if _DIGIT_LEAF_RULE_ID in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    for relation_id in (
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        TEMPORAL_APPLICABILITY_POPULATION,
    ):
        forged = _forge_relation(
            account,
            num.atom_id,
            relation_id,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=_DIGIT_LEAF_RULE_ID,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_j2_h3_ready_stays_false() -> None:
    """H-J2-3 — ready stays false while any grouping row is still unknown."""
    import inspect

    request, genesis, composition, first, _premises, account = _j2_gallery()
    num, _unit, _parent = _one_section_local(
        request, first, "sec_2", "2 §", "num"
    )
    _first_temporal, first_grouping = _pair(first, num.atom_id)
    assert first_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert shared_exact_subject_account_ready(first, ()) is False

    sealed, _s_unit, _s_parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    _assert_j2_grouping_label(*_pair(account, sealed.atom_id))
    heading, _h_unit, _h_parent = _one_section_local(
        request, account, "sec_2", "Voimaantulo", "heading"
    )
    _heading_temporal, heading_grouping = _pair(account, heading.atom_id)
    assert heading_grouping.disposition is (
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    )
    assert shared_exact_subject_account_ready(account, ()) is False
    predicate = inspect.getsource(shared_exact_subject_account_ready)
    assert "FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST" in predicate
    assert "FragmentProgrammeClaimOutcome.PRODUCED" in predicate
    assert "a2_j2_grouping_section_label_v1" not in predicate
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_a2_j2_h4_h5_residual_atom_stays_blocking() -> None:
    """H-J2-4/5 — atom B and the strategy-plan residual survive a firing neighbor."""
    request, genesis, composition, first, _premises, account = _j2_gallery()
    assert {row.residual_id for row in account.named_residuals} == {
        row.residual_id for row in first.named_residuals
    }
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in account.named_residuals
    }
    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    _assert_j2_grouping_label(*_pair(account, num.atom_id))
    rows = [
        row
        for row in account.named_residuals
        if row.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    ]
    assert len(rows) == 1
    assert rows[0].atom_id is not None
    assert rows[0].atom_id != num.atom_id
    temporal, grouping = _pair(account, rows[0].atom_id)
    assert temporal.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    assert temporal.disposition is not AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert grouping.irrelevance_rule_id != _J2_RULE
    dropped = replace(account, named_residuals=())
    assert FpcpCheckViolation.RESIDUAL_DROPPED in _check(
        request, genesis, composition, dropped
    )
    forged = _forge_relation(
        account,
        rows[0].atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged
    )

    native_request, native_genesis, native_composition = _native_bundle("2023/127")
    native_first = native_composition.fpcp.account
    native = _produce(
        native_request,
        native_genesis,
        native_composition,
        profile_id=_J2_PROFILE,
    )
    assert _check(native_request, native_genesis, native_composition, native) == ()
    assert native.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in native.named_residuals
    }
    assert {row.residual_id for row in native.named_residuals} == {
        row.residual_id for row in native_first.named_residuals
    }
    native_rows = [
        row
        for row in native.named_residuals
        if row.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    ]
    assert len(native_rows) == 1 and native_rows[0].atom_id is not None
    native_temporal, native_grouping = _pair(native, native_rows[0].atom_id)
    assert native_temporal.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    assert native_temporal.disposition is not (
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    )
    assert native_grouping.irrelevance_rule_id != _J2_RULE
    assert shared_exact_subject_account_ready(native, ()) is False
    _assert_helpers_literal_false(
        native_request, native_genesis, native_composition.cut2
    )


def test_a2_j2_h6_sops_h5_row_stays_unresolved() -> None:
    """H-J2-6 — SopS territorial H5 stays. This module has no H5 carrier."""
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/enactment_genesis/fragment_programme_claims.py"
    ).read_text(encoding="utf-8")
    assert "ReferencedInstrumentRow" not in source
    request, genesis, composition = _native_bundle("2024/716")
    first = composition.fpcp.account
    account = _produce(request, genesis, composition, profile_id=_J2_PROFILE)
    assert _check(request, genesis, composition, account) == ()
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert {row.residual_id for row in account.named_residuals} == {
        row.residual_id for row in first.named_residuals
    }
    rows = [
        row
        for row in account.named_residuals
        if row.residual_id == RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5
    ]
    assert len(rows) == 1 and rows[0].atom_id is not None
    temporal, grouping = _pair(account, rows[0].atom_id)
    assert temporal.residual_id == RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5
    assert temporal.disposition is not AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert grouping.irrelevance_rule_id != _J2_RULE
    fives = _section_local_atoms(request, account, "sec_5", "5 §", "num")
    if fives:
        five_temporal, five_grouping = _pair(account, fives[0][0].atom_id)
        assert five_temporal.residual_id != (
            RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5
        )
        assert rows[0].atom_id != fives[0][0].atom_id
        assert five_grouping.irrelevance_rule_id in {None, _J2_RULE}
    assert shared_exact_subject_account_ready(account, ()) is False
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_a2_j2_h7_false_leaves_do_not_fire() -> None:
    """H-J2-7 — ``2 §`` on p/heading, and non-shapes on num, stay unknown."""
    request, genesis, composition, _first, _premises, account = _j2_gallery()
    targets = []
    for local_name in ("p", "heading"):
        found = _section_local_atoms(request, account, "sec_4", "2 §", local_name)
        assert len(found) == 1
        targets.append(found[0][0])
    for text in ("2 § Voimaantulo", "§ 2", "2 pykälä"):
        found = []
        for atom in _text_atoms(request, account, text):
            unit, parent = _parent_unit(request, atom)
            if (
                unit.local_name == "num"
                and parent is not None
                and parent.local_name == "section"
            ):
                found.append(atom)
        assert len(found) == 1, text
        targets.append(found[0])
    for atom in targets:
        temporal, grouping = _pair(account, atom.atom_id)
        assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        assert grouping.irrelevance_rule_id is None
        assert temporal.irrelevance_rule_id != _J2_RULE
        forged = _forge_relation(
            account,
            atom.atom_id,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=_J2_RULE,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_j2_h8_cue_hit_stays_outside_profile() -> None:
    """H-J2-8 — a published cue on ``<num>`` blocks the rule."""
    request, genesis, composition, _first, _premises, account = _j2_gallery()
    found = [
        (atom, unit, parent)
        for atom in _text_atoms(request, account, _CUE_NUM)
        for unit, parent in (_parent_unit(request, atom),)
        if unit.local_name == "num"
        and parent is not None
        and parent.local_name == "section"
    ]
    assert len(found) == 1
    atom = found[0][0]
    temporal, grouping = _pair(account, atom.atom_id)
    assert temporal.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert temporal.irrelevance_rule_id is None
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    assert grouping.irrelevance_rule_id is None
    assert grouping.residual_id == _CUE_YHDESSA_KANSSA
    forged = _forge_relation(
        account,
        atom.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged
    )


def test_a2_j2_h9_unlanded_vocabulary_or_pattern_refuses_citation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """H-J2-9 — empty, extra, or drifted lines put the rule outside the set."""
    import re

    request, genesis, composition, _first, _premises, account = _j2_gallery()
    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )

    def _quiet_and_refuse() -> None:
        quiet = _produce(request, genesis, composition, profile_id=_J2_PROFILE)
        assert _check(request, genesis, composition, quiet) == ()
        _quiet_temporal, quiet_grouping = _pair(quiet, num.atom_id)
        assert quiet_grouping.irrelevance_rule_id is None
        assert quiet_grouping.disposition is (
            AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        )
        forged = _forge_relation(
            quiet,
            num.atom_id,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=_J2_RULE,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )

    monkeypatch.setattr(fpcp_module, "_CUE_VOCABULARY_A2", ())
    _quiet_and_refuse()
    monkeypatch.undo()

    monkeypatch.setattr(
        fpcp_module,
        "_CUE_VOCABULARY_A2",
        fpcp_module._CUE_VOCABULARY_A2
        + (("fpcp_cue_extra_v1", "atomic_coactivation_group"),),
    )
    _quiet_and_refuse()
    monkeypatch.undo()

    monkeypatch.setattr(
        fpcp_module,
        "_SECTION_LABEL_S1",
        re.compile(r"[1-9][0-9]{0,3} §.*"),
    )
    _quiet_and_refuse()
    monkeypatch.undo()

    monkeypatch.setattr(
        fpcp_module,
        "_SECTION_LABEL_S1",
        re.compile("[1-9][0-9]{0,3} \u00a7"),
    )
    held = _produce(request, genesis, composition, profile_id=_J2_PROFILE)
    assert _check(request, genesis, composition, held) == ()
    _assert_j2_grouping_label(*_pair(held, num.atom_id))


def test_a2_j2_h10_non_section_parent_does_not_fire() -> None:
    """H-J2-10 — content, block, and the quoted full eId stay unknown."""
    request, genesis, composition, _first, _premises, account = _j2_gallery()
    nested = {"content": 0, "block": 0, "quoted": 0}
    victims = []
    for atom in _text_atoms(request, account, "2 §"):
        unit, parent = _parent_unit(request, atom)
        if unit.local_name != "num" or parent is None:
            continue
        parent_eid = fpcp_module._unit_eid(parent)
        temporal, grouping = _pair(account, atom.atom_id)
        if parent.local_name == "content":
            _assert_unknown(temporal, grouping)
            nested["content"] += 1
            victims.append(atom)
        elif parent.local_name == "block":
            _assert_unknown(temporal, grouping)
            nested["block"] += 1
            victims.append(atom)
        elif parent_eid == "sec_2__qstr_1__sec_1":
            assert atom.section_eid == "sec_2"
            _assert_unknown(temporal, grouping)
            nested["quoted"] += 1
            victims.append(atom)
    assert nested == {"content": 1, "block": 1, "quoted": 1}
    kept, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    _assert_j2_grouping_label(*_pair(account, kept.atom_id))
    for atom in victims:
        forged = _forge_relation(
            account,
            atom.atom_id,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=_J2_RULE,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_j2_h11_wrong_revision_binding_does_not_select() -> None:
    """H-J2-11 — another revision's copy of the unit_id is not this atom."""
    from dataclasses import replace as dc_replace

    from lawvm.finland.enactment_genesis.request import (
        FinlandRevisionSyntaxBinding,
        revision_syntax_binding_root_for,
    )
    from lawvm.finland.exact_source_topology.syntax import (
        admit_finland_frozen_source_syntax,
    )
    from lawvm.finland.source_model import content_digest_witness

    request, genesis, composition, _first, _premises, _account = _j2_gallery()
    assert len(request.revision_syntax_bindings) == 1
    original = request.revision_syntax_bindings[0]
    payload = _f9_payload()
    foreign_payload = payload.replace(b"<num>EI</num>", b"<num>2 \xc2\xa7</num>", 1)
    assert foreign_payload != payload
    admission = admit_finland_frozen_source_syntax(
        foreign_payload,
        parser_freeze_policy_id=original.parser_freeze_policy_id,
    )
    assert admission.syntax is not None
    foreign_revision = "rev:j2-hostile-11"
    digest = content_digest_witness(foreign_payload).digest
    foreign = FinlandRevisionSyntaxBinding(
        revision_id=foreign_revision,
        owned_bytes_digest=digest,
        parser_freeze_policy_id=original.parser_freeze_policy_id,
        admission=admission,
        syntax=admission.syntax,
        binding_root=revision_syntax_binding_root_for(
            revision_id=foreign_revision,
            owned_bytes_digest=digest,
            parser_freeze_policy_id=original.parser_freeze_policy_id,
            admission_root=admission.admission_root,
            syntax_root=admission.syntax.syntax_root,
        ),
    )
    hostile_request = dc_replace(
        request,
        revision_syntax_bindings=request.revision_syntax_bindings + (foreign,),
    )
    account = _produce(
        hostile_request, genesis, composition, profile_id=_J2_PROFILE
    )
    assert _check(hostile_request, genesis, composition, account) == ()
    own = [
        atom
        for atom in account.coverage_atoms
        if atom.revision_id == original.revision_id
        and atom.channel is CoverageChannel.ELEMENT_TEXT
        and _atom_text(hostile_request, atom) == "EI"
    ]
    assert len(own) == 1
    _own_temporal, own_grouping = _pair(account, own[0].atom_id)
    assert own_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert own_grouping.irrelevance_rule_id is None
    foreign_atoms = [
        atom
        for atom in account.coverage_atoms
        if atom.revision_id == foreign_revision
        and atom.unit_id == own[0].unit_id
        and atom.channel is CoverageChannel.ELEMENT_TEXT
    ]
    assert len(foreign_atoms) == 1
    assert _atom_text(hostile_request, foreign_atoms[0]) == "2 §"
    _assert_j2_grouping_label(*_pair(account, foreign_atoms[0].atom_id))
    kept, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    assert kept.revision_id == original.revision_id
    _assert_j2_grouping_label(*_pair(account, kept.atom_id))

    duplicated = dc_replace(
        request,
        revision_syntax_bindings=request.revision_syntax_bindings * 2,
    )
    quiet = _produce(duplicated, genesis, composition, profile_id=_J2_PROFILE)
    assert all(row.irrelevance_rule_id != _J2_RULE for row in quiet.atom_dispositions)
    assert _check(duplicated, genesis, composition, quiet) == ()


def test_a2_j2_h12_attribute_child_or_namespace_does_not_fire() -> None:
    """H-J2-12 — an attribute, a child, or a non-AKN namespace fails item 3."""
    from lawvm.finland.exact_source_topology.population import AKN_NS

    request, genesis, composition, _first, _premises, account = _j2_gallery()
    attributed = _section_local_atoms(request, account, "sec_25", "2 §", "num")
    assert len(attributed) == 1
    atom, unit, _parent = attributed[0]
    assert unit.attributes
    _assert_unknown(*_pair(account, atom.atom_id))
    forged = _forge_relation(
        account,
        atom.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged
    )

    leaf_request, leaf_genesis, leaf_composition, leaf = _j2_leaf_bundle()
    control, control_unit, _control_parent = _one_section_local(
        leaf_request, leaf, "sec_2", "2 §", "num"
    )
    assert control_unit.namespace_uri == AKN_NS
    assert not control_unit.children and not control_unit.attributes
    _assert_j2_grouping_label(*_pair(leaf, control.atom_id))

    foreign, foreign_unit, _foreign_parent = _one_section_local(
        leaf_request, leaf, "sec_42", "2 §", "num"
    )
    assert foreign_unit.namespace_uri != AKN_NS
    _assert_unknown(*_pair(leaf, foreign.atom_id))
    child, child_unit, _child_parent = _one_section_local(
        leaf_request, leaf, "sec_43", "2 §", "num"
    )
    assert child_unit.children
    assert child_unit.namespace_uri == AKN_NS
    _assert_unknown(*_pair(leaf, child.atom_id))
    for victim in (foreign, child):
        forged_leaf = _forge_relation(
            leaf,
            victim.atom_id,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=_J2_RULE,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            leaf_request, leaf_genesis, leaf_composition, forged_leaf
        )


def test_a2_j2_h13_nbsp_and_fullwidth_do_not_fire() -> None:
    """H-J2-13 — NBSP and fullwidth digits are not S1."""
    request, genesis, composition, _first, _premises, account = _j2_gallery()
    for text in ("2\u00a0§", "\uff12 §"):
        atoms = _text_atoms(request, account, text)
        assert len(atoms) == 1, text
        temporal, grouping = _pair(account, atoms[0].atom_id)
        assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        assert grouping.irrelevance_rule_id is None
        assert temporal.irrelevance_rule_id != _J2_RULE
        forged = _forge_relation(
            account,
            atoms[0].atom_id,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=_J2_RULE,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_j2_h14_citation_on_first_and_f9_refused() -> None:
    """H-J2-14 — /first and the premises profile do not adopt this rule."""
    request, genesis, composition, first, premises, _account = _j2_gallery()
    num, _unit, _parent = _one_section_local(
        request, premises, "sec_2", "2 §", "num"
    )
    f9_temporal, f9_grouping = _pair(premises, num.atom_id)
    _assert_section_label(f9_temporal, f9_grouping)
    assert f9_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    first_temporal, first_grouping = _pair(first, num.atom_id)
    _assert_unknown(first_temporal, first_grouping)
    for host in (first, premises):
        forged = _forge_relation(
            host,
            num.atom_id,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=_J2_RULE,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_j2_h15_normalizer_is_not_the_shape_test() -> None:
    """H-J2-15 — ``6 § Heading`` is a normalizer token and not this rule."""
    from lawvm.finland.helpers import _normalize_source_section_num

    assert "_normalize_source_section_num" not in _j2_overlay_names()
    assert "_section_eid_from_unit_eid" not in _j2_overlay_names()
    token = _normalize_source_section_num("6 § Heading")
    assert isinstance(token, str) and token.strip()
    assert "Heading" not in token
    request, genesis, composition, account = _j2_leaf_bundle()
    atom, unit, parent = _one_section_local(
        request, account, "sec_41", "6 § Heading", "num"
    )
    assert unit.local_name == "num"
    assert parent.local_name == "section"
    _assert_unknown(*_pair(account, atom.atom_id))
    forged = _forge_relation(
        account,
        atom.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged
    )


def test_a2_j2_h16_empty_certificate_and_produced_refused() -> None:
    """H-J2-16 — empty grouping cert and PRODUCED stay refused."""
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        EmptyClaimEvidenceCoverage,
        FPCP_EMPTY_NA_EQUIVALENCE_V1,
        GroupingArm,
        empty_claim_coverage_root_for,
    )

    request, genesis, composition, _first, _premises, account = _j2_gallery()
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert any(
        row.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
        for row in account.atom_dispositions
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    _assert_cut4_missing_semantics(composition)

    forged_cov = EmptyClaimEvidenceCoverage(
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
        coverage_account_root=account.coverage_account_root,
        relevant_claim_count=0,
        blocking_unknown_count=0,
        coverage_root=empty_claim_coverage_root_for(
            relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
            empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
            coverage_account_root=account.coverage_account_root,
            relevant_claim_count=0,
            blocking_unknown_count=0,
        ),
    )
    forged_grouping = GroupingArm(
        disposition=GroupingArmDisposition.EVIDENCED_EMPTY_NA,
        edges=(),
        atomic_groups=(),
        empty_coverage=forged_cov,
        grouping_evidence_root=forged_cov.coverage_root,
    )
    forged_empty = _reseal_account_dispositions(
        replace(
            account,
            grouping=forged_grouping,
            empty_coverages=account.empty_coverages + (forged_cov,),
        ),
        account.atom_dispositions,
    )
    empty_violations = _check(request, genesis, composition, forged_empty)
    assert FpcpCheckViolation.EMPTY_COVERAGE_FORGED in empty_violations
    assert FpcpCheckViolation.GROUPING_DISPOSITION in empty_violations

    forged_produced = _reseal_account_dispositions(
        replace(account, outcome=FragmentProgrammeClaimOutcome.PRODUCED),
        account.atom_dispositions,
    )
    assert FpcpCheckViolation.OUTCOME_INCONSISTENT in _check(
        request, genesis, composition, forged_produced
    )

    native_request, native_genesis, native_composition = _native_bundle("2023/127")
    native = _produce(
        native_request,
        native_genesis,
        native_composition,
        profile_id=_J2_PROFILE,
    )
    assert native.outcome is not FragmentProgrammeClaimOutcome.PRODUCED
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in native.named_residuals
    }
    native_produced = _reseal_account_dispositions(
        replace(native, outcome=FragmentProgrammeClaimOutcome.PRODUCED),
        native.atom_dispositions,
    )
    assert FpcpCheckViolation.OUTCOME_INCONSISTENT in _check(
        native_request, native_genesis, native_composition, native_produced
    )
    _assert_helpers_literal_false(
        native_request, native_genesis, native_composition.cut2
    )


# ---------------------------------------------------------------------------
# A2 F9+J2 profile conjunction. Opt-in. Calls the two overlays in order.
# Does not edit either accepted profile. Digit-leaf stays unadopted.
# ---------------------------------------------------------------------------

_CONJ_PROFILE = (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION
)
_CONJ_GALLERY: tuple | None = None


def _conj_gallery():
    """F9 gallery under the conjunction profile. Checker-clean."""
    global _CONJ_GALLERY
    if _CONJ_GALLERY is not None:
        return _CONJ_GALLERY
    request, genesis, composition, first, premises, j2_account = _j2_gallery()
    account = _produce(request, genesis, composition, profile_id=_CONJ_PROFILE)
    assert _check(request, genesis, composition, account) == ()
    _CONJ_GALLERY = (
        request,
        genesis,
        composition,
        first,
        premises,
        j2_account,
        account,
    )
    return _CONJ_GALLERY


def _assert_no_f9_or_j2_seals(account) -> None:
    for row in account.atom_dispositions:
        assert row.irrelevance_rule_id not in _F9_RULE_IDS
        assert row.irrelevance_rule_id != _J2_RULE
        assert row.irrelevance_rule_id != _DIGIT_LEAF_RULE_ID
        assert row.irrelevance_rule_id != _COMMENCEMENT_LEMMA_RULE_ID


def _overlay_orders(request, baseline):
    """Normative caller versus reverse overlay order on one baseline."""
    atoms = baseline.coverage_atoms
    rows = baseline.atom_dispositions
    occurrences = baseline.temporal_occurrences
    normative = fpcp_module._apply_f9_then_j2_profile_conjunction(
        request,
        atoms,
        rows,
        occurrences,
    )
    reverse = fpcp_module._apply_f9_premises(
        request,
        atoms,
        fpcp_module._apply_j2_grouping_section_label(
            request,
            atoms,
            rows,
            occurrences,
        ),
        occurrences,
    )
    return normative, reverse


def test_a2_f9_j2_conjunction_subject_and_profiles_stay_distinct() -> None:
    """§7 terminals. Accepted profiles and /first stay on their own branches."""
    request, genesis, composition, first, premises, j2_account, account = (
        _conj_gallery()
    )
    assert account.profile_id == _CONJ_PROFILE
    assert account.profile_id != FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert account.profile_id != (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
    )
    assert account.profile_id != _J2_PROFILE
    assert "a2_horizon_grouping_v1" not in account.profile_id
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert account.empty_coverages == ()
    assert account.grouping.disposition is GroupingArmDisposition.WITHHELD_RESIDUAL
    assert account.grouping.empty_coverage is None
    assert shared_exact_subject_account_ready(account, ()) is False
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    _assert_cut4_missing_semantics(composition)
    assert _check(request, genesis, composition, premises) == ()
    assert _check(request, genesis, composition, j2_account) == ()
    assert _check(request, genesis, composition, first) == ()
    assert fpcp_module._F9_PREMISE_RULE_IDS == _F9_RULE_IDS
    assert _J2_RULE not in fpcp_module._F9_PREMISE_RULE_IDS
    for fn in (
        fpcp_module._apply_f9_premises,
        fpcp_module._f9_relation_rows,
        fpcp_module._apply_j2_grouping_section_label,
        fpcp_module._j2_relation_rows,
    ):
        assert "_apply_f9_then_j2_profile_conjunction" not in fn.__code__.co_names
    assert "_apply_j2_grouping_section_label" not in (
        fpcp_module._apply_f9_premises.__code__.co_names
    )
    assert "_apply_f9_premises" not in (
        fpcp_module._apply_j2_grouping_section_label.__code__.co_names
    )
    caller_names = fpcp_module._apply_f9_then_j2_profile_conjunction.__code__.co_names
    assert caller_names.index("_apply_f9_premises") < caller_names.index(
        "_apply_j2_grouping_section_label"
    )

    normative, _reverse = _overlay_orders(request, first)
    assert list(account.atom_dispositions) == normative

    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    temporal, grouping = _pair(account, num.atom_id)
    assert temporal.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert temporal.irrelevance_rule_id == FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
    assert temporal.residual_id is None
    assert grouping.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert grouping.irrelevance_rule_id == _J2_RULE
    assert grouping.residual_id is None
    assert temporal.witness_root == atom_disposition_witness_root_for(
        atom_id=num.atom_id,
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
    )
    assert grouping.witness_root == atom_disposition_witness_root_for(
        atom_id=num.atom_id,
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=_J2_RULE,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
    )
    assert _pair(account, num.atom_id)[0] == _pair(premises, num.atom_id)[0]
    assert _pair(account, num.atom_id)[1] == _pair(j2_account, num.atom_id)[1]
    _assert_section_label(*_pair(premises, num.atom_id))
    _assert_j2_grouping_label(*_pair(j2_account, num.atom_id))

    heading, _h_unit, _h_parent = _one_section_local(
        request, account, "sec_2", "Voimaantulo", "heading"
    )
    _assert_heading_support(*_pair(account, heading.atom_id))
    assert _pair(account, heading.atom_id) == _pair(premises, heading.atom_id)
    _assert_unknown(*_pair(j2_account, heading.atom_id))

    unsupported, _u_unit, _u_parent = _one_section_local(
        request, account, "sec_16", "Voimaantulo", "heading"
    )
    _assert_unknown(*_pair(account, unsupported.atom_id))

    comm, _c_unit, _c_parent = _one_section_local(
        request, account, "sec_2", _COMM, "p"
    )
    comm_temporal, comm_grouping = _pair(account, comm.atom_id)
    assert comm_temporal.disposition is (
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
    )
    assert comm_temporal.irrelevance_rule_id is None
    assert comm_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert comm_grouping.irrelevance_rule_id is None
    assert _pair(account, comm.atom_id) == _pair(premises, comm.atom_id)
    assert _pair(account, comm.atom_id) == _pair(j2_account, comm.atom_id)

    empty, _e_unit, _e_parent = _one_section_local(
        request, account, "sec_33", "   ", "heading"
    )
    empty_temporal, empty_grouping = _pair(account, empty.atom_id)
    assert empty_temporal.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1
    assert empty_grouping.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1

    invented_empty = _forge_relation(
        account,
        num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_EMPTY_CHANNEL_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, invented_empty
    )

    computed = compute_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    assert computed.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert computed.check_violations == ()
    _assert_no_f9_or_j2_seals(computed.account)


def test_a2_f9_j2_h1_alias_and_else_branch_refused() -> None:
    """H-CONJ-1 — prefix, suffix, substring, and containment are not this id."""
    import inspect

    request, genesis, composition, _first, premises, j2_account, account = (
        _conj_gallery()
    )
    prefix = (
        "fi_fragment_programme_claim_population_v1/a2_f9_j2_profile_conjunction"
    )
    suffix = "a2_f9_j2_profile_conjunction_v1"
    middle = "f9_j2_profile_conjunction"
    contained = "prefix-" + _CONJ_PROFILE + "-suffix"
    horizon = "fi_fragment_programme_claim_population_v1/a2_horizon_grouping_v1"
    assert _CONJ_PROFILE.startswith(prefix) and prefix != _CONJ_PROFILE
    assert _CONJ_PROFILE.endswith(suffix) and suffix != _CONJ_PROFILE
    assert middle in _CONJ_PROFILE and middle != _CONJ_PROFILE
    assert _CONJ_PROFILE in contained and contained != _CONJ_PROFILE
    for alias in (prefix, suffix, middle, contained, horizon, "not-a-profile"):
        stored = _produce(request, genesis, composition, profile_id=alias)
        assert stored.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
        assert _check(request, genesis, composition, stored) == ()
        _assert_no_f9_or_j2_seals(stored)
        claimed = replace(account, profile_id=alias)
        assert FpcpCheckViolation.PROFILE_MISMATCH in _check(
            request, genesis, composition, claimed
        )

    for src in (
        inspect.getsource(produce_fragment_programme_claims),
        inspect.getsource(check_fragment_programme_claims),
        inspect.getsource(fpcp_module._apply_f9_then_j2_profile_conjunction),
    ):
        assert ".startswith" not in src
        assert ".endswith" not in src
    produce_src = inspect.getsource(produce_fragment_programme_claims)
    assert " in profile_id" not in produce_src
    else_at = produce_src.index(
        "else:\n        active_profile = "
        "FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST"
    )
    else_body = produce_src[else_at:].split("\n\n", 1)[0]
    assert "A2_F9_J2_PROFILE_CONJUNCTION" not in else_body
    assert "FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST" in else_body
    check_src = inspect.getsource(check_fragment_programme_claims)
    assert " in account.profile_id" not in check_src

    assert all(
        row.irrelevance_rule_id != _J2_RULE for row in premises.atom_dispositions
    )
    assert all(
        row.irrelevance_rule_id not in _F9_RULE_IDS
        for row in j2_account.atom_dispositions
    )
    num, _unit, _parent = _one_section_local(
        request, premises, "sec_2", "2 §", "num"
    )
    forged_on_f9 = _forge_relation(
        premises,
        num.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged_on_f9
    )
    heading, _h_unit, _h_parent = _one_section_local(
        request, j2_account, "sec_2", "Voimaantulo", "heading"
    )
    forged_on_j2 = _forge_relation(
        j2_account,
        heading.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged_on_j2
    )


def test_a2_f9_j2_h2_cross_profile_citation_refused() -> None:
    """H-CONJ-2 — each accepted profile still refuses the other family's ids."""
    request, genesis, composition, _first, premises, j2_account, _account = (
        _conj_gallery()
    )
    num, _unit, _parent = _one_section_local(
        request, premises, "sec_2", "2 §", "num"
    )
    _temporal, grouping = _pair(premises, num.atom_id)
    assert grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert grouping.irrelevance_rule_id is None
    forged_j2 = _forge_relation(
        premises,
        num.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, forged_j2
    )

    heading, _h_unit, _h_parent = _one_section_local(
        request, j2_account, "sec_2", "Voimaantulo", "heading"
    )
    _assert_unknown(*_pair(j2_account, heading.atom_id))
    for rule_id, relation_id in (
        (FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1, TEMPORAL_APPLICABILITY_POPULATION),
        (FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1, TEMPORAL_APPLICABILITY_POPULATION),
        (
            FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ),
    ):
        forged = _forge_relation(
            j2_account,
            heading.atom_id,
            relation_id,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=rule_id,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_f9_j2_h3_cross_relation_copy_refused() -> None:
    """H-CONJ-3 — a seal stays on the relation its own rule already writes."""
    request, genesis, composition, _first, premises, j2_account, account = (
        _conj_gallery()
    )
    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    assert _pair(premises, num.atom_id)[1].disposition is (
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    )
    assert _pair(j2_account, num.atom_id)[0].disposition is (
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    )
    assert _pair(account, num.atom_id)[0] == _pair(premises, num.atom_id)[0]
    copied_grouping = _forge_relation(
        account,
        num.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, copied_grouping
    )
    copied_temporal = _forge_relation(
        account,
        num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_J2_RULE,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, copied_temporal
    )
    heading, _h_unit, _h_parent = _one_section_local(
        request, account, "sec_2", "Voimaantulo", "heading"
    )
    for rule_id, relation_id in (
        (
            FPCP_IRREL_GROUPING_HEADING_TITLE_TOKEN_V1,
            TEMPORAL_APPLICABILITY_POPULATION,
        ),
        (
            FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ),
    ):
        forged = _forge_relation(
            account,
            heading.atom_id,
            relation_id,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=rule_id,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )


def test_a2_f9_j2_h4_digit_leaf_refused() -> None:
    """H-CONJ-4 — digit-leaf is not a premise on this profile or the others."""
    from pathlib import Path

    request, genesis, composition, first, premises, j2_account, account = (
        _conj_gallery()
    )
    root = Path(__file__).resolve().parents[1] / "src" / "lawvm"
    offenders = [
        str(path.relative_to(root))
        for path in root.rglob("*.py")
        if _DIGIT_LEAF_RULE_ID in path.read_text(encoding="utf-8")
    ]
    assert offenders == []
    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    for host, atom_id in (
        (account, num.atom_id),
        (premises, num.atom_id),
        (j2_account, num.atom_id),
        (first, num.atom_id),
    ):
        for relation_id in (
            TEMPORAL_APPLICABILITY_POPULATION,
            GENESIS_GROUPING_DEPENDENCY_POPULATION,
        ):
            forged = _forge_relation(
                host,
                atom_id,
                relation_id,
                disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                rule_id=_DIGIT_LEAF_RULE_ID,
            )
            assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
                request, genesis, composition, forged
            )
    lemma = _forge_relation(
        account,
        num.atom_id,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_COMMENCEMENT_LEMMA_RULE_ID,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, lemma
    )


def test_a2_f9_j2_h5_ready_stays_false() -> None:
    """H-CONJ-5 — ready stays false while the commencement grouping row is unknown."""
    import inspect

    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        EmptyClaimEvidenceCoverage,
        FPCP_EMPTY_NA_EQUIVALENCE_V1,
        GroupingArm,
        empty_claim_coverage_root_for,
    )

    request, genesis, composition, _first, _premises, j2_account, account = (
        _conj_gallery()
    )
    comm, _unit, _parent = _one_section_local(
        request, account, "sec_2", _COMM, "p"
    )
    _comm_temporal, comm_grouping = _pair(account, comm.atom_id)
    assert comm_grouping.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    assert shared_exact_subject_account_ready(account, ()) is False
    heading, _h_unit, _h_parent = _one_section_local(
        request, j2_account, "sec_2", "Voimaantulo", "heading"
    )
    _heading_temporal, heading_grouping = _pair(j2_account, heading.atom_id)
    assert heading_grouping.disposition is (
        AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    )
    assert shared_exact_subject_account_ready(j2_account, ()) is False
    predicate = inspect.getsource(shared_exact_subject_account_ready)
    assert "FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST" in predicate
    assert "FragmentProgrammeClaimOutcome.PRODUCED" in predicate
    assert "a2_f9_j2_profile_conjunction_v1" not in predicate
    assert "A2_F9_J2_PROFILE_CONJUNCTION" not in predicate
    _assert_helpers_literal_false(request, genesis, composition.cut2)

    forged_cov = EmptyClaimEvidenceCoverage(
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
        coverage_account_root=account.coverage_account_root,
        relevant_claim_count=0,
        blocking_unknown_count=0,
        coverage_root=empty_claim_coverage_root_for(
            relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
            empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
            coverage_account_root=account.coverage_account_root,
            relevant_claim_count=0,
            blocking_unknown_count=0,
        ),
    )
    forged_grouping = GroupingArm(
        disposition=GroupingArmDisposition.EVIDENCED_EMPTY_NA,
        edges=(),
        atomic_groups=(),
        empty_coverage=forged_cov,
        grouping_evidence_root=forged_cov.coverage_root,
    )
    forged_empty = _reseal_account_dispositions(
        replace(
            account,
            grouping=forged_grouping,
            empty_coverages=account.empty_coverages + (forged_cov,),
        ),
        account.atom_dispositions,
    )
    empty_violations = _check(request, genesis, composition, forged_empty)
    assert FpcpCheckViolation.EMPTY_COVERAGE_FORGED in empty_violations
    assert FpcpCheckViolation.GROUPING_DISPOSITION in empty_violations
    forged_produced = _reseal_account_dispositions(
        replace(account, outcome=FragmentProgrammeClaimOutcome.PRODUCED),
        account.atom_dispositions,
    )
    assert FpcpCheckViolation.OUTCOME_INCONSISTENT in _check(
        request, genesis, composition, forged_produced
    )


def _residual_atom(account, residual_id: str):
    rows = [
        row for row in account.named_residuals if row.residual_id == residual_id
    ]
    assert len(rows) == 1 and rows[0].atom_id is not None
    atom = next(
        item for item in account.coverage_atoms if item.atom_id == rows[0].atom_id
    )
    return rows[0], atom


def test_a2_f9_j2_h6_residual_atom_stays_blocking() -> None:
    """H-CONJ-6 — atom B stays blocking when a neighbor num or heading seals."""
    request, genesis, composition, first, _premises, _j2_account, account = (
        _conj_gallery()
    )
    assert {row.residual_id for row in account.named_residuals} == {
        row.residual_id for row in first.named_residuals
    }
    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    heading, _h_unit, _h_parent = _one_section_local(
        request, account, "sec_2", "Voimaantulo", "heading"
    )
    assert _pair(account, num.atom_id)[1].irrelevance_rule_id == _J2_RULE
    assert _pair(account, heading.atom_id)[0].irrelevance_rule_id == (
        FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1
    )
    residual, atom = _residual_atom(
        account,
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
    )
    assert residual.atom_id not in {num.atom_id, heading.atom_id}
    temporal, grouping = _pair(account, residual.atom_id)
    assert temporal.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    assert temporal.disposition is not AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert grouping.irrelevance_rule_id != _J2_RULE
    assert grouping.irrelevance_rule_id not in _F9_RULE_IDS
    text = _atom_text(request, atom)
    assert (
        fpcp_module._section_label_observation(
            request, atom, text, account.temporal_occurrences, {}
        )
        is None
    )
    assert (
        fpcp_module._grouping_section_label_observation(
            request, atom, text, account.temporal_occurrences, {}
        )
        is None
    )
    for rule_id, relation_id in (
        (_J2_RULE, GENESIS_GROUPING_DEPENDENCY_POPULATION),
        (
            FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1,
            TEMPORAL_APPLICABILITY_POPULATION,
        ),
    ):
        forged = _forge_relation(
            account,
            residual.atom_id,
            relation_id,
            disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            rule_id=rule_id,
        )
        assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
            request, genesis, composition, forged
        )

    native_request, native_genesis, native_composition = _native_bundle("2023/127")
    native_first = native_composition.fpcp.account
    native = _produce(
        native_request,
        native_genesis,
        native_composition,
        profile_id=_CONJ_PROFILE,
    )
    assert _check(native_request, native_genesis, native_composition, native) == ()
    assert native.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert {row.residual_id for row in native.named_residuals} == {
        row.residual_id for row in native_first.named_residuals
    }
    native_residual, native_atom = _residual_atom(
        native,
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1,
    )
    native_temporal, native_grouping = _pair(native, native_residual.atom_id)
    assert native_temporal.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    assert native_temporal.disposition is not (
        AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    )
    assert native_grouping.irrelevance_rule_id != _J2_RULE
    native_text = _atom_text(native_request, native_atom)
    assert (
        fpcp_module._section_label_observation(
            native_request,
            native_atom,
            native_text,
            native.temporal_occurrences,
            {},
        )
        is None
    )
    assert (
        fpcp_module._grouping_section_label_observation(
            native_request,
            native_atom,
            native_text,
            native.temporal_occurrences,
            {},
        )
        is None
    )


def test_a2_f9_j2_h7_named_residual_not_dropped() -> None:
    """H-CONJ-7 — sealing a neighbor does not delete a named residual."""
    from pathlib import Path

    request, genesis, composition, first, _premises, _j2_account, account = (
        _conj_gallery()
    )
    assert {row.residual_id for row in account.named_residuals} == {
        row.residual_id for row in first.named_residuals
    }
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in account.named_residuals
    }
    dropped = replace(account, named_residuals=())
    assert FpcpCheckViolation.RESIDUAL_DROPPED in _check(
        request, genesis, composition, dropped
    )
    source = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/enactment_genesis/fragment_programme_claims.py"
    ).read_text(encoding="utf-8")
    assert "ReferencedInstrumentRow" not in source

    native_request, native_genesis, native_composition = _native_bundle("2024/716")
    native_first = native_composition.fpcp.account
    native = _produce(
        native_request,
        native_genesis,
        native_composition,
        profile_id=_CONJ_PROFILE,
    )
    assert _check(native_request, native_genesis, native_composition, native) == ()
    assert native.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert {row.residual_id for row in native.named_residuals} == {
        row.residual_id for row in native_first.named_residuals
    }
    territorial, _atom = _residual_atom(
        native,
        RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5,
    )
    temporal, grouping = _pair(native, territorial.atom_id)
    assert temporal.residual_id == (
        RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5
    )
    assert temporal.disposition is not AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert grouping.irrelevance_rule_id != _J2_RULE
    assert grouping.irrelevance_rule_id not in _F9_RULE_IDS
    fives = _section_local_atoms(native_request, native, "sec_5", "5 §", "num")
    if fives:
        assert territorial.atom_id != fives[0][0].atom_id
    dropped_native = replace(native, named_residuals=())
    assert FpcpCheckViolation.RESIDUAL_DROPPED in _check(
        native_request, native_genesis, native_composition, dropped_native
    )
    assert shared_exact_subject_account_ready(native, ()) is False


def test_a2_f9_j2_h8_cut4_and_helpers_stay_false() -> None:
    """H-CONJ-8 — helpers stay false. Cut-4 and native roots stay withheld."""
    from pathlib import Path

    request, genesis, composition, _first, _premises, _j2_account, account = (
        _conj_gallery()
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    _assert_cut4_missing_semantics(composition)
    assert account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED
    assert shared_exact_subject_account_ready(account, ()) is False
    source = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/enactment_genesis/fragment_programme_claims.py"
    ).read_text(encoding="utf-8")
    for token in (
        "_source_owned_temporal_claim_available",
        "_grouping_dependency_evidence_available",
        "NativePopulationRootRef",
        "CheckedFinlandBaseOrigin",
        "SelectedLegalStateCut",
        _DIGIT_LEAF_RULE_ID,
    ):
        assert token not in source
    # Lemma lives on the span successor only; conjunction caller does not fire it.
    assert _COMMENCEMENT_LEMMA_RULE_ID in source
    caller = fpcp_module._apply_f9_then_j2_profile_conjunction.__code__.co_names
    assert "_source_owned_temporal_claim_available" not in caller
    assert "_grouping_dependency_evidence_available" not in caller
    assert "_apply_span_disposition_v1" not in caller
    assert "_apply_commencement_grouping_lemma" not in caller
    assert all(
        row.irrelevance_rule_id != _COMMENCEMENT_LEMMA_RULE_ID
        for row in account.atom_dispositions
    )


def test_a2_f9_j2_h9_native_2023_127_stays_withheld() -> None:
    """H-CONJ-9 — native 2023/127 stays withheld. This profile does not clear sec_1."""
    request, genesis, composition = _native_bundle("2023/127")
    assert composition.fpcp is not None
    assert composition.fpcp.account.profile_id == (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    )
    account = _produce(request, genesis, composition, profile_id=_CONJ_PROFILE)
    assert _check(request, genesis, composition, account) == ()
    assert account.profile_id == _CONJ_PROFILE
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in account.named_residuals
    }
    assert shared_exact_subject_account_ready(account, ()) is False
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    _assert_cut4_missing_semantics(composition)
    forged = _reseal_account_dispositions(
        replace(account, outcome=FragmentProgrammeClaimOutcome.PRODUCED),
        account.atom_dispositions,
    )
    assert FpcpCheckViolation.OUTCOME_INCONSISTENT in _check(
        request, genesis, composition, forged
    )


def test_a2_f9_j2_h10_reverse_order_has_no_witness() -> None:
    """H-CONJ-10 — reverse order stores the same rows. The checker expects that."""
    import inspect

    request, genesis, composition, first, _premises, _j2_account, account = (
        _conj_gallery()
    )
    normative, reverse = _overlay_orders(request, first)
    assert normative == reverse
    assert list(account.atom_dispositions) == normative
    body = inspect.getsource(
        fpcp_module._apply_f9_then_j2_profile_conjunction
    ).split('"""', 2)[-1]
    assert body.count("_apply_f9_premises") == 1
    assert body.count("_apply_j2_grouping_section_label") == 1
    assert body.index("_apply_f9_premises") < body.index(
        "_apply_j2_grouping_section_label"
    )

    num, _unit, _parent = _one_section_local(
        request, account, "sec_2", "2 §", "num"
    )
    wrong_rule = _forge_relation(
        account,
        num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in _check(
        request, genesis, composition, wrong_rule
    )
    comm, _c_unit, _c_parent = _one_section_local(
        request, account, "sec_2", _COMM, "p"
    )
    non_irrel = _forge_relation(
        account,
        comm.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
        rule_id=None,
    )
    non_irrel_violations = _check(request, genesis, composition, non_irrel)
    assert FpcpCheckViolation.ATOM_TOTALITY in non_irrel_violations
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA not in non_irrel_violations

    for work_id in ("2023/127", "2024/716"):
        native_request, _native_genesis, native_composition = _native_bundle(
            work_id
        )
        native_first = native_composition.fpcp.account
        native_normative, native_reverse = _overlay_orders(
            native_request, native_first
        )
        assert native_normative == native_reverse
        native = _produce(
            native_request,
            _native_genesis,
            native_composition,
            profile_id=_CONJ_PROFILE,
        )
        assert list(native.atom_dispositions) == native_normative
        assert _check(
            native_request, _native_genesis, native_composition, native
        ) == ()


# ---------------------------------------------------------------------------
# J3 shared checked-account readiness. Opt-in. Production default stays false.
# A synthetic account is not native PRODUCED and not cut-4 PRODUCED.
# An empty violation tuple does not make it ready: the predicate recomputes
# the checker. The true case is the 2023/127 readiness opt-in.
# ---------------------------------------------------------------------------

_J3_PROFILE = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY
_HORIZON_PROFILE = (
    "fi_fragment_programme_claim_population_v1/a2_horizon_grouping_v1"
)


def _j3_ready(account, violations, request, genesis, composition) -> bool:
    return shared_exact_checked_account_ready(
        account,
        violations,
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )


def _lab_composition():
    from tests.test_fi_enactment_genesis import _plain_section_composition_pair

    return _plain_section_composition_pair()


def _opted(request, genesis, profile_id):
    return compute_finland_body_fragment_composition(
        request,
        observation_genesis=genesis,
        checked_account_profile_id=profile_id,
    )


def _no_retained_rows(composition) -> None:
    assert composition.cut4.commitment is not None
    assert all(
        row.claim_kind is not FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
        for row in composition.cut4.commitment.temporal_claims
    )


def _helpers_on(request, genesis, composition, checked_account=None):
    temporal = _source_owned_temporal_claim_available(
        request,
        genesis,
        composition.cut2,
        checked_account=checked_account,
    )
    grouping = _grouping_dependency_evidence_available(
        request,
        genesis,
        composition.cut2,
        checked_account=checked_account,
    )
    return temporal, grouping


def _synthetic_ready_computation(request, genesis, composition):
    """Hand-built successor shape. The checker does not seal it.

    Callers that pass an empty violation tuple still get a false readiness
    predicate, because the predicate recomputes the checker.
    """
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        ActLevelAttachment,
        BindingKind,
        CommencementSyntaxWitness,
        EmptyClaimEvidenceCoverage,
        ExactScopeBinding,
        FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1,
        FPCP_EMPTY_NA_EQUIVALENCE_V1,
        FixedDateCommencementPayload,
        FragmentProgrammeClaimAccount,
        FragmentProgrammeClaimComputation,
        GroupingArm,
        TemporalApplicabilityClaimOccurrence,
        TemporalExpressionKind,
        attachment_evidence_root_for,
        coverage_account_root_for,
        empty_claim_coverage_root_for,
        member_summary_evidence_root_for,
    )

    keys = composition.cut2.account.ordered_contribution_keys
    assert keys
    witness = CommencementSyntaxWitness(
        revision_id="rev:j3-synthetic",
        coverage_atom_id="atom:j3-synthetic",
        char_span_start=0,
        char_span_end=4,
        surface_text_digest="j3-synthetic-surface",
        cue_rule_id="j3-synthetic-cue",
        observation_seam_id="j3-synthetic-seam",
    )
    evidence = occurrence_evidence_root_for(
        construction_family_id=FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1,
        expression_kind=TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
        calendar_date="2025-01-01",
        temporal_qualifier="",
        binding_kind=BindingKind.ACT_WIDE,
        provision_ref=None,
        syntax_witness=witness,
        disposition=OccurrenceDisposition.ADMITTED_FIXED_DATE,
    )
    occurrence = TemporalApplicabilityClaimOccurrence(
        occurrence_id="occ:j3-synthetic",
        construction_family_id=FI_FRAGMENT_COMMENCEMENT_SURFACE_OBSERVATION_V1,
        expression_kind=TemporalExpressionKind.ACT_LEVEL_FIXED_DATE_COMMENCEMENT,
        payload=FixedDateCommencementPayload(
            calendar_date="2025-01-01",
            temporal_qualifier="",
        ),
        target_binding=ExactScopeBinding(
            kind=BindingKind.ACT_WIDE,
            provision_ref=None,
        ),
        syntax_witness=witness,
        disposition=OccurrenceDisposition.ADMITTED_FIXED_DATE,
        occurrence_evidence_root=evidence,
    )
    attachment = ActLevelAttachment(
        attached_occurrence_ids=(occurrence.occurrence_id,),
        attached_occurrence_evidence_roots=(evidence,),
        attachment_evidence_root=attachment_evidence_root_for(
            attached_occurrence_evidence_roots=(evidence,)
        ),
    )
    contrib_by_key = {
        row.contribution_key: row
        for row in genesis.bounded_plain_section_content_bank.contributions
    }
    for key in keys:
        assert key in contrib_by_key
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        MemberTemporalClaimBundle,
    )

    member_bundles = []
    for key in keys:
        member_id = f"fragment_member:{key}"
        bound = (evidence,)
        member_bundles.append(
            MemberTemporalClaimBundle(
                member_id=member_id,
                contribution_key=key,
                source_section_occurrence_id=(
                    contrib_by_key[key].source_section_occurrence_id
                ),
                bound_occurrence_ids=(occurrence.occurrence_id,),
                bound_occurrence_evidence_roots=bound,
                composition_result=MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE,
                summary_claim_kind=SummaryClaimKind.SOURCE_CLAIM_RETAINED,
                summary_evidence_root=member_summary_evidence_root_for(
                    member_id=member_id,
                    bound_occurrence_evidence_roots=bound,
                    composition_result=(
                        MemberCompositionResult.SINGLE_ADMITTED_APPLICABLE
                    ),
                    summary_claim_kind=SummaryClaimKind.SOURCE_CLAIM_RETAINED,
                ),
            )
        )
    coverage_root = coverage_account_root_for(
        atom_roots=(),
        disposition_witness_roots=(),
    )
    certificate = empty_claim_coverage_root_for(
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
        coverage_account_root=coverage_root,
        relevant_claim_count=0,
        blocking_unknown_count=0,
    )
    cert = EmptyClaimEvidenceCoverage(
        relation_id=GENESIS_GROUPING_DEPENDENCY_POPULATION,
        empty_na_proposition_id=FPCP_EMPTY_NA_EQUIVALENCE_V1,
        coverage_account_root=coverage_root,
        relevant_claim_count=0,
        blocking_unknown_count=0,
        coverage_root=certificate,
    )
    grouping = GroupingArm(
        disposition=GroupingArmDisposition.EVIDENCED_EMPTY_NA,
        edges=(),
        atomic_groups=(),
        empty_coverage=cert,
        grouping_evidence_root=certificate,
    )
    account = FragmentProgrammeClaimAccount(
        profile_id=_J3_PROFILE,
        work_id=request.work_id,
        bound_bss_claim_root=request.bound_bss_claim_root,
        bound_bss_source_set_root=request.bound_bss_source_set_root,
        int_p_bank_root=genesis.bounded_plain_section_content_bank.bank_root,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=keys,
        coverage_atoms=(),
        atom_dispositions=(),
        temporal_occurrences=(occurrence,),
        member_bundles=tuple(member_bundles),
        act_level_attachment=attachment,
        grouping=grouping,
        named_residuals=(),
        empty_coverages=(cert,),
        coverage_account_root=coverage_root,
        account_root="",
        outcome=FragmentProgrammeClaimOutcome.PRODUCED,
    )
    account = replace(
        account,
        account_root=fragment_programme_claim_account_root_for(
            profile_id=account.profile_id,
            work_id=account.work_id,
            bound_bss_claim_root=account.bound_bss_claim_root,
            bound_bss_source_set_root=account.bound_bss_source_set_root,
            int_p_bank_root=account.int_p_bank_root,
            cut2_account_root=account.cut2_account_root,
            ordered_contribution_keys=account.ordered_contribution_keys,
            occurrence_evidence_roots=(evidence,),
            member_summary_roots=tuple(
                bundle.summary_evidence_root for bundle in account.member_bundles
            ),
            attachment_evidence_root=attachment.attachment_evidence_root,
            grouping_disposition=grouping.disposition,
            grouping_evidence_root=certificate,
            residual_roots=(),
            coverage_account_root=coverage_root,
            empty_coverage_roots=(certificate,),
            outcome=account.outcome,
        ),
    )
    return FragmentProgrammeClaimComputation(
        profile_id=_J3_PROFILE,
        account=account,
        checker_subject_root="j3-synthetic-subject",
        check_result_root="j3-synthetic-check",
        check_violations=(),
    )


def _reseal_account_root(account):
    """Recompute account_root from the account's current hashed fields."""
    attachment = account.act_level_attachment
    return replace(
        account,
        account_root=fragment_programme_claim_account_root_for(
            profile_id=account.profile_id,
            work_id=account.work_id,
            bound_bss_claim_root=account.bound_bss_claim_root,
            bound_bss_source_set_root=account.bound_bss_source_set_root,
            int_p_bank_root=account.int_p_bank_root,
            cut2_account_root=account.cut2_account_root,
            ordered_contribution_keys=account.ordered_contribution_keys,
            occurrence_evidence_roots=tuple(
                occ.occurrence_evidence_root
                for occ in account.temporal_occurrences
            ),
            member_summary_roots=tuple(
                bundle.summary_evidence_root for bundle in account.member_bundles
            ),
            attachment_evidence_root=(
                None
                if attachment is None
                else attachment.attachment_evidence_root
            ),
            grouping_disposition=account.grouping.disposition,
            grouping_evidence_root=account.grouping.grouping_evidence_root,
            residual_roots=tuple(
                row.residual_root for row in account.named_residuals
            ),
            coverage_account_root=account.coverage_account_root,
            empty_coverage_roots=tuple(
                cert.coverage_root for cert in account.empty_coverages
            ),
            outcome=account.outcome,
        ),
    )


def _reseal_exact(commitment):
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        enactment_genesis_programme_exact_root_for,
    )

    return replace(
        commitment,
        enactment_genesis_programme_exact_root=(
            enactment_genesis_programme_exact_root_for(
                programme_profile_id=commitment.programme_profile_id,
                member_roots=tuple(row.member_root for row in commitment.members),
                crosswalk_roots=tuple(
                    row.crosswalk_root for row in commitment.crosswalk
                ),
                temporal_claim_roots=tuple(
                    row.claim_root for row in commitment.temporal_claims
                ),
                grouping_dependency_disposition=(
                    commitment.grouping_dependency_disposition
                ),
                grouping_dependency_evidence_root=(
                    commitment.grouping_dependency_evidence_root
                ),
                genesis_contribution_legal_value_root=(
                    commitment.genesis_contribution_legal_value_root
                ),
                genesis_contribution_binding_root=(
                    commitment.genesis_contribution_binding_root
                ),
                cut3_check_result_root=commitment.cut3_check_result_root,
                bss_claim_root=commitment.bss_claim_root,
                bss_source_set_root=commitment.bss_source_set_root,
                observation_account_root=commitment.observation_account_root,
            )
        ),
    )


def _check_projected(request, genesis, composition, commitment, checked_account):
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        check_programme_closure,
    )

    provisional = replace(
        composition.cut4,
        outcome=ProgrammeClosureOutcome.PRODUCED,
        commitment=commitment,
        check_violations=(),
        check_result_root="",
        closure_root=None,
    )
    return check_programme_closure(
        request,
        genesis,
        composition.cut2,
        composition.cut3,
        provisional,
        checked_account=checked_account,
    )


def test_h_j3_r1_omitted_opt_in_stays_false() -> None:
    """H-J3-R1 — omitted opt-in, or no account, stays false."""
    request, genesis, composition = _lab_composition()
    assert composition.fpcp is not None
    assert composition.fpcp.account.profile_id == (
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    )
    assert composition.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
    _assert_cut4_missing_semantics(composition)
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    assert _helpers_on(request, genesis, composition, None) == (False, False)
    assert _j3_ready(None, (), request, genesis, composition) is False


def test_h_j3_r12_r16_helpers_share_one_predicate() -> None:
    """H-J3-R12 / H-J3-R16 — no unconditional True; both helpers agree.

    A hand-built account with an empty violation tuple is not ready. Both
    helpers on that account are false. This test does not build the native
    opt-in.
    """
    import inspect

    request, genesis, composition = _lab_composition()
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    assert _j3_ready(synthetic.account, (), request, genesis, composition) is False
    omitted = _helpers_on(request, genesis, composition, None)
    paired = _helpers_on(request, genesis, composition, synthetic)
    assert omitted == (False, False)
    assert paired == (False, False)
    assert paired[0] is paired[1]
    for fn in (
        _source_owned_temporal_claim_available,
        _grouping_dependency_evidence_available,
    ):
        source = inspect.getsource(fn)
        assert "return True" not in source
        assert "return False" in source
        assert source.count("shared_exact_checked_account_ready") >= 1
        assert "shared_exact_subject_account_ready" not in source
    # The composition entry on this lab does not become that synthetic account.
    assert composition.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
    _no_retained_rows(composition)


def test_h_j3_synthetic_projection_stays_missing_semantics() -> None:
    """A hand-built account does not project source-fixed-date claims.

    The withheld commitment uses missing semantics and null evidence roots.
    Forcing PRODUCED onto that commitment is rejected.
    """
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        _build_expected_cut4_commitment,
        check_programme_closure,
    )

    request, genesis, composition = _lab_composition()
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    outcome, commitment = _build_expected_cut4_commitment(
        request,
        genesis,
        composition.cut2,
        composition.cut3,
        checked_account=synthetic,
    )
    assert outcome is ProgrammeClosureOutcome.WITHHELD
    assert commitment is not None
    assert all(
        row.claim_kind is FragmentTemporalClaimKind.MISSING_SEMANTICS
        and row.evidence_root is None
        for row in commitment.temporal_claims
    )
    assert commitment.grouping_dependency_evidence_root is None
    withheld = replace(
        composition.cut4,
        outcome=ProgrammeClosureOutcome.WITHHELD,
        commitment=commitment,
        check_violations=(),
        check_result_root="",
        closure_root=None,
    )
    assert (
        check_programme_closure(
            request,
            genesis,
            composition.cut2,
            composition.cut3,
            withheld,
            checked_account=synthetic,
        )
        == ()
    )
    assert (
        _check_projected(request, genesis, composition, commitment, synthetic)
        != ()
    )
    assert composition.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
    assert composition.outcome is not ProgrammeClosureOutcome.PRODUCED


def test_h_j3_r2_r3_foreign_and_stale_subjects() -> None:
    """H-J3-R2 / H-J3-R3 — foreign subject and a retained stale root are false."""
    request, genesis, composition = _lab_composition()
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    account = synthetic.account
    foreign_fields = (
        replace(account, work_id="not-the-work"),
        replace(account, bound_bss_claim_root="not-the-bss-claim"),
        replace(account, bound_bss_source_set_root="not-the-bss-source"),
        replace(account, int_p_bank_root="not-the-bank"),
        replace(account, cut2_account_root="not-the-cut2"),
        replace(
            account,
            ordered_contribution_keys=tuple(
                reversed(account.ordered_contribution_keys)
            ),
        ),
    )
    for foreign in foreign_fields:
        assert FpcpCheckViolation.SUBJECT_MISMATCH in _check(
            request, genesis, composition, foreign
        )
        assert _j3_ready(foreign, (), request, genesis, composition) is False
        assert _helpers_on(
            request, genesis, composition, replace(synthetic, account=foreign)
        ) == (False, False)
    stale_bundle = replace(
        account.member_bundles[0],
        summary_evidence_root="ab" * 32,
    )
    stale = replace(
        account,
        member_bundles=(stale_bundle, *account.member_bundles[1:]),
    )
    assert stale.account_root == account.account_root
    assert stale.member_bundles[0].summary_evidence_root != (
        account.member_bundles[0].summary_evidence_root
    )
    assert _j3_ready(stale, (), request, genesis, composition) is False
    retained_summary = replace(
        account.member_bundles[0],
        bound_occurrence_evidence_roots=("ee" * 32,),
    )
    retained = replace(
        account,
        member_bundles=(retained_summary, *account.member_bundles[1:]),
    )
    assert retained.account_root == account.account_root
    assert retained.member_bundles[0].summary_evidence_root == (
        account.member_bundles[0].summary_evidence_root
    )
    assert _j3_ready(retained, (), request, genesis, composition) is False


def test_h_j3_r4_r5_r6_r21_blocking_shapes_are_false_for_both() -> None:
    """H-J3-R4/R5/R6/R21 — violations, residuals, and one-channel failure."""
    request, genesis, composition = _lab_composition()
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    violating = replace(
        synthetic,
        check_violations=(FpcpCheckViolation.IRRELEVANCE_LEMMA,),
    )
    assert _helpers_on(request, genesis, composition, violating) == (False, False)
    contradicted = _reseal_account_root(
        replace(
            synthetic.account,
            outcome=FragmentProgrammeClaimOutcome.CONTRADICTED,
        )
    )
    assert contradicted.account_root != synthetic.account.account_root
    assert _helpers_on(
        request, genesis, composition, replace(synthetic, account=contradicted)
    ) == (False, False)
    from lawvm.finland.enactment_genesis.fragment_programme_claims import (
        AtomDispositionRow,
        NamedResidualRow,
        named_residual_root_for,
    )

    residual = NamedResidualRow(
        residual_id="j3-synthetic-residual",
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        locus_section_eid=None,
        atom_id=None,
        disposition_class=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
        residual_root=named_residual_root_for(
            residual_id="j3-synthetic-residual",
            relation_id=TEMPORAL_APPLICABILITY_POPULATION,
            locus_section_eid=None,
            atom_id=None,
            disposition_class=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
        ),
    )
    with_residual = _reseal_account_root(
        replace(synthetic.account, named_residuals=(residual,))
    )
    assert with_residual.account_root != synthetic.account.account_root
    assert _helpers_on(
        request, genesis, composition, replace(synthetic, account=with_residual)
    ) == (False, False)
    blocking_row = AtomDispositionRow(
        atom_id="atom:j3-blocking",
        relation_id=TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE,
        irrelevance_rule_id=None,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
        witness_root="j3-blocking-witness",
    )
    blocking = replace(synthetic.account, atom_dispositions=(blocking_row,))
    assert blocking.account_root == synthetic.account.account_root
    assert _helpers_on(
        request, genesis, composition, replace(synthetic, account=blocking)
    ) == (False, False)
    blocked = replace(
        synthetic.account.member_bundles[0],
        summary_claim_kind=SummaryClaimKind.EVIDENCED_EMPTY_NA,
    )
    attached = replace(
        synthetic.account,
        member_bundles=(blocked, *synthetic.account.member_bundles[1:]),
    )
    assert synthetic.account.act_level_attachment is not None
    assert _j3_ready(attached, (), request, genesis, composition) is False
    assert _helpers_on(request, genesis, composition, synthetic) == (False, False)
    withheld = replace(
        synthetic,
        account=replace(
            synthetic.account,
            grouping=replace(
                synthetic.account.grouping,
                disposition=GroupingArmDisposition.WITHHELD_RESIDUAL,
                empty_coverage=None,
                grouping_evidence_root=None,
            ),
        ),
    )
    assert _helpers_on(request, genesis, composition, withheld) == (False, False)


def test_h_j3_r7_r8_r18_other_profiles_do_not_opt_in() -> None:
    """H-J3-R7 / R8 / R18 — /first, accepted ids, horizon, and aliases stay false."""
    request, genesis, composition = _lab_composition()
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    first = replace(synthetic.account, profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST)
    assert shared_exact_subject_account_ready(first, ()) is True
    assert _j3_ready(first, (), request, genesis, composition) is False
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    prefix = "fi_fragment_programme_claim_population_v1/j3_checked_account_ready"
    suffix = "j3_checked_account_ready_v1"
    contained = "pre-" + _J3_PROFILE + "-post"
    assert prefix != _J3_PROFILE and suffix != _J3_PROFILE and contained != _J3_PROFILE
    for profile_id in (
        None,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
        FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
        _CONJ_PROFILE,
        _HORIZON_PROFILE,
        prefix,
        suffix,
        contained,
        "not-a-profile",
    ):
        opted = _opted(request, genesis, profile_id)
        assert opted.fpcp is not None
        assert opted.fpcp.account.profile_id == (
            FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
        )
        assert opted.cut4.outcome is ProgrammeClosureOutcome.WITHHELD
        _assert_cut4_missing_semantics(opted)
        _assert_helpers_literal_false(request, genesis, opted.cut2)
        _no_retained_rows(opted)
    for alias in (prefix, suffix, contained, _HORIZON_PROFILE):
        stored = _produce(request, genesis, composition, profile_id=alias)
        assert stored.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST


def test_h_j3_r9_r10_r11_r19_r20_forbidden_rows() -> None:
    """H-J3-R9/R10/R11/R19/R20 — checker terminals on the production closure."""
    from lawvm.finland.enactment_genesis import (
        FragmentCompositionCheckViolation,
        check_finland_body_fragment_composition,
    )
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        _build_expected_cut4_commitment,
        fragment_temporal_claim_root_for,
    )

    request, genesis, composition = _lab_composition()
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    _outcome, commitment = _build_expected_cut4_commitment(
        request,
        genesis,
        composition.cut2,
        composition.cut3,
        checked_account=synthetic,
    )
    assert commitment is not None
    unresolved = tuple(
        replace(
            row,
            claim_kind=FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED,
            evidence_root=None,
            claim_root=fragment_temporal_claim_root_for(
                member_id=row.member_id,
                claim_kind=FragmentTemporalClaimKind.REPRESENTED_UNRESOLVED,
                evidence_root=None,
            ),
        )
        for row in commitment.temporal_claims
    )
    assert FragmentCompositionCheckViolation.TEMPORAL_CONTINGENCY_WITHOUT_SOURCE in (
        _check_projected(
            request,
            genesis,
            composition,
            _reseal_exact(replace(commitment, temporal_claims=unresolved)),
            synthetic,
        )
    )
    null_retained = tuple(
        replace(
            row,
            evidence_root=None,
            claim_root=fragment_temporal_claim_root_for(
                member_id=row.member_id,
                claim_kind=row.claim_kind,
                evidence_root=None,
            ),
        )
        for row in commitment.temporal_claims
    )
    assert FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING in (
        _check_projected(
            request,
            genesis,
            composition,
            _reseal_exact(replace(commitment, temporal_claims=null_retained)),
            synthetic,
        )
    )
    invented = tuple(
        replace(
            row,
            evidence_root="cd" * 32,
            claim_root=fragment_temporal_claim_root_for(
                member_id=row.member_id,
                claim_kind=row.claim_kind,
                evidence_root="cd" * 32,
            ),
        )
        for row in commitment.temporal_claims
    )
    assert FragmentCompositionCheckViolation.EVIDENCE_ROOT_MISMATCH in (
        _check_projected(
            request,
            genesis,
            composition,
            _reseal_exact(replace(commitment, temporal_claims=invented)),
            synthetic,
        )
    )
    null_grouping = _reseal_exact(
        replace(
            commitment,
            grouping_dependency_disposition="evidenced_empty_na",
            grouping_dependency_evidence_root=None,
        )
    )
    assert FragmentCompositionCheckViolation.GROUPING_DEPENDENCY_MISSING in (
        _check_projected(
            request, genesis, composition, null_grouping, synthetic
        )
    )
    produced_while_false = replace(
        composition,
        cut4=replace(
            composition.cut4,
            outcome=ProgrammeClosureOutcome.PRODUCED,
        ),
    )
    assert (
        FragmentCompositionCheckViolation.OUTCOME_INCONSISTENT
        in check_finland_body_fragment_composition(request, produced_while_false)
    )
    false_retained = tuple(
        replace(
            row,
            claim_kind=FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED,
            evidence_root=None,
            claim_root=fragment_temporal_claim_root_for(
                member_id=row.member_id,
                claim_kind=FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED,
                evidence_root=None,
            ),
        )
        for row in composition.cut4.commitment.temporal_claims
    )
    assert composition.cut4.commitment is not None
    false_commitment = _reseal_exact(
        replace(composition.cut4.commitment, temporal_claims=false_retained)
    )
    assert FragmentCompositionCheckViolation.TEMPORAL_CLAIM_MISSING in (
        _check_projected(
            request, genesis, composition, false_commitment, None
        )
    )


def test_h_j3_r13_r14_r22_opt_in_is_ready_and_716_stays_false() -> None:
    """2023/127 opt-in receives the source-construction graph. 2024/716 stays false."""
    request_127, genesis_127, composition_127 = _native_bundle("2023/127")
    opted_127 = _opted(request_127, genesis_127, _J3_PROFILE)
    assert opted_127.fpcp is not None
    assert opted_127.fpcp.account.profile_id == _J3_PROFILE
    assert opted_127.fpcp.check_violations == ()
    assert opted_127.fpcp.account.outcome is FragmentProgrammeClaimOutcome.PRODUCED
    assert opted_127.fpcp.account.table_extensions
    assert opted_127.fpcp.account.payment_list_extensions
    assert opted_127.fpcp.account.named_residuals == ()
    assert [
        row.payload.calendar_date
        for row in opted_127.fpcp.account.temporal_occurrences
    ] == ["2023-01-31"]
    assert opted_127.fpcp.account.account_root != ""
    assert opted_127.cut4.outcome is ProgrammeClosureOutcome.PRODUCED
    assert opted_127.account.checked_finland_base_origin is None
    assert _helpers_on(request_127, genesis_127, opted_127, opted_127.fpcp) == (
        True,
        True,
    )
    _assert_cut4_missing_semantics(composition_127)
    _no_retained_rows(composition_127)
    _assert_helpers_literal_false(request_127, genesis_127, composition_127.cut2)

    request_716, genesis_716, composition_716 = _native_bundle("2024/716")
    opted_716 = _opted(request_716, genesis_716, _J3_PROFILE)
    assert opted_716.fpcp is not None
    assert RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5 in {
        row.residual_id for row in opted_716.fpcp.account.named_residuals
    }
    assert opted_716.fpcp.account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED
    assert opted_716.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
    assert _helpers_on(request_716, genesis_716, opted_716, opted_716.fpcp) == (
        False,
        False,
    )
    _no_retained_rows(composition_716)
    _assert_helpers_literal_false(request_716, genesis_716, composition_716.cut2)


def test_h_j3_r15_lab_without_commencement_keeps_frontier() -> None:
    """H-J3-R15 — Q-Neg1 terminals survive the successor opt-in."""
    request, genesis, composition = _lab_composition()
    opted = _opted(request, genesis, _J3_PROFILE)
    assert opted.fpcp is not None
    assert opted.fpcp.account.temporal_occurrences == ()
    assert opted.fpcp.account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    _assert_cut4_missing_semantics(opted)
    assert _helpers_on(request, genesis, opted, opted.fpcp) == (False, False)
    notes = opted.account.frontier_notes
    assert MISSING_SOURCE_OWNED_TEMPORAL_CLAIM_RELATION in notes
    assert MISSING_GENESIS_GROUPING_DEPENDENCY_RELATION in notes
    assert MISSING_EMPTY_CLAIM_EVIDENCE in notes
    _assert_cut4_missing_semantics(composition)


def test_h_j3_r17_population_ref_is_not_the_predicate() -> None:
    """H-J3-R17 — a population ref is not §5. The STOPs stay open."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for relative in (
        "src/lawvm/finland/enactment_genesis/fragment_programme_claims.py",
        "src/lawvm/finland/enactment_genesis/body_fragment_composition.py",
    ):
        text = (root / relative).read_text(encoding="utf-8")
        assert "NativePopulationRootRef" not in text
        assert "CheckedFinlandBaseOrigin" not in text or relative.endswith(
            "body_fragment_composition.py"
        )
    fpcp_text = (
        root / "src/lawvm/finland/enactment_genesis/fragment_programme_claims.py"
    ).read_text(encoding="utf-8")
    assert "CheckedFinlandBaseOrigin" not in fpcp_text
    assert "SelectedLegalStateCut" not in fpcp_text
    predicate = fpcp_module.shared_exact_checked_account_ready
    assert "NativePopulationRootRef" not in predicate.__code__.co_varnames


def test_h_j3_r23_successor_arm_admits_conjunction_firing_set() -> None:
    """H-J3-R23 — firing-set seals are admitted; a missing arm would not be."""
    import inspect

    request, genesis, composition, _first, _premises, _j2, account = _conj_gallery()
    opted = _opted(request, genesis, _J3_PROFILE)
    assert opted.fpcp is not None
    assert opted.fpcp.account.profile_id == _J3_PROFILE
    assert opted.fpcp.account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA not in opted.fpcp.check_violations
    assert opted.fpcp.check_violations == ()
    assert _helpers_on(request, genesis, opted, opted.fpcp) == (False, False)
    assert opted.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
    _no_retained_rows(opted)
    num, _unit, _parent = _one_section_local(
        request, opted.fpcp.account, "sec_2", "2 §", "num"
    )
    temporal, grouping = _pair(opted.fpcp.account, num.atom_id)
    assert temporal.irrelevance_rule_id == FPCP_IRREL_TEMPORAL_SECTION_LABEL_LEAF_V1
    assert grouping.irrelevance_rule_id == FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1
    assert fpcp_module._conjunction_firing_set_membership(temporal) is True
    assert fpcp_module._conjunction_firing_set_membership(grouping) is True
    non_member = _forge_relation(
        opted.fpcp.account,
        num.atom_id,
        TEMPORAL_APPLICABILITY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=_DIGIT_LEAF_RULE_ID,
    )
    non_member_violations = _check(request, genesis, composition, non_member)
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in non_member_violations
    assert _j3_ready(non_member, non_member_violations, request, genesis, composition) is (
        False
    )
    # Landed arms do not read the successor id. Without the successor arm
    # these firing-set seals take the else arm.
    def _else_without_successor_arm(row, profile_id: str) -> bool:
        if row.disposition is not AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM:
            return False
        if row.irrelevance_rule_id == FPCP_IRREL_EMPTY_CHANNEL_V1:
            return False
        if (
            profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES
            and row.irrelevance_rule_id in _F9_RULE_IDS
        ):
            return False
        if (
            profile_id
            == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL
            and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
            and row.irrelevance_rule_id == FPCP_IRREL_GROUPING_SECTION_LABEL_LEAF_V1
        ):
            return False
        if (
            profile_id == _CONJ_PROFILE
            and fpcp_module._conjunction_firing_set_membership(row)
        ):
            return False
        return True

    assert _else_without_successor_arm(temporal, _J3_PROFILE) is True
    assert _else_without_successor_arm(grouping, _J3_PROFILE) is True
    dropped = _reseal_account_dispositions(
        replace(opted.fpcp.account, named_residuals=()),
        opted.fpcp.account.atom_dispositions,
    )
    dropped_violations = _check(request, genesis, composition, dropped)
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA not in dropped_violations
    assert _else_without_successor_arm(temporal, _J3_PROFILE) is True
    checker_src = inspect.getsource(check_fragment_programme_claims)
    conjunction_arm = (
        "conjunction_profile\n"
        "                and _conjunction_firing_set_membership(row)"
    )
    successor_arm = (
        "successor_profile\n"
        "                and _conjunction_firing_set_membership(row)"
    )
    assert conjunction_arm in checker_src
    assert successor_arm in checker_src
    assert checker_src.index(conjunction_arm) < checker_src.index(successor_arm)
    assert "shared_exact_subject_account_ready" in inspect.getsource(
        shared_exact_subject_account_ready
    )
    assert _J3_PROFILE not in inspect.getsource(shared_exact_subject_account_ready)
    assert list(account.atom_dispositions) != []
    assert account.profile_id == _CONJ_PROFILE


# ---------------------------------------------------------------------------
# J1 span_disposition_v1 successor. Explicit branch after F9 then J2.
# Does not widen shared_exact_checked_account_ready. Old profiles unchanged.
# ---------------------------------------------------------------------------

_SPAN_PROFILE = FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION


def _span_native():
    from tests.test_fi_enactment_genesis_witnesses import (
        _bss_and_bytes_for_work,
        _genesis_for_produced_bss,
    )

    bss, payload, revision_id = _bss_and_bytes_for_work("2023/127")
    request, genesis = _genesis_for_produced_bss(bss, payload, revision_id)
    composition = compute_finland_body_fragment_composition(
        request, observation_genesis=genesis,
        checked_account_profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    )
    account = produce_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        profile_id=_SPAN_PROFILE,
        source_bytes=payload,
    )
    return request, genesis, composition, account, payload


def test_j1_span_disposition_profile_branch_and_order() -> None:
    """Successor is an explicit branch; order is F9 → J2 → spans → lemma."""
    import inspect

    request, genesis, composition, account, payload = _span_native()
    assert account.profile_id == _SPAN_PROFILE
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert (
        check_fragment_programme_claims(
            request,
            genesis,
            account,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=(
                composition.cut2.account.ordered_contribution_keys
            ),
            source_bytes=payload,
        )
        == ()
    )
    produce_src = inspect.getsource(produce_fragment_programme_claims)
    assert "FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION" in produce_src
    assert "_apply_span_disposition_v1" in produce_src
    span_at = produce_src.index("SPAN_DISPOSITION")
    else_at = produce_src.index(
        "else:\n        active_profile = "
        "FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST"
    )
    assert span_at < else_at
    # Alias / unknown ids still store as /first (H-PROFILE negative).
    stored = _produce(
        request,
        genesis,
        composition,
        profile_id="fi_fragment_programme_claim_population_v1/span_disposition",
    )
    assert stored.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in stored.named_residuals
    }
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_j1_span_layout_only_trailing_and_ravc_join() -> None:
    """[303,332) is layout_only both relations; sentence-3 uses landed RAVC."""
    from lawvm.finland.regulated_action_validity import (
        NATIVE_ATOM_ID,
        RETAINED_REGULATED_ACTION_CONDITION,
        SENTENCE_3,
    )

    request, genesis, composition, account, payload = _span_native()
    trailing = [
        row
        for row in account.span_disposition_records
        if row.start == 303 and row.end == 332
    ]
    assert len(trailing) == 2
    assert {row.relation_id for row in trailing} == {
        TEMPORAL_APPLICABILITY_POPULATION,
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
    }
    assert all(row.conclusion == "layout_only" for row in trailing)
    assert all(row.blocks_relation is False for row in trailing)
    assert all(
        row.conclusion != "remaining_residual" for row in trailing
    )
    s3_temporal = next(
        row
        for row in account.span_disposition_records
        if row.start == 161
        and row.end == 303
        and row.relation_id == TEMPORAL_APPLICABILITY_POPULATION
    )
    assert s3_temporal.conclusion == "retained_regulated_action_condition"
    assert s3_temporal.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    assert s3_temporal.grammar_id == "fi.regulated_action_validity_condition.v1"
    s3_grouping = next(
        row
        for row in account.span_disposition_records
        if row.start == 161
        and row.end == 303
        and row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
    )
    assert s3_grouping.conclusion == "no_fragment_member_edge"
    assert s3_grouping.retained_classification is None
    temporal, _grouping = _pair(account, NATIVE_ATOM_ID)
    assert temporal.retained_classification == RETAINED_REGULATED_ACTION_CONDITION
    assert temporal.residual_id is None
    # H-CUE: cue string stays out of this module.
    source = (
        __import__("pathlib").Path(fpcp_module.__file__).read_text(encoding="utf-8")
    )
    assert "voimassaoloaika" not in source
    assert SENTENCE_3 != ""
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_j1_span_supersession_and_old_profiles_keep_residual() -> None:
    """§7 drops expiry residual only on span profile with recomputed record."""
    from lawvm.finland.regulated_action_validity import NATIVE_ATOM_ID

    request, genesis, composition, account, payload = _span_native()
    assert account.span_supersession is not None
    assert account.span_supersession.superseded_residual_id == (
        RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    )
    assert account.span_supersession.start == 161
    assert account.span_supersession.end == 303
    assert account.span_supersession.atom_id == NATIVE_ATOM_ID
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 not in {
        row.residual_id for row in account.named_residuals
    }
    temporal, grouping = _pair(account, NATIVE_ATOM_ID)
    assert temporal.residual_id is None
    assert temporal.disposition is AtomDispositionKind.RELATION_SPAN_ACCOUNTED
    # Grouping row is not cleared by §7 alone (H-SUP-GROUP); rollup may still
    # account the channel when every span is non-blocking.
    assert grouping.disposition is AtomDispositionKind.RELATION_SPAN_ACCOUNTED
    assert grouping.irrelevance_rule_id is None

    first = _produce(request, genesis, composition)
    conj = _produce(
        request,
        genesis,
        composition,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
    )
    for old in (first, conj):
        assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
            row.residual_id for row in old.named_residuals
        }
        assert old.span_supersession is None
        assert old.span_disposition_records == ()
        dropped = replace(old, named_residuals=())
        assert FpcpCheckViolation.RESIDUAL_DROPPED in _check(
            request, genesis, composition, dropped
        )
    # H-SUP-WIDE: forged whole-tail supersession is ignored; residual required.
    wide = replace(
        account,
        span_supersession=replace(account.span_supersession, start=0, end=332),
        named_residuals=(),
    )
    wide = replace(
        wide,
        account_root=fragment_programme_claim_account_root_for(
            profile_id=wide.profile_id,
            work_id=wide.work_id,
            bound_bss_claim_root=wide.bound_bss_claim_root,
            bound_bss_source_set_root=wide.bound_bss_source_set_root,
            int_p_bank_root=wide.int_p_bank_root,
            cut2_account_root=wide.cut2_account_root,
            ordered_contribution_keys=wide.ordered_contribution_keys,
            occurrence_evidence_roots=tuple(
                o.occurrence_evidence_root for o in wide.temporal_occurrences
            ),
            member_summary_roots=tuple(
                b.summary_evidence_root for b in wide.member_bundles
            ),
            attachment_evidence_root=(
                None
                if wide.act_level_attachment is None
                else wide.act_level_attachment.attachment_evidence_root
            ),
            grouping_disposition=wide.grouping.disposition,
            grouping_evidence_root=wide.grouping.grouping_evidence_root,
            residual_roots=(),
            coverage_account_root=wide.coverage_account_root,
            empty_coverage_roots=tuple(
                c.coverage_root for c in wide.empty_coverages
            ),
            outcome=wide.outcome,
            span_disposition_records=wide.span_disposition_records,
            span_supersession=wide.span_supersession,
        ),
    )
    wide_violations = check_fragment_programme_claims(
        request,
        genesis,
        wide,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        source_bytes=payload,
    )
    assert FpcpCheckViolation.ATOM_TOTALITY in wide_violations
    assert FpcpCheckViolation.RESIDUAL_DROPPED in wide_violations
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_j1_span_commencement_lemma_or_honest_withhold() -> None:
    """§8 seals one grouping row; helpers and readiness stay false."""
    request, genesis, composition, account, payload = _span_native()
    lemma_rows = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id
        == FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
    ]
    assert len(lemma_rows) == 1
    row = lemma_rows[0]
    assert row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
    assert row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    temporal, _grouping = _pair(account, row.atom_id)
    assert temporal.disposition is (
        AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS
    )
    assert temporal.irrelevance_rule_id is None
    # H-LEMMA-OTHER: lemma on a non-commencement atom refuses.
    forged = _forge_relation(
        account,
        next(
            atom.atom_id
            for atom in account.coverage_atoms
            if atom.section_eid == "sec_1"
            and atom.channel is CoverageChannel.ELEMENT_TEXT
        ),
        GENESIS_GROUPING_DEPENDENCY_POPULATION,
        disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        rule_id=FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1,
    )
    assert FpcpCheckViolation.IRRELEVANCE_LEMMA in check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        source_bytes=payload,
    )
    # H-READY / H-HELPER: incomplete account stays false.
    assert (
        shared_exact_checked_account_ready(
            account,
            (),
            request,
            genesis,
            cut2_account_root=composition.cut2.account.account_root,
            ordered_contribution_keys=(
                composition.cut2.account.ordered_contribution_keys
            ),
        )
        is False
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    # Span profile is not the J3 readiness conjunct.
    import inspect

    predicate = inspect.getsource(shared_exact_checked_account_ready)
    assert "SPAN_DISPOSITION" not in predicate
    assert "span_disposition_v1" not in predicate


def test_j1_span_hostiles_fail_closed_and_no_second_parser() -> None:
    """Reachable §12 hostiles: missing writer, flat projection, second parser."""
    import inspect

    request, genesis, composition, _account, payload = _span_native()
    # Fail closed without writer contribution / bad bytes: residual stays.
    withheld = produce_fragment_programme_claims(
        request,
        genesis,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        profile_id=_SPAN_PROFILE,
        source_bytes=payload + b" ",
    )
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in withheld.named_residuals
    }
    assert withheld.span_supersession is None
    assert check_fragment_programme_claims(
        request,
        genesis,
        withheld,
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
        source_bytes=payload + b" ",
    ) == ()
    # H-RAVC-SECOND / H-SPAN-RIVAL: withdrawn names and second parser absent.
    source = inspect.getsource(fpcp_module)
    assert "project_inline_preserved_paragraph" not in source
    assert "ParagraphSourceSpan" not in source
    assert "check_regulated_action_validity_condition" in source
    # H-716 territorial residual is outside supersession set.
    request_716, genesis_716, composition_716 = _native_bundle("2024/716")
    span_716 = produce_fragment_programme_claims(
        request_716,
        genesis_716,
        cut2_account_root=composition_716.cut2.account.account_root,
        ordered_contribution_keys=(
            composition_716.cut2.account.ordered_contribution_keys
        ),
        profile_id=_SPAN_PROFILE,
    )
    assert RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5 in {
        row.residual_id for row in span_716.named_residuals
    }
    dropped_716 = replace(span_716, named_residuals=())
    assert FpcpCheckViolation.RESIDUAL_DROPPED in _check(
        request_716, genesis_716, composition_716, dropped_716
    )


# Span profile contract panel, consolidated from the standalone profile tests.

@pytest.fixture(scope="module")
def span_profile_native():
    request, genesis, composition = _native_composition("2023/127")
    cut2 = composition.cut2.account
    kwargs = dict(
        cut2_account_root=cut2.account_root,
        ordered_contribution_keys=cut2.ordered_contribution_keys,
    )
    result = fpcp_module.compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        **kwargs,
    )
    return request, genesis, composition, kwargs, result


def _span_profile_check(span_profile_native, account):
    request, genesis, _composition, kwargs, _result = span_profile_native
    return fpcp_module.check_fragment_programme_claims(request, genesis, account, **kwargs)


def _span_profile_reseal(account):
    return replace(account, account_root=fpcp_module._recomputed_account_root(account))


def _assert_span_profile_lemma_carriers(request, genesis, kwargs, account):
    """Every sealed lemma row has its whole-channel grouping conclusion."""
    rule_id = FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
    sealed = [row for row in account.atom_dispositions if row.irrelevance_rule_id == rule_id]
    records = [
        record for record in account.span_disposition_records
        if record.conclusion == "admitted_fixed_date_commencement_grouping_row"
    ]
    assert len(sealed) == len(records) == 1
    row, = sealed
    record, = records
    atom = next(atom for atom in account.coverage_atoms if atom.atom_id == row.atom_id)
    assert row.disposition is AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
    assert record.atom_id == row.atom_id
    assert record.relation_id == row.relation_id == GENESIS_GROUPING_DEPENDENCY_POPULATION
    assert record.grammar_id == rule_id
    assert record.terminal is fpcp_module.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
    assert (record.start, record.end) == (0, atom.text_length)
    assert not record.blocks_relation
    assert record.retained_classification is None
    # The lemma changes no temporal row, including on the territorial control.
    conjunction = produce_fragment_programme_claims(
        request, genesis,
        profile_id=FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
        **kwargs,
    )
    temporal = next(
        item for item in account.atom_dispositions
        if item.atom_id == row.atom_id and item.relation_id == TEMPORAL_APPLICABILITY_POPULATION
    )
    assert temporal == next(
        item for item in conjunction.atom_dispositions
        if item.atom_id == row.atom_id and item.relation_id == TEMPORAL_APPLICABILITY_POPULATION
    )
    forged = _span_profile_reseal(replace(
        account,
        span_disposition_records=tuple(item for item in account.span_disposition_records if item != record),
    ))
    violations = check_fragment_programme_claims(request, genesis, forged, **kwargs)
    assert FpcpCheckViolation.ATOM_TOTALITY in violations
    assert FpcpCheckViolation.ACCOUNT_ROOT not in violations


@pytest.mark.parametrize("foreign_first", [False, True])
def test_j1_span_profile_supersession_preserves_other_atom_residual(span_profile_native, foreign_first):
    """Synthetic second revision at the public FPCP waist, in both orders."""
    from lawvm.finland.enactment_genesis.request import revision_syntax_binding_root_for

    request, genesis, _composition, kwargs, _result = span_profile_native
    original = request.revision_syntax_bindings[0]
    foreign_revision = "rev:span-hostile-second-source"
    foreign = replace(
        original,
        revision_id=foreign_revision,
        binding_root=revision_syntax_binding_root_for(
            revision_id=foreign_revision,
            owned_bytes_digest=original.owned_bytes_digest,
            parser_freeze_policy_id=original.parser_freeze_policy_id,
            admission_root=original.admission.admission_root,
            syntax_root=original.syntax.syntax_root,
        ),
    )
    bindings = request.revision_syntax_bindings
    hostile = replace(request, revision_syntax_bindings=(foreign,) + bindings if foreign_first else bindings + (foreign,))
    result = compute_fragment_programme_claims(hostile, genesis, profile_id=_SPAN_PROFILE, **kwargs)
    assert result.check_violations == ()
    account = result.account
    assert account.span_supersession is not None
    assert account.span_supersession.atom_id == NATIVE_ATOM_ID
    foreign_row, = [
        row for row in account.atom_dispositions
        if row.atom_id.startswith(foreign_revision + "|")
        and row.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    ]
    assert foreign_row.disposition is AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE
    residual, = account.named_residuals
    assert residual.residual_id == RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1
    assert residual.atom_id == foreign_row.atom_id
    assert residual.relation_id == foreign_row.relation_id
    forged = _span_profile_reseal(replace(account, named_residuals=()))
    violations = check_fragment_programme_claims(hostile, genesis, forged, **kwargs)
    assert FpcpCheckViolation.RESIDUAL_DROPPED in violations
    assert FpcpCheckViolation.ACCOUNT_ROOT not in violations


def test_j1_span_profile_native_successor_accounts_three_channels_and_one_lemma(span_profile_native):
    request, genesis, _composition, kwargs, result = span_profile_native
    account = result.account
    assert result.check_violations == ()
    assert account.profile_id == fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION
    assert account.outcome is fpcp_module.FragmentProgrammeClaimOutcome.WITHHELD
    _assert_span_profile_lemma_carriers(request, genesis, kwargs, account)
    assert not account.named_residuals
    assert account.span_supersession is not None
    assert (account.span_supersession.start, account.span_supersession.end) == (161, 303)
    assert account.span_supersession.atom_id == NATIVE_ATOM_ID
    rows = [row for row in account.atom_dispositions if row.disposition.value == "relation_span_accounted"]
    assert len(rows) == 6  # host, term, tail, independently on both relations
    assert len({row.atom_id for row in rows}) == 3
    lemmas = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == fpcp_module.FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
    ]
    assert len(lemmas) == 1
    assert lemmas[0].relation_id == fpcp_module.GENESIS_GROUPING_DEPENDENCY_POPULATION
    assert not fpcp_module.shared_exact_checked_account_ready(account, (), request, genesis, **kwargs)
    for relation in (fpcp_module.TEMPORAL_APPLICABILITY_POPULATION, fpcp_module.GENESIS_GROUPING_DEPENDENCY_POPULATION):
        tail = sorted(
            (
                row
                for row in account.span_disposition_records
                if row.atom_id == NATIVE_ATOM_ID and row.relation_id == relation
            ),
            key=lambda row: row.start,
        )
        assert [(row.start, row.end) for row in tail] == [
            (0, 24),
            (24, 25),
            (25, 160),
            (160, 161),
            (161, 303),
            (303, 332),
        ]
        assert tail[-1].role == "layout_whitespace"
        assert tail[-1].conclusion == "layout_only"
        assert not tail[-1].blocks_relation
        assert fpcp_module._blocking_disposition_count(account, relation) > 0
    retained = [row for row in account.span_disposition_records if row.retained_classification is not None]
    assert len(retained) == 1
    assert retained[0].relation_id == fpcp_module.TEMPORAL_APPLICABILITY_POPULATION
    assert (retained[0].start, retained[0].end) == (161, 303)


@pytest.mark.parametrize(
    "mutation", ["gap", "overlap", "tail_residual", "wrong_conclusion", "wide_supersession", "omit_supersession"]
)
def test_j1_span_profile_resealed_span_forgery_rejected(span_profile_native, mutation):
    account = span_profile_native[-1].account
    records = list(account.span_disposition_records)
    index = next(i for i, row in enumerate(records) if row.atom_id == NATIVE_ATOM_ID and row.start == 303)
    if mutation == "gap":
        records.pop(index)
    elif mutation == "overlap":
        records[index] = replace(records[index], start=302)
    elif mutation == "tail_residual":
        records[index] = replace(
            records[index],
            conclusion="remaining_residual",
            terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
            blocks_relation=True,
        )
    elif mutation == "wrong_conclusion":
        records[index] = replace(records[index], conclusion="retained_regulated_action_condition")
    elif mutation == "wide_supersession":
        account = replace(account, span_supersession=replace(account.span_supersession, start=0, end=332))
    else:
        account = replace(account, span_supersession=None)
    forged = _span_profile_reseal(replace(account, span_disposition_records=tuple(records)))
    violations = _span_profile_check(span_profile_native, forged)
    assert fpcp_module.FpcpCheckViolation.ATOM_TOTALITY in violations
    if mutation in {"wide_supersession", "omit_supersession"}:
        assert fpcp_module.FpcpCheckViolation.RESIDUAL_DROPPED in violations


@pytest.mark.parametrize(
    "profile",
    [
        fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
        fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
        fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
    ],
)
def test_j1_span_profile_old_profiles_keep_residual_and_reject_span_authority(span_profile_native, profile):
    request, genesis, _composition, kwargs, result = span_profile_native
    old = fpcp_module.produce_fragment_programme_claims(request, genesis, profile_id=profile, **kwargs)
    assert _span_profile_check(span_profile_native, old) == ()
    assert old.span_disposition_records == () and old.span_supersession is None
    assert all(
        row.disposition is not fpcp_module.AtomDispositionKind.RELATION_SPAN_ACCOUNTED
        for row in old.atom_dispositions
    )
    assert fpcp_module.RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {row.residual_id for row in old.named_residuals}
    forged = _span_profile_reseal(replace(old, named_residuals=(), span_supersession=result.account.span_supersession))
    assert fpcp_module.FpcpCheckViolation.RESIDUAL_DROPPED in _span_profile_check(span_profile_native, forged)
    # The new enum is an explicit successor crosswalk, not old-profile authority.
    rows = list(old.atom_dispositions)
    index = next(i for i, row in enumerate(rows) if row.atom_id == NATIVE_ATOM_ID)
    rows[index] = replace(
        rows[index], disposition=fpcp_module.AtomDispositionKind.RELATION_SPAN_ACCOUNTED
    )
    foreign_kind = _reseal_account_dispositions(old, tuple(rows))
    assert fpcp_module.FpcpCheckViolation.ATOM_TOTALITY in _span_profile_check(span_profile_native, foreign_kind)
    # Even an empty span domain must leave the old root preimage unchanged.
    assert (
        fpcp_module._recomputed_account_root(
            replace(
                old,
                span_disposition_records=result.account.span_disposition_records,
                span_supersession=result.account.span_supersession,
            )
        )
        == old.account_root
    )


def test_j1_span_profile_missing_writer_fails_closed_through_compute(span_profile_native, monkeypatch):
    request, genesis, _composition, kwargs, _result = span_profile_native
    monkeypatch.setattr(fpcp_module, "_completeness_account_for_span_inputs", lambda _raw: None)
    result = fpcp_module.compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        **kwargs,
    )
    assert result.check_violations == ()
    _assert_span_profile_lemma_carriers(request, genesis, kwargs, result.account)
    assert result.account.span_supersession is None
    assert fpcp_module.RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in result.account.named_residuals
    }
    assert result.account.outcome is fpcp_module.FragmentProgrammeClaimOutcome.WITHHELD


def test_j1_span_profile_span_disposition_missing_recomputed_supersession_requires_residual(span_profile_native, monkeypatch):
    request, genesis, _composition, kwargs, original = span_profile_native
    monkeypatch.setattr(fpcp_module, "_recompute_sentence3_supersession", lambda **_kwargs: None)
    result = fpcp_module.compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        **kwargs,
    )
    assert result.check_violations == ()
    assert result.account.span_supersession is None
    assert fpcp_module.RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in result.account.named_residuals
    }
    # A stored span_profile_native record cannot replace the missing checker recomputation.
    forged = _span_profile_reseal(replace(
        result.account,
        named_residuals=(),
        span_supersession=original.account.span_supersession,
    ))
    violations = _span_profile_check(span_profile_native, forged)
    assert fpcp_module.FpcpCheckViolation.ATOM_TOTALITY in violations
    assert fpcp_module.FpcpCheckViolation.RESIDUAL_DROPPED in violations
    assert fpcp_module.FpcpCheckViolation.ACCOUNT_ROOT not in violations


def test_j1_span_profile_span_disposition_missing_host_never_certifies_the_tail(span_profile_native, monkeypatch):
    request, genesis, _composition, kwargs, original = span_profile_native
    host_id = next(
        row.atom_id for row in original.account.span_disposition_records
        if row.role == "inline_definition_host"
    )
    reconstruct = fpcp_module.reconstruct_coverage_atoms
    monkeypatch.setattr(
        fpcp_module,
        "reconstruct_coverage_atoms",
        lambda request: tuple(atom for atom in reconstruct(request) if atom.atom_id != host_id),
    )
    result = fpcp_module.compute_fragment_programme_claims(
        request, genesis,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        **kwargs,
    )
    assert result.check_violations == ()
    assert result.account.span_supersession is None
    assert all(
        row.disposition is not fpcp_module.AtomDispositionKind.RELATION_SPAN_ACCOUNTED
        for row in result.account.atom_dispositions
    )
    assert fpcp_module.RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in result.account.named_residuals
    }


def test_j1_span_profile_unchecked_families_have_honest_records(span_profile_native):
    account = span_profile_native[-1].account
    records = {
        (row.atom_id, row.relation_id): row
        for row in account.span_disposition_records
        if row.role == "remaining_residual"
    }
    blocking = [row for row in account.atom_dispositions if row.disposition in fpcp_module._BLOCKING_ATOM_DISPOSITIONS]
    assert blocking
    for row in blocking:
        record = records[(row.atom_id, row.relation_id)]
        assert record.conclusion == "remaining_residual"
        assert record.grammar_id == ""
        assert record.retained_classification is None
        assert record.blocks_relation


@pytest.mark.parametrize("seam", ["bind_inline_source_spans", "rebind_inline_source_condition", "channel_rebind"])
def test_j1_span_profile_failed_writer_or_byte_rebind_never_seals_atoms(span_profile_native, monkeypatch, seam):
    request, genesis, _composition, kwargs, _result = span_profile_native
    if seam == "channel_rebind":
        atom_text = fpcp_module._atom_text
        monkeypatch.setattr(
            fpcp_module, "_atom_text",
            lambda request, atom: atom_text(request, atom) + (" " if atom.atom_id == NATIVE_ATOM_ID else ""),
        )
    else:
        monkeypatch.setattr(fpcp_module, seam, lambda *_args: None)
    result = fpcp_module.compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        **kwargs,
    )
    assert result.check_violations == ()
    _assert_span_profile_lemma_carriers(request, genesis, kwargs, result.account)
    assert result.account.span_supersession is None
    assert all(row.disposition.value != "relation_span_accounted" for row in result.account.atom_dispositions)
    assert fpcp_module.RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in result.account.named_residuals
    }


@pytest.mark.parametrize("scope", ["host", "tail", "temporal", "heading", "signature"])
def test_j1_span_profile_lemma_citation_on_other_row_rejected(span_profile_native, scope):
    request, _genesis, _composition, _kwargs, result = span_profile_native
    account = result.account
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    if scope in {"host", "tail"}:
        role = "inline_definition_host" if scope == "host" else "regulated_action_condition"
        target = next(record.atom_id for record in account.span_disposition_records if record.role == role)
        relation = fpcp_module.GENESIS_GROUPING_DEPENDENCY_POPULATION
    elif scope == "temporal":
        target = next(
            row.atom_id
            for row in account.atom_dispositions
            if row.irrelevance_rule_id == fpcp_module.FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1
        )
        relation = fpcp_module.TEMPORAL_APPLICABILITY_POPULATION
    else:
        target = next(
            atom.atom_id
            for atom in account.coverage_atoms
            if fpcp_module._atom_text(request, atom).strip() == ("Voimaantulo" if scope == "heading" else "Helsingissä 26.1.2023")
        )
        relation = fpcp_module.GENESIS_GROUPING_DEPENDENCY_POPULATION
    changed = []
    for row in account.atom_dispositions:
        if row.atom_id == target and row.relation_id == relation:
            row = replace(
                row,
                disposition=fpcp_module.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
                irrelevance_rule_id=fpcp_module.FPCP_IRREL_GROUPING_ADMITTED_FIXED_DATE_COMMENCEMENT_V1,
                residual_id=None,
                consumed_span_start=None,
                consumed_span_end=None,
            )
            row = replace(
                row,
                witness_root=fpcp_module.atom_disposition_witness_root_for(
                    atom_id=row.atom_id,
                    relation_id=row.relation_id,
                    disposition=row.disposition,
                    irrelevance_rule_id=row.irrelevance_rule_id,
                    residual_id=None,
                    consumed_span_start=None,
                    consumed_span_end=None,
                ),
            )
        changed.append(row)
    assert atoms[target].text_length > 0
    forged = replace(
        account,
        atom_dispositions=tuple(changed),
        coverage_account_root=fpcp_module.coverage_account_root_for(
            atom_roots=tuple(atom.atom_root for atom in account.coverage_atoms),
            disposition_witness_roots=tuple(row.witness_root for row in changed),
        ),
    )
    assert fpcp_module.FpcpCheckViolation.IRRELEVANCE_LEMMA in _span_profile_check(span_profile_native, _span_profile_reseal(forged))


def test_j1_span_profile_territorial_adverse_remains_required():
    request, genesis, composition = _native_composition("2024/716")
    kwargs = dict(
        cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys,
    )
    result = fpcp_module.compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        **kwargs,
    )
    assert result.check_violations == ()
    _assert_span_profile_lemma_carriers(request, genesis, kwargs, result.account)
    assert result.account.span_supersession is None
    assert fpcp_module.RESIDUAL_UNRECOVERED_TERRITORIAL_APPLICABILITY_SEC_5 in {
        row.residual_id for row in result.account.named_residuals
    }
    forged = _span_profile_reseal(replace(result.account, named_residuals=()))
    assert fpcp_module.FpcpCheckViolation.RESIDUAL_DROPPED in fpcp_module.check_fragment_programme_claims(
        request, genesis, forged, **kwargs
    )


# ---------------------------------------------------------------------------
# Original grant-parameter grid evidence: source → J4 → FPCP receiver.
# No native programme/readiness/emission claim follows from these local rows.
# ---------------------------------------------------------------------------


def _make_table_panel():
    request, genesis, composition, baseline, raw = _span_native()
    computation = compute_fragment_programme_claims(
        request, genesis, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE,
        source_bytes=raw,
    )
    assert computation.check_violations == ()
    return request, genesis, composition, baseline, computation.account, raw


@pytest.fixture(scope="module")
def table_panel():
    # Archive absence is an assertion/INCOMPLETE, never a green skipped proof.
    return _make_table_panel()


def _table_check(panel, account, **kwargs):
    request, genesis, _composition, baseline, _successor, raw = panel
    return check_fragment_programme_claims(
        request, genesis, account, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=kwargs.pop("source_bytes", raw), **kwargs,
    )


def _table_reseal_account(account, **changes):
    changed = replace(account, **changes)
    coverage = coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in changed.coverage_atoms),
        disposition_witness_roots=tuple(r.witness_root for r in changed.atom_dispositions),
    )
    changed = replace(changed, coverage_account_root=coverage)
    return replace(changed, account_root=fpcp_module._recomputed_account_root(changed))


def _table_reseal_extension(extension, candidate=None, receipt=None):
    candidate = extension.candidate if candidate is None else candidate
    receipt = extension.checker_receipt if receipt is None else receipt
    # Recompute *all* supplied hashes, including the checker subject, to show
    # integrity/resealing cannot repair a false source or semantic premise.
    receipt = replace(receipt, checker_subject_root=fpcp_module._grid_commitments(candidate).checker_subject_root)
    return fpcp_module.seal_grid_evidence_extension(candidate, receipt)


def test_table_native_positive_and_retained_conditions(table_panel):
    import hashlib

    request, genesis, composition, baseline, successor, raw = table_panel
    assert hashlib.sha256(raw).hexdigest() == fpcp_module._GRID_SOURCE_SHA256
    assert baseline.account_root == "sha256:d2d1025fe2f1176a111059ebeada9603b11ea214bc0c2cdd256fe03f3c347352"
    assert _table_check(table_panel, baseline) == ()
    assert _table_check(table_panel, successor) == ()
    assert successor.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert len(successor.coverage_atoms) == len(baseline.coverage_atoms) == 396
    assert tuple(e.candidate.section_eid for e in successor.table_extensions) == ("sec_6", "sec_7")
    bindings = tuple(b for e in successor.table_extensions for b in e.candidate.bindings)
    assert len(bindings) == 22
    assert sum(b.empty_kind == "actual_empty" for b in bindings) == 3
    assert sum(b.empty_kind == "nonempty" for b in bindings) == 19
    repeated = tuple(b for b in bindings if b.text == "149")
    assert len(repeated) == len({b.atom_id for b in repeated}) == 2
    assert repeated[0].text_digest == repeated[1].text_digest
    assert [(b.row_index, b.cell_index) for b in repeated] == [(3, 3), (4, 3)]
    assert tuple(b.text for b in bindings if "%" in b.text) == ("100\u00a0%", "90\u00a0%", "80\u00a0%")
    for extension, association_count in zip(successor.table_extensions, (4, 3), strict=True):
        candidate = extension.candidate
        assert len(candidate.meaning.associations) == association_count
        assert all(e.owner_or_residual_id == _SPAN_PROFILE for e in candidate.ledger if e.disposition == "other_owner")
        assert candidate.meaning.grant_modality == "may_grant"
        assert candidate.meaning.subject == "natural_constraint_compensation"
        assert tuple(r.source_text for r in candidate.meaning.roles) == tuple(b.text for b in candidate.bindings if b.text)
        assert all(b.start == 0 and b.end == b.text_length == len(b.text) for b in candidate.bindings)
        assert all(r.result == "verified" and not r.diagnostics and r.expected_records_root for r in extension.checker_receipt.relation_results)
        for decision, conclusion in zip(candidate.decisions, ("no_temporal_occurrence", "no_fragment_member_edge"), strict=True):
            assert all(r.conclusion == conclusion and not r.blocks_relation and r.retained_classification is None for r in decision.records)
            assert tuple(r.atom_id for r in decision.records) == tuple(b.atom_id for b in candidate.bindings if b.text)
    assert successor.named_residuals == baseline.named_residuals
    assert successor.span_supersession == baseline.span_supersession
    _assert_helpers_literal_false(request, genesis, composition.cut2)
    assert not shared_exact_checked_account_ready(
        successor, (), request, genesis, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )


def test_table_full_crosswalk_and_complete_spans(table_panel):
    request, _genesis, _composition, baseline, successor, _raw = table_panel
    crosswalk = fpcp_module.table_evidence_crosswalk(request, baseline, successor)
    assert len(crosswalk.rows) == 792
    assert len({(r.revision_id, r.atom_id, r.relation_id) for r in crosswalk.rows}) == len(crosswalk.rows)
    changed = tuple(r for r in crosswalk.rows if r.transition == "checked_grid_successor")
    assert len(changed) == 38
    for row in changed:
        assert row.baseline_disposition.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        assert row.successor_disposition.disposition is AtomDispositionKind.RELATION_SPAN_ACCOUNTED
        assert len(row.baseline_span_records) == len(row.successor_span_records) == 1
        old, new = row.baseline_span_records[0], row.successor_span_records[0]
        assert old.terminal is fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL
        assert new.terminal is fpcp_module.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED
        assert old.start == new.start == 0 and old.end == new.end > 0
        assert all((row.source_binding_root, row.meaning_root, row.producer_decision_root, row.checker_root))
    unchanged = tuple(r for r in crosswalk.rows if r.transition == "unchanged")
    assert len(unchanged) == 754
    assert any(len(r.baseline_span_records) > 1 for r in unchanged)
    for row in unchanged:
        assert row.baseline_disposition == row.successor_disposition
        assert row.baseline_span_records == row.successor_span_records
        assert row.baseline_witness_root == row.successor_witness_root
        assert (row.source_binding_root, row.meaning_root, row.producer_decision_root, row.checker_root) == (None,) * 4
    # Every nonempty span-covered channel is a total disjoint partition.
    atoms = {a.atom_id: a for a in successor.coverage_atoms}
    for row in crosswalk.rows:
        spans = row.successor_span_records
        if spans:
            assert spans[0].start == 0 and spans[-1].end == atoms[row.atom_id].text_length
            spatial = sorted(spans, key=lambda span: span.start)
            assert all(a.end == b.start for a, b in zip(spatial, spatial[1:], strict=False))
    projection = fpcp_module.table_evidence_crosswalk_projection(crosswalk)
    projected_rows = projection["rows"]
    assert isinstance(projected_rows, list) and len(projected_rows) == 792


def test_table_checker_independent_of_producer_success(table_panel, monkeypatch):
    _request, _genesis, _composition, _baseline, successor, _raw = table_panel

    def forbidden(*args, **kwargs):
        raise AssertionError("checker re-entered table producer")

    monkeypatch.setattr(fpcp_module, "_producer_grid_meaning", forbidden)
    monkeypatch.setattr(fpcp_module, "_producer_grid_decisions", forbidden)
    original_produce = fpcp_module.produce_fragment_programme_claims

    def forbid_table_producer(*args, **kwargs):
        if kwargs.get("profile_id") == fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE:
            raise AssertionError("checker re-entered table producer")
        # Mandatory canonical J4 computation internally builds the /first
        # source-denominator fragment. It does not decide table relations.
        return original_produce(*args, **kwargs)

    monkeypatch.setattr(fpcp_module, "produce_fragment_programme_claims", forbid_table_producer)
    assert _table_check(table_panel, successor) == ()


@pytest.mark.parametrize("section", (0, 1))
@pytest.mark.parametrize("attack", ("association", "role_text", "role_binding", "omit_role", "variant", "modality"))
def test_table_resealed_meaning_rejected_at_receiving(table_panel, section, attack):
    *_, successor, _raw = table_panel
    extension = successor.table_extensions[section]
    candidate = extension.candidate
    meaning = candidate.meaning
    roles = list(meaning.roles)
    if attack == "association":
        associations = list(meaning.associations)
        if section == 0:
            associations[0] = replace(associations[0], amount_role_id=associations[-1].amount_role_id)
        else:
            associations[0] = replace(associations[0], share_role_id=associations[-1].share_role_id)
        meaning = replace(meaning, associations=tuple(associations))
    elif attack == "role_text":
        roles[-1] = replace(roles[-1], source_text="100\u00a0%" if section else "68")
        meaning = replace(meaning, roles=tuple(roles))
    elif attack == "role_binding":
        roles[-1] = replace(roles[-1], binding_atom_id=roles[-2].binding_atom_id)
        meaning = replace(meaning, roles=tuple(roles))
    elif attack == "omit_role":
        meaning = replace(meaning, roles=meaning.roles[:-1])
    elif attack == "variant":
        meaning = replace(meaning, variant="area_share" if section == 0 else "area_financing_amount")
    else:
        # Valid JSON/typed discriminator but a false source assertion.
        roles[0] = replace(roles[0], source_text="Luonnonhaittakorvausta on myönnettävä")
        meaning = replace(meaning, roles=tuple(roles))
    candidate = replace(candidate, meaning=meaning)
    forged = _table_reseal_extension(extension, candidate)
    extensions = list(successor.table_extensions)
    extensions[section] = forged
    account = _table_reseal_account(successor, table_extensions=tuple(extensions))
    violations = _table_check(table_panel, account)
    assert violations[:3] == (FpcpCheckViolation.TABLE_SEMANTIC_MISMATCH, FpcpCheckViolation.TABLE_RELATION_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    assert FpcpCheckViolation.ATOM_TOTALITY in violations


@pytest.mark.parametrize("attack", ("overlap", "omitted", "duplicate", "wrong_conclusion", "cross_relation", "other_atom"))
@pytest.mark.parametrize("relation", (0, 1))
def test_table_relation_specific_forgery_and_all_or_nothing(table_panel, attack, relation):
    request, genesis, _composition, baseline, successor, raw = table_panel
    extension = successor.table_extensions[0]
    decisions = list(extension.candidate.decisions)
    decision = decisions[relation]
    records = list(decision.records)
    if attack == "overlap":
        records[-1] = replace(records[-1], start=1)
    elif attack == "omitted":
        records.pop()
    elif attack == "duplicate":
        records.append(records[-1])
    elif attack == "wrong_conclusion":
        records[-1] = replace(records[-1], conclusion="no_fragment_member_edge" if relation == 0 else "no_temporal_occurrence")
    elif attack == "cross_relation":
        records[-1] = decisions[1 - relation].records[-1]
    else:
        records[-1] = replace(records[-1], atom_id=baseline.coverage_atoms[0].atom_id)
    decisions[relation] = replace(decision, records=tuple(records))
    candidate = replace(extension.candidate, decisions=tuple(decisions))
    checked = fpcp_module.check_grant_grid_candidate(request, genesis, baseline, candidate, cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw)
    assert checked.relation_results[relation].diagnostics == (
        fpcp_module.GridDiagnosticV1.RELATION_MISMATCH, fpcp_module.GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF,
    )
    assert checked.relation_results[1 - relation].result == "verified"
    # Receipt law admits the unaffected relation, but no subset of the failed
    # grid/relation; every actual baseline row for that relation stays blocking.
    assert checked.receipt is not None
    sealed = fpcp_module.seal_grid_evidence_extension(candidate, checked.receipt)
    honest = fpcp_module._table_successor_account(request, genesis, baseline, (sealed,), checked.expected_decisions)
    affected = {b.atom_id for b in candidate.bindings if b.text}
    assert all(r.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE for r in honest.atom_dispositions if r.atom_id in affected and r.relation_id == decision.relation_id)
    violations = _table_check(table_panel, honest)
    assert violations[:2] == (FpcpCheckViolation.TABLE_RELATION_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)


@pytest.mark.parametrize("root_field", ("selected_read_root", "exact_topology_root", "baseline_account_root", "j4_completeness_account_root", "request_root"))
def test_table_substituted_subject_root_is_not_cured_by_resealing(table_panel, root_field):
    *_, successor, _raw = table_panel
    extension = successor.table_extensions[0]
    candidate = replace(extension.candidate, subject=replace(extension.candidate.subject, **{root_field: "sha256:" + "0" * 64}))
    account = _table_reseal_account(successor, table_extensions=(_table_reseal_extension(extension, candidate), successor.table_extensions[1]))
    assert _table_check(table_panel, account)[:3] == (FpcpCheckViolation.SUBJECT_MISMATCH, FpcpCheckViolation.TABLE_RELATION_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)


def test_table_combined_diagnostics_are_dependency_aware_and_ordered(table_panel):
    request, genesis, _composition, baseline, successor, raw = table_panel
    candidate = successor.table_extensions[0].candidate
    meaning = replace(candidate.meaning, associations=tuple(reversed(candidate.meaning.associations)))
    stale = replace(candidate, subject=replace(candidate.subject, j4_completeness_account_root="sha256:" + "0" * 64), meaning=meaning)
    checked = fpcp_module.check_grant_grid_candidate(request, genesis, baseline, stale, cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw)
    for result in checked.relation_results:
        assert result.diagnostics == (
            fpcp_module.GridDiagnosticV1.SOURCE_BINDING_MISMATCH,
            fpcp_module.GridDiagnosticV1.SEMANTIC_MISMATCH,
            fpcp_module.GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF,
        )
        assert result.result == "violation" and result.expected_records_root is None
    assert checked.violations == (FpcpCheckViolation.SUBJECT_MISMATCH, FpcpCheckViolation.TABLE_SEMANTIC_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    # Missing ≠ substituted: no fabricated receipt root on invalid typed input.
    missing = replace(candidate, subject=replace(candidate.subject, j4_completeness_account_root=None))
    malformed = fpcp_module.check_grant_grid_candidate(request, genesis, baseline, missing, cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw)
    assert malformed.receipt is None
    assert malformed.relation_results[0].diagnostics == (fpcp_module.GridDiagnosticV1.EVIDENCE_MALFORMED, fpcp_module.GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF)


@pytest.mark.parametrize("attack", ("result", "expected_root", "cross_relation", "root", "checker_version"))
def test_table_receipt_forgery_full_receiver_rejects(table_panel, attack):
    *_, successor, _raw = table_panel
    extension = successor.table_extensions[0]
    results = list(extension.checker_receipt.relation_results)
    if attack == "result":
        results[0] = replace(results[0], result="unsupported", expected_records_root=None)
    elif attack == "expected_root":
        results[0] = replace(results[0], expected_records_root="sha256:" + "0" * 64)
    elif attack == "cross_relation":
        results[0] = results[1]
    if attack == "root":
        forged = replace(extension, checker_root="sha256:" + "0" * 64)
    elif attack == "checker_version":
        forged = _table_reseal_extension(extension, receipt=replace(extension.checker_receipt, checker_version="unknown"))
    else:
        forged = _table_reseal_extension(extension, receipt=replace(extension.checker_receipt, relation_results=tuple(results)))
    account = _table_reseal_account(successor, table_extensions=(forged, successor.table_extensions[1]))
    violations = _table_check(table_panel, account)
    expected = FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED if attack in ("checker_version", "result") else FpcpCheckViolation.TABLE_RELATION_MISMATCH
    assert violations[0] is expected
    assert FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF in violations


@pytest.mark.parametrize("attack", ("drop_extension", "duplicate_extension", "reorder_extensions", "drop_atom", "duplicate_atom", "drop_row", "duplicate_row", "drop_span", "duplicate_span", "supersession"))
def test_table_total_population_and_full_account_conservation(table_panel, attack):
    *_, successor, _raw = table_panel
    changes = {}
    if attack == "drop_extension":
        changes["table_extensions"] = successor.table_extensions[1:]
    elif attack == "duplicate_extension":
        changes["table_extensions"] = successor.table_extensions + successor.table_extensions[:1]
    elif attack == "reorder_extensions":
        changes["table_extensions"] = tuple(reversed(successor.table_extensions))
    elif attack == "drop_atom":
        changes["coverage_atoms"] = successor.coverage_atoms[:-1]
    elif attack == "duplicate_atom":
        changes["coverage_atoms"] = successor.coverage_atoms + successor.coverage_atoms[:1]
    elif attack == "drop_row":
        changes["atom_dispositions"] = successor.atom_dispositions[:-1]
    elif attack == "duplicate_row":
        changes["atom_dispositions"] = successor.atom_dispositions + successor.atom_dispositions[:1]
    elif attack == "drop_span":
        changes["span_disposition_records"] = successor.span_disposition_records[:-1]
    elif attack == "duplicate_span":
        changes["span_disposition_records"] = successor.span_disposition_records + successor.span_disposition_records[:1]
    elif attack == "supersession":
        changes["span_supersession"] = None
    else:
        changes["named_residuals"] = ()
    forged = _table_reseal_account(successor, **changes)
    violations = _table_check(table_panel, forged)
    assert violations
    if attack == "drop_extension":
        assert FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF in violations


@pytest.mark.parametrize("attack", ("nbsp", "tail", "attribute", "child", "sibling", "lead_in", "header", "empty_missing", "empty_whitespace", "swap_percentage", "time", "member"))
def test_table_actual_changed_sources_stay_honest_residual_through_pipeline(table_panel, attack):
    from tests.test_fi_enactment_genesis import _closed_bss
    from tests.test_fi_enactment_genesis_witnesses import _genesis_for_produced_bss
    import hashlib

    *_rest, raw = table_panel
    text = raw.decode()
    if attack == "nbsp":
        text = text.replace("90\u00a0%", "90 %")
    elif attack == "tail":
        text = text.replace("<p>68</p>", "<p>68</p>tail")
    elif attack == "attribute":
        text = text.replace("<p>68</p>", '<p extra="yes">68</p>')
    elif attack == "child":
        text = text.replace("<p>68</p>", "<p>6<i>8</i></p>")
    elif attack == "sibling":
        text = text.replace("<p>68</p>", "<p>68</p><p>extra</p>")
    elif attack == "lead_in":
        text = text.replace("<p>" + fpcp_module._GRID_MANIFESTS[0].lead_in + "</p>", "")
    elif attack == "header":
        text = text.replace("EU-osarahoitteinen luonnonhaittakorvaus", "")
    elif attack == "empty_missing":
        text = text.replace("<p/>", "", 1)
    elif attack == "empty_whitespace":
        text = text.replace("<p/>", "<p> </p>", 1)
    elif attack == "swap_percentage":
        text = text.replace("100\u00a0%", "swap").replace("90\u00a0%", "100\u00a0%").replace("swap", "90\u00a0%")
    elif attack == "time":
        text = text.replace("<p>68</p>", "<p>68 voimassa 1.1.2024 asti</p>")
    else:
        text = text.replace("<p>68</p>", "<p>68; 6 ja 7 § tulevat voimaan yhdessä</p>")
    changed_raw = text.encode()
    assert changed_raw != raw, f"adverse source mutation was not live: {attack}"
    revision = "rev:farchive:2023/127:" + hashlib.sha256(changed_raw).hexdigest()[:16]
    bss, _, _ = _closed_bss(payload=changed_raw, revision_id=revision)
    request, genesis = _genesis_for_produced_bss(bss, changed_raw, revision)
    composition = compute_finland_body_fragment_composition(request, observation_genesis=genesis)
    cut2_root = composition.cut2.account.account_root
    contribution_keys = composition.cut2.account.ordered_contribution_keys
    account = produce_fragment_programme_claims(request, genesis, profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE, cut2_account_root=cut2_root, ordered_contribution_keys=contribution_keys, source_bytes=changed_raw)
    baseline = produce_fragment_programme_claims(request, genesis, profile_id=_SPAN_PROFILE, cut2_account_root=cut2_root, ordered_contribution_keys=contribution_keys, source_bytes=changed_raw)
    assert account.table_extensions == ()
    assert account.coverage_atoms == baseline.coverage_atoms
    assert account.atom_dispositions == baseline.atom_dispositions
    assert account.span_disposition_records == baseline.span_disposition_records
    assert account.named_residuals == baseline.named_residuals
    assert check_fragment_programme_claims(request, genesis, account, cut2_account_root=cut2_root, ordered_contribution_keys=contribution_keys, source_bytes=changed_raw) == ()
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    assert check_fragment_programme_claims(
        missing, genesis, account, cut2_account_root=cut2_root,
        ordered_contribution_keys=contribution_keys) == ()
    if baseline.named_residuals:
        dropped = _table_reseal_account(account, named_residuals=())
        assert FpcpCheckViolation.RESIDUAL_DROPPED in check_fragment_programme_claims(
            request, genesis, dropped, cut2_account_root=cut2_root,
            ordered_contribution_keys=contribution_keys, source_bytes=changed_raw,
        )
        assert FpcpCheckViolation.RESIDUAL_DROPPED in check_fragment_programme_claims(
            missing, genesis, dropped, cut2_account_root=cut2_root,
            ordered_contribution_keys=contribution_keys)
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert any(r.disposition is AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE for r in account.atom_dispositions)
    if attack == "sibling":
        assert len(account.coverage_atoms) == 398
        crosswalk = fpcp_module.table_evidence_crosswalk(request, baseline, account)
        assert len(crosswalk.rows) == 796
        assert len({(r.revision_id, r.atom_id, r.relation_id) for r in crosswalk.rows}) == 796
        assert crosswalk.source_sha256 == hashlib.sha256(changed_raw).hexdigest()
        native = table_panel[4].table_extensions[0].candidate.subject
        assert crosswalk.source_sha256 != native.source_sha256
        assert crosswalk.selected_read_root != native.selected_read_root
        assert crosswalk.exact_topology_root == request.bound_topology_root
        assert all(r.transition == "unchanged" and r.baseline_disposition == r.successor_disposition
                   and r.baseline_span_records == r.successor_span_records
                   and (r.source_binding_root, r.meaning_root, r.producer_decision_root, r.checker_root) == (None,) * 4
                   for r in crosswalk.rows)
        assert fpcp_module.check_table_evidence_crosswalk(request, genesis, baseline, account, crosswalk, source_bytes=changed_raw) == ()
    # Old favorable evidence presented to this actual changed-source receiver
    # must fail; fresh/resealed hashes cannot widen the exact source domain.
    forged = _table_reseal_account(account, table_extensions=table_panel[4].table_extensions)
    violations = check_fragment_programme_claims(request, genesis, forged, cut2_account_root=cut2_root, ordered_contribution_keys=contribution_keys, source_bytes=changed_raw)
    assert FpcpCheckViolation.SUBJECT_MISMATCH in violations
    assert FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF in violations


@pytest.mark.parametrize("attack", ("missing_binding", "merge_149", "revision", "empty_whitespace", "ledger_missing", "ledger_null", "ledger_attribute", "ledger_order"))
def test_table_source_bindings_and_ledger_are_exhaustive(table_panel, attack):
    request, genesis, _composition, baseline, successor, raw = table_panel
    extension = successor.table_extensions[0]
    candidate = extension.candidate
    bindings = list(candidate.bindings)
    ledger = list(candidate.ledger)
    if attack == "missing_binding":
        bindings.pop()
    elif attack == "merge_149":
        indices = [i for i, b in enumerate(bindings) if b.text == "149"]
        # No duplicate typed IDs: keep the last atom ID but forge its occurrence.
        bindings[indices[-1]] = replace(bindings[indices[-1]], paragraph_occurrence_id=bindings[indices[0]].paragraph_occurrence_id)
    elif attack == "revision":
        bindings[-1] = replace(bindings[-1], revision_id="rev:farchive:2026/87:forged")
    elif attack == "empty_whitespace":
        empty = next(i for i, b in enumerate(bindings) if b.empty_kind == "actual_empty")
        bindings[empty] = replace(bindings[empty], text=" ", empty_kind="nonempty", text_length=1, end=1)
    elif attack == "ledger_missing":
        ledger.pop()
    elif attack == "ledger_null":
        index = next(i for i, e in enumerate(ledger) if e.text is None)
        ledger[index] = replace(ledger[index], text="")
    elif attack == "ledger_attribute":
        ledger[-1] = replace(ledger[-1], attributes=ledger[-1].attributes + (fpcp_module.AttributeV1("extra", "yes"),))
    else:
        ledger.reverse()
    candidate = replace(candidate, bindings=tuple(bindings), ledger=tuple(ledger))
    checked = fpcp_module.check_grant_grid_candidate(request, genesis, baseline, candidate, cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw)
    diagnostics = (fpcp_module.GridDiagnosticV1.SOURCE_BINDING_MISMATCH,)
    if attack == "merge_149":
        diagnostics = (fpcp_module.GridDiagnosticV1.EVIDENCE_MALFORMED, *diagnostics)
        assert checked.receipt is None
    elif attack in ("missing_binding", "empty_whitespace", "revision", "ledger_missing", "ledger_order"):
        # These fields already contradict the retained graph, before actual
        # source comparison. Missing/changed bindings also contradict roles.
        diagnostics = (fpcp_module.GridDiagnosticV1.EVIDENCE_MALFORMED, *diagnostics)
        if attack in ("missing_binding", "empty_whitespace"):
            diagnostics += (fpcp_module.GridDiagnosticV1.SEMANTIC_MISMATCH, fpcp_module.GridDiagnosticV1.RELATION_MISMATCH)
        assert checked.receipt is not None
    assert checked.relation_results[0].diagnostics == (*diagnostics, fpcp_module.GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF)
    forged = _table_reseal_extension(extension, candidate)
    violations = _table_check(table_panel, _table_reseal_account(successor, table_extensions=(forged, successor.table_extensions[1])))
    if attack == "merge_149":
        assert violations[:3] == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED, FpcpCheckViolation.SUBJECT_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    elif attack in ("missing_binding", "empty_whitespace", "revision", "ledger_missing", "ledger_order"):
        expected = (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED, FpcpCheckViolation.SUBJECT_MISMATCH)
        if attack in ("missing_binding", "empty_whitespace"):
            expected += (FpcpCheckViolation.TABLE_SEMANTIC_MISMATCH,)
        assert violations[:len(expected) + 2] == (*expected, FpcpCheckViolation.TABLE_RELATION_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    else:
        assert violations[:3] == (FpcpCheckViolation.SUBJECT_MISMATCH, FpcpCheckViolation.TABLE_RELATION_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)


def test_table_source_unavailable_favorable_rejects_and_honest_unsupported_conserves(table_panel):
    request, genesis, _composition, baseline, successor, _raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    # Explicit keyword arguments below keep the semantic call boundary typed.
    forged_violations = check_fragment_programme_claims(
        missing, genesis, successor, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )
    assert FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF in forged_violations
    dependencies = fpcp_module._grid_dependencies(missing, None, None)
    assert dependencies.source_bytes is None and dependencies.j4 is None
    with pytest.raises(fpcp_module.GridSourceUnavailableError, match="INCOMPLETE"):
        compute_fragment_programme_claims(
            missing, genesis, cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            profile_id=successor.profile_id,
        )
    candidate = successor.table_extensions[0].candidate
    blocking = tuple(replace(d, records=tuple(
        replace(r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL, blocks_relation=True, conclusion="remaining_residual", grammar_id="")
        for r in d.records
    )) for d in candidate.decisions)
    candidate = replace(candidate, decisions=blocking)
    check = fpcp_module._check_grid_candidate(missing, None, candidate, dependencies)
    assert all(r.result == "unsupported" and r.diagnostics == (fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,) and r.expected_records_root is None for r in check.relation_results)
    assert check.violations == () and check.expected_decisions == () and check.receipt is not None
    extension = fpcp_module.seal_grid_evidence_extension(candidate, check.receipt)
    honest = fpcp_module._table_successor_account(missing, genesis, baseline, (extension,), ())
    assert honest.atom_dispositions == baseline.atom_dispositions
    assert honest.named_residuals == baseline.named_residuals
    assert honest.span_disposition_records == baseline.span_disposition_records
    assert honest.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert check_fragment_programme_claims(
        missing, genesis, honest, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    ) == ()


@pytest.mark.parametrize("attack", ("unknown_key", "j4_missing", "j4_kind", "unknown_variant", "unknown_version", "duplicate_binding", "duplicate_ledger", "duplicate_role", "float", "boolean_integer", "duplicate_key", "depth", "oversize", "oversize_integer", "nan", "truncated"))
def test_table_closed_decoder_rejects_without_fabricating_receipt(table_panel, attack):
    import json

    extension = table_panel[4].table_extensions[0]
    projected = fpcp_module.grid_evidence_extension_projection(extension)
    payload = json.dumps(projected, ensure_ascii=False).encode()
    assert fpcp_module.decode_grid_evidence_extension_v1(payload).evidence == extension
    # Local disposable JSON manipulation exercises the untrusted wire boundary.
    data = json.loads(payload)
    if attack == "unknown_key":
        data["surplus"] = True
    elif attack == "j4_missing":
        del data["candidate"]["subject"]["j4_completeness_account_root"]
    elif attack == "j4_kind":
        data["candidate"]["subject"]["j4_commitment_kind"] = "root"
    elif attack == "unknown_variant":
        data["candidate"]["meaning"]["variant"] = "temporal_grid"
    elif attack == "unknown_version":
        data["version"] = "unknown"
    elif attack == "duplicate_binding":
        data["candidate"]["bindings"].append(data["candidate"]["bindings"][-1])
    elif attack == "duplicate_ledger":
        data["candidate"]["ledger"].append(data["candidate"]["ledger"][-1])
    elif attack == "duplicate_role":
        data["candidate"]["meaning"]["roles"].append(data["candidate"]["meaning"]["roles"][-1])
    elif attack == "float":
        data["candidate"]["bindings"][0]["start"] = 0.0
    elif attack == "boolean_integer":
        data["candidate"]["bindings"][0]["start"] = False
    elif attack == "duplicate_key":
        payload = b'{"version":"duplicate",' + payload[1:]
    elif attack == "depth":
        payload = b"[" * 40 + b"0" + b"]" * 40
    elif attack == "oversize":
        payload = b" " * 2_000_001
    elif attack == "oversize_integer":
        payload = b'{"version":' + b"1" * 5000 + b"}"
    elif attack == "nan":
        payload = b'{"version":NaN}'
    else:
        payload = payload[:-1]
    if attack in ("unknown_key", "j4_missing", "j4_kind", "unknown_variant", "unknown_version", "duplicate_binding", "duplicate_ledger", "duplicate_role", "float", "boolean_integer"):
        payload = json.dumps(data, ensure_ascii=False).encode()
    decoded = fpcp_module.decode_grid_evidence_extension_v1(payload)
    assert decoded.evidence is None
    assert decoded.violations == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)


@pytest.mark.parametrize("attack", ("duplicate_key", "missing_key", "truncate_multispan", "wrong_witness", "wrong_account_root"))
def test_table_crosswalk_checker_rejects_population_and_preimage_loss(table_panel, attack):
    request, genesis, _composition, baseline, successor, raw = table_panel
    crosswalk = fpcp_module.table_evidence_crosswalk(request, baseline, successor)
    rows = list(crosswalk.rows)
    if attack == "duplicate_key":
        rows.append(rows[0])
    elif attack == "missing_key":
        rows.pop()
    elif attack == "truncate_multispan":
        index = next(i for i, r in enumerate(rows) if len(r.baseline_span_records) > 1)
        rows[index] = replace(rows[index], baseline_span_records=rows[index].baseline_span_records[:1])
    elif attack == "wrong_witness":
        rows[0] = replace(rows[0], baseline_witness_root="sha256:" + "0" * 64)
    else:
        crosswalk = replace(crosswalk, successor_account_root=baseline.account_root)
    crosswalk = replace(crosswalk, rows=tuple(rows))
    assert fpcp_module.check_table_evidence_crosswalk(request, genesis, baseline, successor, crosswalk, source_bytes=raw) == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)


@pytest.mark.parametrize("profile", (
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
    FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
    "fi_fragment_programme_claim_population_v1/span_table_evidence",
))
def test_table_historical_profiles_reject_extension_and_unknown_does_not_opt_in(table_panel, profile):
    request, genesis, composition, baseline, successor, raw = table_panel
    account = produce_fragment_programme_claims(
        request, genesis, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys, profile_id=profile, source_bytes=raw,
    )
    historical_roots = {
        'fi_fragment_programme_claim_population_v1/first': 'sha256:eed1973ea2d725397063af61510c6b77ad3aa77afa2607b40d775b159712d79b',
        'fi_fragment_programme_claim_population_v1/a2_f9_premises_v1': 'sha256:0c7e54cb8f88daec4282f96131613a082a0e68d9b92a092e91c5dba173377325',
        'fi_fragment_programme_claim_population_v1/a2_j2_grouping_section_label_v1': 'sha256:dbc51c4c3c0b5f6bcd25a46505b2efd0d1488003de1cb1bc816cfd37f2700234',
        'fi_fragment_programme_claim_population_v1/a2_f9_j2_profile_conjunction_v1': 'sha256:090bf062ac21cf699dfd6b444bb99598e26e50afdd90a1c1262637f0e6c1b39d',
        'fi_fragment_programme_claim_population_v1/span_disposition_v1': 'sha256:d2d1025fe2f1176a111059ebeada9603b11ea214bc0c2cdd256fe03f3c347352',
    }
    assert account.account_root == historical_roots[account.profile_id]
    assert account.table_extensions == ()
    assert account.profile_id == (profile if profile != "fi_fragment_programme_claim_population_v1/span_table_evidence" else FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST)
    assert _table_check(table_panel, account) == ()
    forged = replace(account, table_extensions=successor.table_extensions)
    assert FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED in _table_check(table_panel, forged)
    with pytest.raises(ValueError, match="fpcp_table_evidence_malformed"):
        # The old constructor may not silently omit extension input.
        fragment_programme_claim_account_root_for(
            profile_id=account.profile_id, work_id=account.work_id,
            bound_bss_claim_root=account.bound_bss_claim_root, bound_bss_source_set_root=account.bound_bss_source_set_root,
            int_p_bank_root=account.int_p_bank_root, cut2_account_root=account.cut2_account_root,
            ordered_contribution_keys=account.ordered_contribution_keys,
            occurrence_evidence_roots=tuple(o.occurrence_evidence_root for o in account.temporal_occurrences),
            member_summary_roots=tuple(b.summary_evidence_root for b in account.member_bundles),
            attachment_evidence_root=None if account.act_level_attachment is None else account.act_level_attachment.attachment_evidence_root,
            grouping_disposition=account.grouping.disposition, grouping_evidence_root=account.grouping.grouping_evidence_root,
            residual_roots=tuple(r.residual_root for r in account.named_residuals), coverage_account_root=account.coverage_account_root,
            empty_coverage_roots=tuple(c.coverage_root for c in account.empty_coverages), outcome=account.outcome,
            span_disposition_records=account.span_disposition_records, span_supersession=account.span_supersession,
            table_extensions=successor.table_extensions,
        )
    assert _helpers_on(request, genesis, composition, replace(composition.fpcp, account=forged, profile_id=forged.profile_id)) == (False, False)


def test_table_composition_entry_and_checker_reentry_keep_j3_boundary(table_panel):
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        _build_expected_cut4_commitment, _successor_profile_account,
    )

    request, genesis, composition, baseline, successor, _raw = table_panel
    opted = _opted(request, genesis, successor.profile_id)
    assert opted.fpcp.account.profile_id == FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    _assert_cut4_missing_semantics(opted)
    computation = replace(composition.fpcp, account=successor, profile_id=successor.profile_id)
    assert _helpers_on(request, genesis, composition, computation) == (False, False)
    assert _successor_profile_account(computation) is None
    # Fabricate a favorable cut-4 commitment through the existing synthetic
    # J3 positive control, then try checker re-entry with the table successor.
    # This is a rejection drill, never a native PRODUCED assertion.
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    _outcome, commitment = _build_expected_cut4_commitment(
        request, genesis, composition.cut2, composition.cut3, checked_account=synthetic,
    )
    assert commitment is not None
    assert _check_projected(request, genesis, composition, commitment, computation)
    assert successor.account_root != baseline.account_root


def test_table_successor_account_commits_complete_inherited_payload(table_panel):
    from lawvm.substrate.roots import leaf_hash

    account = table_panel[4]
    supersession = account.span_supersession
    assert supersession is not None
    supersession_root = leaf_hash("fi.fpcp.span_supersession", {
        "superseded_residual_id": supersession.superseded_residual_id,
        "relation_id": supersession.relation_id, "atom_id": supersession.atom_id,
        "start": supersession.start, "end": supersession.end,
        "grammar_id": supersession.grammar_id, "terminal_id": supersession.terminal_id,
        "retained_classification": supersession.retained_classification,
    })
    records_root = leaf_hash("fi.fpcp.span_disposition_records.v2", {"records": [
        {"atom_id": r.atom_id, "relation_id": r.relation_id, "start": r.start, "end": r.end,
         "role": r.role, "grammar_id": r.grammar_id, "terminal": str(r.terminal),
         "conclusion": r.conclusion, "retained_classification": r.retained_classification,
         "blocks_relation": r.blocks_relation}
        for r in account.span_disposition_records
    ]})
    # Explicit complete preimage, independently of the account constructor's
    # profile dispatch. In particular both inherited span keys must survive.
    expected = leaf_hash("fi.fpcp.account.table_evidence.v1", {
        "profile_id": account.profile_id, "work_id": account.work_id,
        "bound_bss_claim_root": account.bound_bss_claim_root,
        "bound_bss_source_set_root": account.bound_bss_source_set_root,
        "int_p_bank_root": account.int_p_bank_root, "cut2_account_root": account.cut2_account_root,
        "ordered_contribution_keys": list(account.ordered_contribution_keys),
        "occurrence_evidence_roots": [o.occurrence_evidence_root for o in account.temporal_occurrences],
        "member_summary_roots": [b.summary_evidence_root for b in account.member_bundles],
        "attachment_evidence_root": None if account.act_level_attachment is None else account.act_level_attachment.attachment_evidence_root,
        "grouping_disposition": str(account.grouping.disposition),
        "grouping_evidence_root": account.grouping.grouping_evidence_root,
        "residual_roots": [r.residual_root for r in account.named_residuals],
        "coverage_account_root": account.coverage_account_root,
        "empty_coverage_roots": [c.coverage_root for c in account.empty_coverages],
        "outcome": str(account.outcome), "span_disposition_records_root": records_root,
        "span_supersession_root": supersession_root,
        "table_extension_roots": [e.extension_root for e in account.table_extensions],
    })
    assert expected == account.account_root == "sha256:b8447f6e88b7101208f05605bc6623bd6af5c94209fe69838607b40a8574b424"


def test_table_forged_producer_cannot_discharge_receiver_rows(table_panel, monkeypatch):
    request, genesis, _composition, baseline, _successor, raw = table_panel
    original = fpcp_module._producer_grid_meaning

    def forge(view, manifest):
        meaning = original(view, manifest)
        return replace(meaning, roles=(replace(meaning.roles[0], source_text="false grant permission"),) + meaning.roles[1:])

    monkeypatch.setattr(fpcp_module, "_producer_grid_meaning", forge)
    result = compute_fragment_programme_claims(
        request, genesis, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        profile_id=fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE,
        source_bytes=raw,
    )
    assert result.check_violations == (FpcpCheckViolation.TABLE_SEMANTIC_MISMATCH, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    assert result.account.atom_dispositions == baseline.atom_dispositions
    assert result.account.span_disposition_records == baseline.span_disposition_records
    assert result.account.outcome is FragmentProgrammeClaimOutcome.WITHHELD


def test_table_unavailable_never_accepts_favorable_receipt_rows_or_outcome(table_panel):
    request, genesis, _composition, baseline, successor, _raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    # Elide the span evidence and extension too: readable favorable rows still
    # cannot acquire proof merely because the checker cannot reconstruct source.
    elided = _table_reseal_account(successor, span_disposition_records=(), table_extensions=())
    assert FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF in check_fragment_programme_claims(
        missing, genesis, elided, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )
    unsupported = _table_reseal_account(baseline, profile_id=successor.profile_id, outcome=FragmentProgrammeClaimOutcome.PRODUCED)
    violations = check_fragment_programme_claims(missing, genesis, unsupported,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys)
    assert violations == (FpcpCheckViolation.ACCOUNT_ROOT, FpcpCheckViolation.OUTCOME_INCONSISTENT, FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)
    candidate = successor.table_extensions[0].candidate
    candidate = replace(candidate, decisions=tuple(replace(d, records=()) for d in candidate.decisions))
    fake_receipt = _table_reseal_extension(successor.table_extensions[0], candidate)
    account = _table_reseal_account(baseline, profile_id=successor.profile_id, table_extensions=(fake_receipt,))
    assert FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF in check_fragment_programme_claims(
        missing, genesis, account, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )


@pytest.mark.parametrize("disposition", (
    AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
    AtomDispositionKind.COMPLETELY_CONSUMED_BY_ADMITTED_PRODUCTIONS,
    AtomDispositionKind.RELATION_SPAN_ACCOUNTED,
))
def test_table_unavailable_relabelled_favorable_rows_reject(table_panel, disposition):
    request, genesis, _composition, baseline, successor, _raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    grid_ids = {b.atom_id for e in successor.table_extensions for b in e.candidate.bindings if b.text}
    rows = tuple(fpcp_module._rewrite_disposition_row(
        r, disposition=disposition, irrelevance_rule_id=FPCP_IRREL_EMPTY_CHANNEL_V1,
        residual_id=None, consumed_span_start=None, consumed_span_end=None,
        retained_classification=None,
    ) if r.atom_id in grid_ids else r for r in baseline.atom_dispositions)
    assert sum(r.atom_id in grid_ids for r in rows) == 38
    forged = _table_reseal_account(baseline, profile_id=successor.profile_id,
                                  atom_dispositions=rows, span_disposition_records=())
    violations = check_fragment_programme_claims(missing, genesis, forged,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys)
    assert FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF in violations


@pytest.mark.parametrize("attack", ("erase_population", "subject", "drop_row", "duplicate_row", "witness", "coverage_account_root", "account_root", "drop_bundle"))
def test_table_unavailable_independent_account_obligations(table_panel, attack):
    request, genesis, _composition, baseline, successor, _raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    honest = _table_reseal_account(baseline, profile_id=successor.profile_id)
    assert check_fragment_programme_claims(missing, genesis, honest,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys) == ()
    if attack == "erase_population":
        forged = _table_reseal_account(honest, coverage_atoms=(), atom_dispositions=(),
            span_disposition_records=(), named_residuals=(), member_bundles=())
        expected = FpcpCheckViolation.HORIZON_MISMATCH
    elif attack == "subject":
        forged = _table_reseal_account(honest, work_id="2026/87")
        expected = FpcpCheckViolation.SUBJECT_MISMATCH
    elif attack in ("drop_row", "duplicate_row"):
        rows = honest.atom_dispositions[:-1] if attack == "drop_row" else (*honest.atom_dispositions, honest.atom_dispositions[-1])
        forged = _table_reseal_account(honest, atom_dispositions=rows)
        expected = FpcpCheckViolation.ATOM_TOTALITY
    elif attack == "witness":
        rows = (replace(honest.atom_dispositions[0], witness_root="sha256:" + "0" * 64), *honest.atom_dispositions[1:])
        forged = _table_reseal_account(honest, atom_dispositions=rows)
        expected = FpcpCheckViolation.ATOM_TOTALITY
    elif attack == "drop_bundle":
        forged = _table_reseal_account(honest, member_bundles=())
        expected = FpcpCheckViolation.MEMBER_COMPOSITION
    else:
        forged = replace(honest, **{attack: "sha256:" + "0" * 64})
        expected = FpcpCheckViolation.ACCOUNT_ROOT
    violations = check_fragment_programme_claims(missing, genesis, forged,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys)
    assert expected in violations


@pytest.mark.parametrize("attack", ("date_preimage", "nonempty_heading"))
def test_table_unavailable_inherited_source_obligations(table_panel, attack):
    request, genesis, _composition, baseline, positive, raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    honest = fpcp_module._table_successor_account(request, genesis, baseline, (), ())

    def check(account, *, available):
        return check_fragment_programme_claims(
            request if available else missing, genesis, account,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=raw if available else None,
        )

    assert check(honest, available=False) == check(honest, available=True) == ()
    if attack == "date_preimage":
        occurrence = honest.temporal_occurrences[0]
        forged = replace(honest, temporal_occurrences=(replace(
            occurrence, payload=replace(occurrence.payload, calendar_date="2099-01-01")),
            *honest.temporal_occurrences[1:]))
        expected = FpcpCheckViolation.ACCOUNT_ROOT
    else:
        atoms = {a.atom_id: a for a in honest.coverage_atoms}
        row = next(r for r in honest.atom_dispositions
                   if atoms[r.atom_id].section_eid == "sec_2"
                   and atoms[r.atom_id].text_length
                   and r.disposition in fpcp_module._BLOCKING_ATOM_DISPOSITIONS)
        assert fpcp_module._atom_text(request, atoms[row.atom_id]) == "Korvausalueet"
        bad = fpcp_module._rewrite_disposition_row(
            row, disposition=AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
            irrelevance_rule_id=FPCP_IRREL_EMPTY_CHANNEL_V1, residual_id=None,
            consumed_span_start=None, consumed_span_end=None, retained_classification=None)
        forged = fpcp_module._assemble_fpcp_account(
            request, genesis, cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys,
            active_profile=positive.profile_id, atoms=honest.coverage_atoms,
            occurrences=list(honest.temporal_occurrences),
            dispositions=[bad if r == row else r for r in honest.atom_dispositions],
            residuals=list(honest.named_residuals), span_records=honest.span_disposition_records,
            span_supersession=honest.span_supersession)
        expected = FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF
    assert expected in check(forged, available=True)
    assert expected in check(forged, available=False)


@pytest.mark.parametrize("attack", ("reverse_inline", "move_inline_after_residual", "move_residual_into_inline"))
def test_table_retained_inline_order_and_placement(table_panel, attack):
    request, genesis, _composition, baseline, _positive, raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    honest = fpcp_module._table_successor_account(request, genesis, baseline, (), ())
    binding = fpcp_module._unavailable_inline_span_binding(missing)
    assert binding is not None
    units = {s.syntax_unit_id for s in binding.contribution.spans}
    atoms = {a.atom_id: a for a in honest.coverage_atoms}
    records = list(honest.span_disposition_records)
    indices = [i for i, r in enumerate(records) if atoms[r.atom_id].unit_id in units]
    assert len(indices) == 16
    assert indices == list(range(16))
    if attack == "reverse_inline":
        for index, record in zip(indices, reversed([records[i] for i in indices]), strict=True):
            records[index] = record
    elif attack == "move_inline_after_residual":
        records.append(records.pop(0))
    else:
        records.insert(1, records.pop(indices[-1] + 1))
    assert set(records) == set(honest.span_disposition_records)
    forged = _table_reseal_account(honest, span_disposition_records=tuple(records))
    for req, source in ((missing, None), (request, raw)):
        assert check_fragment_programme_claims(req, genesis, honest,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=source) == ()
        assert FpcpCheckViolation.ATOM_TOTALITY in check_fragment_programme_claims(req, genesis, forged,
            cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=source)


@pytest.mark.parametrize("attack", (
    "occurrence_omitted", "occurrence_duplicated", "occurrence_id", "occurrence_witness",
    "date_resealed", "atom_preimage", "blocking_row", "row_order", "retained_classification",
    "inline_missing_span", "inline_duplicate_span", "inline_overlap", "inline_bounds",
    "inline_terminal", "inline_false_layout", "inline_grammar", "inline_conclusion",
    "inline_retention", "foreign_span_relation", "unrelated_span",
    "supersession_bounds", "supersession_atom", "supersession_record_missing",
    "residual_added", "bundle_preimage", "attachment_preimage", "grouping_preimage",
    "empty_coverage_added", "outcome",
))
def test_table_unavailable_retained_obligation_audit(table_panel, attack):
    request, genesis, _composition, baseline, positive, raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    honest = fpcp_module._table_successor_account(request, genesis, baseline, (), ())
    assert check_fragment_programme_claims(
        missing, genesis, honest, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys) == ()
    changes = {}
    if attack.startswith("occurrence") or attack == "date_resealed":
        occurrence = honest.temporal_occurrences[0]
        if attack == "occurrence_omitted":
            changes["temporal_occurrences"] = ()
        elif attack == "occurrence_duplicated":
            changes["temporal_occurrences"] = (occurrence, occurrence)
        else:
            if attack == "occurrence_id":
                occurrence = replace(occurrence, occurrence_id="foreign_occurrence")
            elif attack == "occurrence_witness":
                occurrence = replace(occurrence, syntax_witness=replace(occurrence.syntax_witness, char_span_end=1))
            else:
                occurrence = replace(occurrence, payload=replace(occurrence.payload, calendar_date="2099-01-01"))
                occurrence = replace(occurrence, occurrence_evidence_root=fpcp_module.occurrence_evidence_root_for(
                    construction_family_id=occurrence.construction_family_id, expression_kind=occurrence.expression_kind,
                    calendar_date=occurrence.payload.calendar_date, temporal_qualifier=occurrence.payload.temporal_qualifier,
                    binding_kind=occurrence.target_binding.kind, provision_ref=occurrence.target_binding.provision_ref,
                    syntax_witness=occurrence.syntax_witness, disposition=occurrence.disposition))
            changes["temporal_occurrences"] = (occurrence,)
    elif attack == "atom_preimage":
        changes["coverage_atoms"] = (replace(honest.coverage_atoms[0], text_length=999), *honest.coverage_atoms[1:])
    elif attack == "row_order":
        changes["atom_dispositions"] = tuple(reversed(honest.atom_dispositions))
    elif attack in ("blocking_row", "retained_classification"):
        index = next(i for i, r in enumerate(honest.atom_dispositions)
                     if r.disposition in fpcp_module._BLOCKING_ATOM_DISPOSITIONS)
        rows = list(honest.atom_dispositions)
        row = rows[index]
        rows[index] = fpcp_module._rewrite_disposition_row(
            row, disposition=AtomDispositionKind.RESIDUAL_OUTSIDE_PROFILE if attack == "blocking_row" else row.disposition,
            irrelevance_rule_id=row.irrelevance_rule_id, residual_id=row.residual_id,
            consumed_span_start=row.consumed_span_start, consumed_span_end=row.consumed_span_end,
            retained_classification="false_retention" if attack == "retained_classification" else row.retained_classification)
        changes["atom_dispositions"] = tuple(rows)
    elif attack.startswith("inline_") or attack in ("foreign_span_relation", "unrelated_span", "supersession_record_missing"):
        records = list(honest.span_disposition_records)
        index = next(i for i, r in enumerate(records) if r.role == "regulated_action_condition"
                     and r.relation_id == TEMPORAL_APPLICABILITY_POPULATION)
        record = records[index]
        if attack in ("inline_missing_span", "supersession_record_missing"):
            del records[index]
        elif attack == "inline_duplicate_span":
            records.insert(index, record)
        elif attack == "inline_overlap":
            records[index] = replace(record, start=record.start - 1)
        elif attack == "inline_bounds":
            records[index] = replace(record, end=9999)
        elif attack == "inline_terminal":
            records[index] = replace(record, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL)
        elif attack == "inline_false_layout":
            records[index] = replace(record, terminal=fpcp_module.SpanDispositionTerminal.LAYOUT_ONLY)
        elif attack == "inline_grammar":
            records[index] = replace(record, grammar_id="unknown_grammar")
        elif attack == "inline_conclusion":
            records[index] = replace(record, conclusion="no_temporal_occurrence")
        elif attack == "inline_retention":
            records[index] = replace(record, retained_classification="false_retention")
        elif attack == "foreign_span_relation":
            records[index] = replace(record, relation_id="foreign_relation")
        else:
            records.append(replace(record, atom_id=honest.coverage_atoms[0].atom_id))
        changes["span_disposition_records"] = tuple(records)
    elif attack.startswith("supersession"):
        assert honest.span_supersession is not None
        changes["span_supersession"] = replace(
            honest.span_supersession, **({"start": 0} if attack == "supersession_bounds" else {"atom_id": honest.coverage_atoms[0].atom_id}))
    elif attack == "residual_added":
        changes["named_residuals"] = (fpcp_module.NamedResidualRow(
            "foreign_residual", TEMPORAL_APPLICABILITY_POPULATION, None, None,
            AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE, "sha256:" + "0" * 64),)
    elif attack == "bundle_preimage":
        changes["member_bundles"] = (replace(honest.member_bundles[0], bound_occurrence_ids=()), *honest.member_bundles[1:])
    elif attack == "attachment_preimage":
        assert honest.act_level_attachment is not None
        changes["act_level_attachment"] = replace(honest.act_level_attachment, attached_occurrence_ids=())
    elif attack == "grouping_preimage":
        changes["grouping"] = replace(honest.grouping, grouping_evidence_root="sha256:" + "0" * 64)
    elif attack == "empty_coverage_added":
        changes["empty_coverages"] = (fpcp_module.EmptyClaimEvidenceCoverage(
            TEMPORAL_APPLICABILITY_POPULATION, fpcp_module.FPCP_EMPTY_NA_EQUIVALENCE_V1,
            honest.coverage_account_root, 0, 0, "sha256:" + "0" * 64),)
    else:
        changes["outcome"] = FragmentProgrammeClaimOutcome.CONTRADICTED
    forged = _table_reseal_account(honest, **changes)
    if attack.startswith("occurrence") or attack == "date_resealed":
        expected = FpcpCheckViolation.OCCURRENCE_PAYLOAD
    elif attack == "atom_preimage":
        expected = FpcpCheckViolation.HORIZON_MISMATCH
    elif attack.startswith("supersession") or attack == "residual_added":
        expected = FpcpCheckViolation.RESIDUAL_DROPPED
    elif attack == "bundle_preimage":
        expected = FpcpCheckViolation.MEMBER_COMPOSITION
    elif attack == "attachment_preimage":
        expected = FpcpCheckViolation.ATTACHMENT_MISMATCH
    elif attack in ("grouping_preimage", "empty_coverage_added"):
        expected = FpcpCheckViolation.EMPTY_COVERAGE_FORGED
    elif attack == "outcome":
        expected = FpcpCheckViolation.OUTCOME_INCONSISTENT
    else:
        expected = FpcpCheckViolation.ATOM_TOTALITY
    for req, source in ((missing, None), (request, raw)):
        violations = check_fragment_programme_claims(
            req, genesis, forged, cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=source)
        assert (expected if source is None else FpcpCheckViolation.ACCOUNT_ROOT) in violations
        assert not shared_exact_checked_account_ready(
            forged, violations, req, genesis, cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys)
    assert positive.outcome is FragmentProgrammeClaimOutcome.WITHHELD


@pytest.mark.parametrize("available", (False, True))
@pytest.mark.parametrize("population", ("single", "ordered", "duplicate", "reversed"))
def test_table_extension_population_independent_of_positive_proof(table_panel, available, population):
    request, genesis, _composition, baseline, positive, raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    req = request if available else missing
    dependencies = fpcp_module._grid_dependencies(req, raw if available else None, None)
    extensions = []
    for original in positive.table_extensions:
        candidate = replace(original.candidate, decisions=tuple(replace(d, records=tuple(replace(
            r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
            blocks_relation=True, conclusion="remaining_residual", grammar_id="")
            for r in d.records)) for d in original.candidate.decisions))
        checked = fpcp_module._check_grid_candidate(req, baseline if available else None, candidate, dependencies)
        assert checked.receipt is not None and checked.expected_decisions == ()
        if not available:
            assert all(r.result == "unsupported" for r in checked.relation_results)
        extensions.append(fpcp_module.seal_grid_evidence_extension(candidate, checked.receipt))
    if population == "single":
        extensions = extensions[:1]
    elif population == "duplicate":
        extensions = [extensions[0], extensions[0]]
    elif population == "reversed":
        extensions.reverse()
    account = fpcp_module._table_successor_account(request, genesis, baseline, tuple(extensions), ())
    violations = check_fragment_programme_claims(
        req, genesis, account, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw if available else None)
    malformed = FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED
    assert (malformed in violations) == (population in ("duplicate", "reversed"))
    if not available and population in ("single", "ordered"):
        assert violations == ()


def test_table_stale_subject_does_not_skip_independent_relation_mismatch(table_panel):
    request, genesis, _composition, baseline, successor, raw = table_panel
    candidate = successor.table_extensions[0].candidate
    decisions = (replace(candidate.decisions[0], records=candidate.decisions[0].records[:-1]), candidate.decisions[1])
    stale = replace(candidate, subject=replace(candidate.subject, j4_completeness_account_root="sha256:" + "0" * 64), decisions=decisions)
    checked = fpcp_module.check_grant_grid_candidate(request, genesis, baseline, stale,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw)
    diagnostic = fpcp_module.GridDiagnosticV1
    assert checked.relation_results[0].diagnostics == (
        diagnostic.SOURCE_BINDING_MISMATCH, diagnostic.RELATION_MISMATCH, diagnostic.FAVORABLE_WITHOUT_PROOF)
    assert checked.relation_results[1].diagnostics == (diagnostic.SOURCE_BINDING_MISMATCH, diagnostic.FAVORABLE_WITHOUT_PROOF)
    assert checked.expected_decisions == () and checked.receipt is not None
    extension = fpcp_module.seal_grid_evidence_extension(stale, checked.receipt)
    account = fpcp_module._table_successor_account(request, genesis, baseline, (extension,), ())
    assert _table_check(table_panel, account) == (
        FpcpCheckViolation.SUBJECT_MISMATCH, FpcpCheckViolation.TABLE_RELATION_MISMATCH,
        FpcpCheckViolation.TABLE_FAVORABLE_WITHOUT_PROOF)


@pytest.mark.parametrize("attack", (
    "reverse_decisions", "duplicate_decision", "unregistered_rule", "swapped_rule",
    "cross_relation", "duplicate_record", "reverse_records", "omit_record",
    "reversed_interval", "oversized_end", "partial_interval", "empty_record",
    "foreign_atom", "empty_atom", "blocking_grammar", "blocking_conclusion",
    "blocking_terminal", "blocking_retention", "unknown_role", "mixed_outcome",
    "binding_start", "binding_end", "binding_length", "binding_empty_kind",
    "duplicate_binding", "duplicate_channel", "duplicate_paragraph", "rule_version",
))
def test_table_source_independent_decision_envelope(table_panel, attack):
    import json

    request, genesis, _composition, baseline, positive, raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    candidate = positive.table_extensions[0].candidate
    candidate = replace(candidate, decisions=tuple(replace(d, records=tuple(
        replace(r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
                blocks_relation=True, conclusion="remaining_residual", grammar_id="")
        for r in d.records)) for d in candidate.decisions))
    dependencies = fpcp_module._grid_dependencies(missing, None, None)
    honest_check = fpcp_module._check_grid_candidate(missing, None, candidate, dependencies)
    assert honest_check.receipt is not None
    assert all(r.result == "unsupported" and r.diagnostics == (fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,)
               and r.expected_records_root is None for r in honest_check.relation_results)
    honest_extension = fpcp_module.seal_grid_evidence_extension(candidate, honest_check.receipt)
    honest_account = fpcp_module._table_successor_account(request, genesis, baseline, (honest_extension,), ())
    assert check_fragment_programme_claims(missing, genesis, honest_account,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys) == ()
    assert fpcp_module.decode_grid_evidence_extension_v1(json.dumps(
        fpcp_module.grid_evidence_extension_projection(honest_extension)).encode()).evidence == honest_extension

    decisions = list(candidate.decisions)
    records = list(decisions[0].records)
    bindings = list(candidate.bindings)
    record = records[0]
    if attack == "reverse_decisions":
        decisions.reverse()
    elif attack == "duplicate_decision":
        decisions[1] = decisions[0]
    elif attack in ("unregistered_rule", "swapped_rule", "rule_version"):
        decisions[0] = replace(decisions[0], **(
            {"rule_version": 2} if attack == "rule_version" else
            {"rule_id": "unregistered_rule" if attack == "unregistered_rule" else decisions[1].rule_id}))
    elif attack.startswith("binding_") or attack in ("duplicate_binding", "duplicate_channel", "duplicate_paragraph"):
        if attack == "duplicate_binding":
            bindings.append(bindings[0])
        elif attack == "duplicate_channel":
            bindings[1] = replace(bindings[1], unit_id=bindings[0].unit_id)
        elif attack == "duplicate_paragraph":
            bindings[1] = replace(bindings[1], paragraph_occurrence_id=bindings[0].paragraph_occurrence_id)
        else:
            bindings[0] = replace(bindings[0], **{
                "binding_start": {"start": 1}, "binding_end": {"end": bindings[0].end + 1},
                "binding_length": {"text_length": bindings[0].text_length + 1},
                "binding_empty_kind": {"empty_kind": "actual_empty"},
            }[attack])
    else:
        if attack == "cross_relation":
            records = list(decisions[1].records)
        elif attack == "duplicate_record":
            records.append(record)
        elif attack == "reverse_records":
            records.reverse()
        elif attack == "omit_record":
            records.pop()
        elif attack == "mixed_outcome":
            records[0] = positive.table_extensions[0].candidate.decisions[0].records[0]
        else:
            records[0] = replace(record, **{
                "reversed_interval": {"start": 2, "end": 1},
                "oversized_end": {"end": 999999}, "partial_interval": {"start": 1},
                "empty_record": {"end": 0}, "foreign_atom": {"atom_id": "foreign_atom"},
                "empty_atom": {"atom_id": next(b.atom_id for b in bindings if not b.text)},
                "blocking_grammar": {"grammar_id": candidate.grammar_id},
                "blocking_conclusion": {"conclusion": "no_temporal_occurrence"},
                "blocking_terminal": {"terminal": fpcp_module.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED},
                "blocking_retention": {"retained_classification": "foreign_classification"},
                "unknown_role": {"role": "unregistered_role"},
            }[attack])
        decisions[0] = replace(decisions[0], records=tuple(records))
    candidate = replace(candidate, bindings=tuple(bindings), decisions=tuple(decisions))
    checked = fpcp_module._check_grid_candidate(missing, None, candidate, dependencies)
    malformed = attack.startswith("binding_") or attack in (
        "duplicate_binding", "duplicate_channel", "duplicate_paragraph", "rule_version")
    if malformed:
        assert checked.receipt is None
        assert checked.violations == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
    else:
        assert checked.receipt is not None
        affected = {0, 1} if attack == "reverse_decisions" else {1} if attack == "duplicate_decision" else {0}
        for index, result in enumerate(checked.relation_results):
            expected = (fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,)
            if index in affected:
                expected += (fpcp_module.GridDiagnosticV1.RELATION_MISMATCH,)
            if attack in ("mixed_outcome", "blocking_terminal") and index == 0:
                expected += (fpcp_module.GridDiagnosticV1.FAVORABLE_WITHOUT_PROOF,)
            assert result.diagnostics == expected
            assert result.result == ("violation" if index in affected else "unsupported")
    # Reseal with the old readable receipt as an adversarial input; neither
    # hashing nor an unsupported result can repair an inconsistent envelope.
    extension = fpcp_module.seal_grid_evidence_extension(candidate, honest_check.receipt)
    decoded = fpcp_module.decode_grid_evidence_extension_v1(json.dumps(
        fpcp_module.grid_evidence_extension_projection(extension)).encode())
    assert decoded.evidence is None
    assert decoded.violations == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
    account = fpcp_module._table_successor_account(request, genesis, baseline, (extension,), ())
    for req, source in ((missing, None), (request, raw)):
        violations = check_fragment_programme_claims(req, genesis, account,
            cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source)
        assert (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED in violations
                or FpcpCheckViolation.TABLE_RELATION_MISMATCH in violations)


@pytest.mark.parametrize("section_index", (0, 1))
@pytest.mark.parametrize("attack", (
    "none", "role_backwards", "role_end", "role_foreign_atom", "role_omit_all",
    "role_duplicate_atom", "role_text", "role_order", "role_omit_one", "role_empty_atom",
    "association_missing_role", "association_wrong_kind", "association_duplicate",
    "association_wrong_union", "association_omit", "association_order", "association_incidence",
    "decision_role", "binding_section", "binding_section_occurrence", "binding_revision",
    "binding_paragraph", "binding_unit", "binding_digest", "binding_atom_root",
    "binding_table", "binding_row", "binding_cell", "binding_row_index", "binding_cell_index",
    "binding_lead_context", "binding_omit", "binding_ledger_text",
    "ledger_self_parent", "ledger_foreign_parent", "ledger_cycle", "ledger_second_root",
    "ledger_foreign_atom", "ledger_null_name", "ledger_non_element_name", "ledger_ordinal",
    "ledger_order", "ledger_unbound", "ledger_owner", "ledger_omit", "ledger_boundary_atom",
))
def test_table_retained_construction_graph_validity(table_panel, section_index, attack):
    import json

    request, genesis, _composition, baseline, positive, raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(
        topology, request=replace(topology.request, owned_byte_rows=())))
    original = positive.table_extensions[section_index].candidate
    candidate = replace(original, decisions=tuple(replace(d, records=tuple(replace(
        r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
        blocks_relation=True, conclusion="remaining_residual", grammar_id="")
        for r in d.records)) for d in original.decisions))
    roles = list(candidate.meaning.roles)
    associations = list(candidate.meaning.associations)
    bindings = list(candidate.bindings)
    ledger = list(candidate.ledger)
    bound_index = next(i for i, entry in enumerate(ledger) if entry.atom_id == bindings[0].atom_id)
    if attack.startswith("role_"):
        if attack == "role_omit_all":
            roles = []
        elif attack == "role_order":
            roles.reverse()
        elif attack == "role_omit_one":
            roles.pop()
        else:
            roles[0] = replace(roles[0], **{
                "role_backwards": {"start": 2, "end": 1}, "role_end": {"end": 999999},
                "role_foreign_atom": {"binding_atom_id": "foreign_atom"},
                "role_duplicate_atom": {"binding_atom_id": roles[1].binding_atom_id},
                "role_text": {"source_text": "different retained source text"},
                "role_empty_atom": {"binding_atom_id": next(
                    (b.atom_id for b in bindings if not b.text), "foreign_empty_atom")},
            }[attack])
    elif attack.startswith("association_"):
        first = associations[0]
        field = "area_role_id" if section_index == 0 else "area_band_role_id"
        if attack in ("association_missing_role", "association_wrong_kind"):
            associations[0] = replace(first, **{field: "missing_role" if attack == "association_missing_role" else roles[0].role_id})
        elif attack == "association_duplicate":
            associations.append(first)
        elif attack == "association_wrong_union":
            candidate = replace(candidate, meaning=replace(candidate.meaning,
                variant="area_share" if section_index == 0 else "area_financing_amount"))
        elif attack == "association_omit":
            associations.pop()
        elif attack == "association_order":
            associations.reverse()
        else:
            # References remain present and correctly typed, but occurrence
            # incidence disagrees. This is not a dangling-reference control.
            if section_index == 0:
                associations[0] = replace(first, amount_role_id=associations[-1].amount_role_id)
            else:
                associations[0] = replace(first, share_role_id=associations[-1].share_role_id)
    elif attack == "decision_role":
        temporal = candidate.decisions[0]
        candidate = replace(candidate, decisions=(replace(temporal, records=(
            replace(temporal.records[0], role="share"), *temporal.records[1:])), candidate.decisions[1]))
    elif attack.startswith("binding_"):
        if attack == "binding_omit":
            bindings.pop()
        elif attack == "binding_ledger_text":
            ledger[bound_index] = replace(ledger[bound_index], text="different ledger text")
        elif attack in ("binding_table", "binding_row", "binding_cell", "binding_row_index", "binding_cell_index"):
            bindings[-1] = replace(bindings[-1], **{
                "binding_table": {"table_occurrence_id": "foreign_table"},
                "binding_row": {"row_occurrence_id": "foreign_row"},
                "binding_cell": {"cell_occurrence_id": "foreign_cell"},
                "binding_row_index": {"row_index": 999}, "binding_cell_index": {"cell_index": 999},
            }[attack])
        else:
            bindings[0] = replace(bindings[0], **{
                "binding_section": {"section_eid": "sec_7" if section_index == 0 else "sec_6"},
                "binding_section_occurrence": {"section_occurrence_id": "foreign_section"},
                "binding_revision": {"revision_id": "foreign_revision"},
                "binding_paragraph": {"paragraph_occurrence_id": "foreign_paragraph"},
                "binding_unit": {"unit_id": "foreign_unit"}, "binding_digest": {"text_digest": "not_a_digest"},
                "binding_atom_root": {"atom_root": "sha256:" + "0" * 64},
                "binding_lead_context": {"table_occurrence_id": candidate.table_occurrence_id},
            }[attack])
    elif attack.startswith("ledger_"):
        if attack == "ledger_self_parent":
            ledger[0] = replace(ledger[0], parent_occurrence_id=ledger[0].occurrence_id)
        elif attack == "ledger_foreign_parent":
            ledger[-1] = replace(ledger[-1], parent_occurrence_id="foreign_parent")
        elif attack == "ledger_cycle":
            ledger[-2] = replace(ledger[-2], parent_occurrence_id=ledger[-1].occurrence_id)
        elif attack == "ledger_second_root":
            ledger[-1] = replace(ledger[-1], parent_occurrence_id=None)
        elif attack == "ledger_foreign_atom":
            ledger[bound_index] = replace(ledger[bound_index], atom_id="foreign_atom")
        elif attack == "ledger_null_name":
            ledger[0] = replace(ledger[0], expanded_name=None)
        elif attack == "ledger_non_element_name":
            ledger[0] = replace(ledger[0], node_kind=fpcp_module.FrozenSyntaxUnitKind.COMMENT)
        elif attack == "ledger_ordinal":
            ledger[-1] = replace(ledger[-1], ordinal=999)
        elif attack == "ledger_order":
            ledger[-1], ledger[-2] = ledger[-2], ledger[-1]
        elif attack == "ledger_unbound":
            ledger[bound_index] = replace(ledger[bound_index], disposition="other_owner", atom_id=None)
        elif attack == "ledger_owner":
            ledger[bound_index] = replace(ledger[bound_index], owner_or_residual_id=None)
        elif attack == "ledger_omit":
            ledger.pop()
        else:
            ledger[0] = replace(ledger[0], atom_id=bindings[0].atom_id)
    candidate = replace(candidate, bindings=tuple(bindings), ledger=tuple(ledger),
        meaning=replace(candidate.meaning, roles=tuple(roles), associations=tuple(associations)))

    expected = (FpcpCheckViolation.TABLE_RELATION_MISMATCH if attack == "decision_role" else
                FpcpCheckViolation.TABLE_SEMANTIC_MISMATCH if attack.startswith(("role_", "association_")) else
                FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED)
    # Use a fresh failure receipt from *each* availability path, then reseal
    # both domains. Neither stale checks nor stale hashes explain rejection.
    for req, source in ((missing, None), (request, raw)):
        if attack == "none" and source is not None:
            continue  # Native source proves positives, not blocking decisions.
        checked = fpcp_module._check_grid_candidate(req, baseline if source is not None else None,
            candidate, fpcp_module._grid_dependencies(req, source, None))
        assert checked.receipt is not None and checked.expected_decisions == ()
        assert all(result.expected_records_root is None for result in checked.relation_results)
        extension = fpcp_module.seal_grid_evidence_extension(candidate, checked.receipt)
        decoded = fpcp_module.decode_grid_evidence_extension_v1(json.dumps(
            fpcp_module.grid_evidence_extension_projection(extension), ensure_ascii=False).encode())
        account = fpcp_module._table_successor_account(request, genesis, baseline, (extension,), ())
        assert account.atom_dispositions == baseline.atom_dispositions
        assert account.span_disposition_records == baseline.span_disposition_records
        assert account.named_residuals == baseline.named_residuals
        assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
        violations = check_fragment_programme_claims(req, genesis, account,
            cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys,
            source_bytes=source)
        if attack == "none":
            assert checked.violations == violations == ()
            assert decoded.violations == () and decoded.evidence == extension
            assert all(result.result == "unsupported" and result.diagnostics == (
                fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,) for result in checked.relation_results)
        else:
            assert expected in checked.violations and expected in violations
            assert decoded.evidence is None
            assert decoded.violations == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
            if attack == "decision_role" and source is None:
                assert checked.relation_results[0].diagnostics == (
                    fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE, fpcp_module.GridDiagnosticV1.RELATION_MISMATCH)
                assert checked.relation_results[1].diagnostics == (fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,)


@pytest.mark.parametrize("attack", ("none", "empty_diagnostics_and_nonnull_root", "false_coherent_violation", "wrong_failure_rule"))
def test_table_unavailable_failure_receipt_is_rechecked(table_panel, attack):
    import json

    request, genesis, _composition, baseline, successor, _raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))
    candidate = successor.table_extensions[0].candidate
    candidate = replace(candidate, decisions=tuple(replace(d, records=tuple(
        replace(r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
                blocks_relation=True, conclusion="remaining_residual", grammar_id="")
        for r in d.records)) for d in candidate.decisions))
    checked = fpcp_module._check_grid_candidate(missing, None, candidate, fpcp_module._grid_dependencies(missing, None, None))
    assert checked.receipt is not None
    results = list(checked.receipt.relation_results)
    if attack == "empty_diagnostics_and_nonnull_root":
        results[0] = replace(results[0], diagnostics=(), expected_records_root="sha256:" + "0" * 64)
    elif attack == "false_coherent_violation":
        results[0] = replace(results[0], result="violation", diagnostics=(fpcp_module.GridDiagnosticV1.SEMANTIC_MISMATCH,))
    elif attack == "wrong_failure_rule":
        results[0] = replace(results[0], rule_id="false_failure_rule")
    extension = fpcp_module.seal_grid_evidence_extension(candidate, replace(checked.receipt, relation_results=tuple(results)))
    account = fpcp_module._table_successor_account(missing, genesis, baseline, (extension,), ())
    violations = check_fragment_programme_claims(missing, genesis, account,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys)
    if attack == "none":
        assert violations == ()
    else:
        expected = FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED if attack == "empty_diagnostics_and_nonnull_root" else FpcpCheckViolation.TABLE_RELATION_MISMATCH
        assert violations == (expected,)
    decoded = fpcp_module.decode_grid_evidence_extension_v1(json.dumps(fpcp_module.grid_evidence_extension_projection(extension)).encode())
    assert decoded.violations == ((FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,) if attack == "empty_diagnostics_and_nonnull_root" else ())


def test_table_zero_extension_crosswalk_uses_actual_source_owners(table_panel):
    request, genesis, _composition, baseline, positive, raw = table_panel
    successor = fpcp_module._table_successor_account(request, genesis, baseline, (), ())
    assert _table_check(table_panel, successor) == ()
    crosswalk = fpcp_module.table_evidence_crosswalk(request, baseline, successor)
    positive_crosswalk = fpcp_module.table_evidence_crosswalk(request, baseline, positive)
    assert len(crosswalk.rows) == 792
    assert (crosswalk.source_sha256, crosswalk.selected_read_root, crosswalk.exact_topology_root) == (
        positive_crosswalk.source_sha256, positive_crosswalk.selected_read_root, positive_crosswalk.exact_topology_root)
    assert all(r.transition == "unchanged" and r.baseline_disposition == r.successor_disposition
               and r.baseline_span_records == r.successor_span_records
               and (r.source_binding_root, r.meaning_root, r.producer_decision_root, r.checker_root) == (None,) * 4
               for r in crosswalk.rows)
    assert fpcp_module.check_table_evidence_crosswalk(request, genesis, baseline, successor, crosswalk, source_bytes=raw) == ()


@pytest.mark.parametrize("available", (False, True))
@pytest.mark.parametrize("population", ("single", "pair"))
@pytest.mark.parametrize("subject_field", (
    "work_id", "revision_id", "source_sha256", "request_root",
    "cut2_account_root", "int_p_bank_root", "ordered_contribution_keys", "baseline_profile_id",
    "baseline_coverage_root", "baseline_account_root", "selected_read_root", "selected_use_roots",
    "base_source_set_root", "exact_topology_root", "scoped_topology_check_root", "j4_completeness_account_root",
))
def test_table_subject_agreement_independent_of_source_proof(table_panel, available, population, subject_field):
    import json

    request, genesis, _composition, baseline, positive, raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(
        topology, request=replace(topology.request, owned_byte_rows=())))
    req, source = (request, raw) if available else (missing, None)
    candidates = tuple(replace(e.candidate, decisions=tuple(replace(d, records=tuple(replace(
        r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
        blocks_relation=True, conclusion="remaining_residual", grammar_id="")
        for r in d.records)) for d in e.candidate.decisions)) for e in positive.table_extensions)
    changed_value = {
        "work_id": "foreign_work", "revision_id": "foreign_revision", "source_sha256": "0" * 64,
        "ordered_contribution_keys": ("foreign_contribution",), "selected_use_roots": (),
        "baseline_profile_id": "unregistered_profile",
    }.get(subject_field, "sha256:" + "0" * 64)
    changed = replace(candidates[0], subject=replace(candidates[0].subject, **{subject_field: changed_value}))
    submitted = (changed,) if population == "single" else (changed, candidates[1])
    extensions = []
    for candidate in submitted:
        checked = fpcp_module.check_grant_grid_candidate(
            req, genesis, baseline, candidate, cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=source)
        assert checked.receipt is not None and checked.expected_decisions == ()
        assert all(r.expected_records_root is None for r in checked.relation_results)
        extension = fpcp_module.seal_grid_evidence_extension(candidate, checked.receipt)
        wire = fpcp_module.decode_grid_evidence_extension_v1(json.dumps(
            fpcp_module.grid_evidence_extension_projection(extension), ensure_ascii=False).encode())
        if candidate is changed and subject_field in ("baseline_profile_id", "revision_id"):
            assert wire.evidence is None
            assert wire.violations == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)
        else:
            # Receiver-context/cross-extension contradictions are well-shaped
            # single carriers; wire decoding has neither receiving input.
            assert wire.evidence == extension and wire.violations == ()
        extensions.append(extension)
    account = fpcp_module._table_successor_account(request, genesis, baseline, tuple(extensions), ())
    violations = check_fragment_programme_claims(
        req, genesis, account, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=source)
    known_input = subject_field in (
        "work_id", "revision_id", "source_sha256", "request_root",
        "cut2_account_root", "int_p_bank_root", "ordered_contribution_keys")
    if subject_field == "baseline_profile_id":
        assert FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED in violations
    elif available or population == "pair" or known_input:
        assert FpcpCheckViolation.SUBJECT_MISMATCH in violations
    else:
        # An isolated unavailable root has no actual owner proof. This checks
        # consistency only: it cannot establish that the declared root is true.
        assert violations == ()
        assert all(r.result == "unsupported" and r.diagnostics == (
            fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,)
            for e in extensions for r in e.checker_receipt.relation_results)
    assert account.atom_dispositions == baseline.atom_dispositions
    assert account.span_disposition_records == baseline.span_disposition_records
    assert account.named_residuals == baseline.named_residuals
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD
    assert not shared_exact_checked_account_ready(
        account, violations, req, genesis, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys)


@pytest.mark.parametrize("unavailable_field", (
    "baseline_coverage_root", "baseline_account_root", "selected_read_root", "selected_use_roots",
    "base_source_set_root", "exact_topology_root", "scoped_topology_check_root", "j4_completeness_account_root",
))
def test_table_common_unavailable_subject_is_only_unsupported(table_panel, unavailable_field):
    import json

    request, genesis, _composition, baseline, positive, _raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(
        topology, request=replace(topology.request, owned_byte_rows=())))
    extensions = []
    for original in positive.table_extensions:
        subject = replace(original.candidate.subject, **{
            unavailable_field: () if unavailable_field == "selected_use_roots" else "sha256:" + "0" * 64})
        candidate = replace(original.candidate, subject=subject, decisions=tuple(replace(d, records=tuple(replace(
            r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
            blocks_relation=True, conclusion="remaining_residual", grammar_id="")
            for r in d.records)) for d in original.candidate.decisions))
        checked = fpcp_module.check_grant_grid_candidate(
            missing, genesis, baseline, candidate, cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys)
        assert checked.receipt is not None and checked.expected_decisions == ()
        assert all(r.result == "unsupported" and r.diagnostics == (
            fpcp_module.GridDiagnosticV1.DEPENDENCY_UNAVAILABLE,) and r.expected_records_root is None
            for r in checked.relation_results)
        extension = fpcp_module.seal_grid_evidence_extension(candidate, checked.receipt)
        wire = fpcp_module.decode_grid_evidence_extension_v1(json.dumps(
            fpcp_module.grid_evidence_extension_projection(extension)).encode())
        assert wire.evidence == extension and wire.violations == ()
        extensions.append(extension)
    account = fpcp_module._table_successor_account(request, genesis, baseline, tuple(extensions), ())
    assert check_fragment_programme_claims(
        missing, genesis, account, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys) == ()
    assert account.atom_dispositions == baseline.atom_dispositions
    assert account.span_disposition_records == baseline.span_disposition_records
    assert account.named_residuals == baseline.named_residuals
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD


@pytest.mark.parametrize("profile", (
    fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE,
    "unregistered_profile",
))
def test_table_predecessor_profile_is_fixed_at_wire_ingress(table_panel, profile):
    import json

    *_rest, positive, _raw = table_panel
    original = positive.table_extensions[0]
    candidate = replace(original.candidate, subject=replace(original.candidate.subject, baseline_profile_id=profile))
    extension = _table_reseal_extension(original, candidate)
    decoded = fpcp_module.decode_grid_evidence_extension_v1(json.dumps(
        fpcp_module.grid_evidence_extension_projection(extension)).encode())
    assert decoded.evidence is None
    assert decoded.violations == (FpcpCheckViolation.TABLE_EVIDENCE_MALFORMED,)


@pytest.mark.parametrize("context_field", ("cut2_account_root", "int_p_bank_root", "ordered_contribution_keys"))
def test_table_agreeing_subjects_and_outer_account_cannot_replace_receiver_inputs(table_panel, context_field):
    request, genesis, _composition, baseline, positive, _raw = table_panel
    topology = request.exact_source_topology
    missing = replace(request, exact_source_topology=replace(
        topology, request=replace(topology.request, owned_byte_rows=())))
    value = ("foreign_contribution",) if context_field == "ordered_contribution_keys" else "sha256:" + "0" * 64
    supplied_baseline = replace(baseline, **{context_field: value})
    extensions = []
    for original in positive.table_extensions:
        candidate = replace(original.candidate,
            subject=replace(original.candidate.subject, **{context_field: value}),
            decisions=tuple(replace(d, records=tuple(replace(
                r, terminal=fpcp_module.SpanDispositionTerminal.REMAINING_RESIDUAL,
                blocks_relation=True, conclusion="remaining_residual", grammar_id="")
                for r in d.records)) for d in original.candidate.decisions))
        checked = fpcp_module.check_grant_grid_candidate(
            missing, genesis, supplied_baseline, candidate, cut2_account_root=baseline.cut2_account_root,
            ordered_contribution_keys=baseline.ordered_contribution_keys)
        assert checked.receipt is not None and checked.expected_decisions == ()
        assert FpcpCheckViolation.SUBJECT_MISMATCH in checked.violations
        assert all(r.result == "violation" and r.expected_records_root is None for r in checked.relation_results)
        extensions.append(fpcp_module.seal_grid_evidence_extension(candidate, checked.receipt))
    account = fpcp_module._table_successor_account(request, genesis, baseline, tuple(extensions), ())
    account = _table_reseal_account(account, **{context_field: value})
    violations = check_fragment_programme_claims(
        missing, genesis, account, cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys)
    assert FpcpCheckViolation.SUBJECT_MISMATCH in violations
    assert account.outcome is FragmentProgrammeClaimOutcome.WITHHELD


# Closed original payment-exclusion list: independent evidence qualification.
from dataclasses import fields
import hashlib
import json
from typing import NotRequired, TypedDict


from lawvm.finland.enactment_genesis import fragment_programme_claims as f
from lawvm.substrate.roots import leaf_hash

_PAYMENT_LIST_PROFILE = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE
_LIST_T = f.TEMPORAL_APPLICABILITY_POPULATION
_LIST_G = f.GENESIS_GROUPING_DEPENDENCY_POPULATION
_LIST_D = f.ListDiagnosticV1
_LIST_V = f.FpcpCheckViolation


class _PaymentListSourceInputs(TypedDict):
    cut2_account_root: str
    ordered_contribution_keys: tuple[str, ...]
    source_bytes: NotRequired[bytes]


@pytest.fixture(scope="module")
def payment_list_panel():
    request, genesis, composition, baseline, raw = _span_native()
    assert len(raw) == 18157
    assert hashlib.sha256(raw).hexdigest() == "7e63b4f72a67c55813208b51cb6af4e232a79d90d6e41188aa5f692957163c39"
    result = f.compute_fragment_programme_claims(request, genesis, profile_id=_PAYMENT_LIST_PROFILE,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw)
    assert result.check_violations == ()
    assert len(result.account.payment_list_extensions) == 1
    return request, genesis, composition, baseline, result.account, raw


def _payment_list_check(payment_list_panel, account, *, request=None, raw=None):
    r, g, _, b, _, source = payment_list_panel
    return f.check_fragment_programme_claims(r if request is None else request, g, account,
        cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys,
        source_bytes=source if raw is None else raw)


def _payment_list_reseal(account, **changes):
    account = replace(account, **changes)
    coverage = f.coverage_account_root_for(atom_roots=tuple(a.atom_root for a in account.coverage_atoms),
        disposition_witness_roots=tuple(r.witness_root for r in account.atom_dispositions))
    account = replace(account, coverage_account_root=coverage)
    return replace(account, account_root=f._recomputed_account_root(account))


def _payment_list_extension_for(extension, candidate, receipt=None):
    receipt = extension.checker_receipt if receipt is None else receipt
    receipt = replace(receipt, checker_subject_root=f._list_commitments(candidate).checker_subject_root)
    return f.seal_payment_list_evidence_extension(candidate, receipt)


def _payment_list_independent(payment_list_panel, candidate, request=None, raw=None):
    r, g, _, b, _, source = payment_list_panel
    return f.check_payment_list_candidate(r if request is None else request, g, b, candidate,
        cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys,
        source_bytes=source if raw is None else raw)


def _payment_list_missing_request(request):
    topology = request.exact_source_topology
    return replace(request, exact_source_topology=replace(topology, request=replace(topology.request, owned_byte_rows=())))


def test_native_full_population_and_exact_attachments(payment_list_panel):
    r, g, composition, baseline, account, raw = payment_list_panel
    e = account.payment_list_extensions[0]
    c = e.candidate
    assert len(c.bindings) == len(c.meaning.roles) == 15
    assert len(c.ledger) == 34
    assert c.bindings[1].text == "1)\u2002" and c.bindings[2].text == "kasvimaasta; "
    assert all(b.start == 0 and b.end == b.text_length == len(b.text) for b in c.bindings)
    assert all(v.result == "verified" and not v.diagnostics for v in e.checker_receipt.relation_results)
    assert [d.relation_id for d in c.decisions] == [_LIST_T, _LIST_G]
    assert all(len(d.records) == 15 for d in c.decisions)
    hemp = next(a for a in c.meaning.associations if isinstance(a, f.ListHempComparisonV1))
    assert (hemp.excluded_span.start, hemp.excluded_span.end, hemp.excluded_span.source_text) == (0, 11, "muun hampun")
    negative = next(a for a in c.meaning.associations if isinstance(a, f.ListLocalNegativeV1))
    assert negative.item_role_id == c.meaning.roles[10].role_id
    assert negative.negative_span.source_text == "ei ole maatalousmaata"
    refs = [a for a in c.meaning.associations if isinstance(a, f.ListActReferenceV1)]
    assert [(a.act_id, a.section, a.moment, a.point) for a in refs] == [("1333/2022", 5, 1, 1), ("1333/2022", 5, 1, 2)]
    assert refs[1].number_span is None and refs[0].number_span.source_text == "1333/2022"
    assert len(c.meaning.associations) == 18
    crosswalk = f.payment_list_evidence_crosswalk(r, baseline, account, source_bytes=raw)
    assert len(crosswalk.rows) == 792 and len({(x.revision_id, x.atom_id, x.relation_id) for x in crosswalk.rows}) == 792
    changed = [x for x in crosswalk.rows if x.transition == "checked_list_successor"]
    assert len(changed) == 30
    for row in changed:
        assert row.baseline_disposition.disposition is f.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
        assert row.successor_disposition.disposition is f.AtomDispositionKind.RELATION_SPAN_ACCOUNTED
        assert row.baseline_span_records[0].blocks_relation and not row.successor_span_records[0].blocks_relation
        assert all(x is not None for x in (row.binding_root, row.meaning_root, row.producer_decision_root, row.checker_root))
    unchanged = [x for x in crosswalk.rows if x.transition == "unchanged"]
    assert len(unchanged) == 762
    assert any(len(x.baseline_span_records) > 1 for x in unchanged)
    assert all(x.baseline_disposition == x.successor_disposition and x.baseline_span_records == x.successor_span_records for x in unchanged)
    assert account.named_residuals == baseline.named_residuals and account.table_extensions == ()
    assert account.temporal_occurrences == baseline.temporal_occurrences
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert f.check_payment_list_evidence_crosswalk(r, g, baseline, account, crosswalk, source_bytes=raw) == ()
    assert _helpers_on(r, g, composition, replace(composition.fpcp, profile_id=_PAYMENT_LIST_PROFILE, account=account)) == (False, False)


def test_wire_and_complete_commitment_preimages(payment_list_panel):
    _, _, _, baseline, account, _ = payment_list_panel
    e = account.payment_list_extensions[0]
    wire = f.payment_list_evidence_extension_projection(e)
    assert f.decode_payment_list_evidence_extension_v1(json.dumps(wire, ensure_ascii=False).encode()).evidence == e
    candidate = f._grid_object(wire["candidate"], "subject j4_contribution bindings ledger grammar_id meaning decisions")
    binding = leaf_hash("fi.fpcp.payment_list_binding.v1", {k: candidate[k] for k in ("subject", "j4_contribution", "bindings", "ledger")})
    meaning = leaf_hash("fi.fpcp.payment_list_meaning.v1", {"binding_root": binding, "grammar_id": candidate["grammar_id"], "meaning": candidate["meaning"]})
    decision_roots = [leaf_hash("fi.fpcp.payment_list_producer_decision.v1", {"binding_root": binding, "meaning_root": meaning, **d}) for raw_decision in f._grid_array(candidate["decisions"])
        for d in (f._grid_object(raw_decision, "relation_id rule_id rule_version records"),)]
    producer = leaf_hash("fi.fpcp.payment_list_producer.v1", {"binding_root": binding, "meaning_root": meaning, "decision_roots": decision_roots})
    subject = leaf_hash("fi.fpcp.payment_list_checker_subject.v1", {"producer_root": producer,
        "request_root": e.candidate.subject.request_root, "baseline_account_root": baseline.account_root,
        "source_sha256": e.candidate.subject.source_sha256, "checker_version": "fi.fpcp.payment_list_independent_checker.v1"})
    checker = leaf_hash("fi.fpcp.payment_list_checker_result.v1", wire["checker_receipt"])
    assert (e.binding_root, e.meaning_root, list(e.decision_roots), e.producer_root, e.checker_subject_root, e.checker_root) == (binding, meaning, decision_roots, producer, subject, checker)
    assert e.extension_root == leaf_hash("fi.fpcp.payment_list_extension.v1", {"producer_root": producer, "checker_root": checker})
    root = leaf_hash("fi.fpcp.account.payment_list_evidence.v1", {
        "profile_id": _PAYMENT_LIST_PROFILE, "work_id": account.work_id, "bound_bss_claim_root": account.bound_bss_claim_root,
        "bound_bss_source_set_root": account.bound_bss_source_set_root, "int_p_bank_root": account.int_p_bank_root,
        "cut2_account_root": account.cut2_account_root, "ordered_contribution_keys": list(account.ordered_contribution_keys),
        "occurrence_evidence_roots": [x.occurrence_evidence_root for x in account.temporal_occurrences],
        "member_summary_roots": [x.summary_evidence_root for x in account.member_bundles],
        "attachment_evidence_root": account.act_level_attachment.attachment_evidence_root,
        "grouping_disposition": str(account.grouping.disposition), "grouping_evidence_root": account.grouping.grouping_evidence_root,
        "residual_roots": [x.residual_root for x in account.named_residuals], "coverage_account_root": account.coverage_account_root,
        "empty_coverage_roots": [x.coverage_root for x in account.empty_coverages], "outcome": str(account.outcome),
        "span_disposition_records_root": leaf_hash("fi.fpcp.span_disposition_records.payment_list.v1", {"records": [f._grid_span_projection(x) for x in account.span_disposition_records]}),
        "span_supersession_root": f._span_supersession_root(account.span_supersession), "payment_list_extension_roots": [e.extension_root],
    })
    assert root == account.account_root


# Every boundary alternative is a plausible but noncanonical projection. Fully
# resealing it does not supply the independently required source-span law.
@pytest.mark.parametrize("kind,field,start,end", [
    ("hemp", "excluded_span", 0, 97), ("hemp", "comparator_span", 12, 90), ("hemp", "comparator_span", 17, 91),
    ("negative", "negative_span", 155, 181), ("negative", "subject_span", 113, 154),
    ("reference5", "number_span", 57, 68), ("reference5", "name_span", 0, 57),
    ("reference5", "subdivision_span", 68, 96), ("reference5", "subdivision_span", 69, 97),
    ("reference6", "subdivision_span", 56, 84), ("reference6", "name_span", 0, 55),
])
def test_committed_boundary_law_rejects_resealed_alternatives(payment_list_panel, kind, field, start, end):
    e = payment_list_panel[4].payment_list_extensions[0]
    c = e.candidate
    associations = list(c.meaning.associations)
    index = next(i for i, a in enumerate(associations) if (
        (kind == "hemp" and isinstance(a, f.ListHempComparisonV1)) or
        (kind == "negative" and isinstance(a, f.ListLocalNegativeV1)) or
        (kind == "reference5" and isinstance(a, f.ListActReferenceV1) and a.point == 1) or
        (kind == "reference6" and isinstance(a, f.ListActReferenceV1) and a.point == 2)))
    old = getattr(associations[index], field)
    binding = next(b for b in c.bindings if b.atom_id == old.atom_id)
    associations[index] = replace(associations[index], **{field: replace(old, start=start, end=end, source_text=binding.text[start:end])})
    candidate = replace(c, meaning=replace(c.meaning, associations=tuple(associations)))
    result = _payment_list_independent(payment_list_panel, candidate)
    assert all(_LIST_D.SEMANTIC_MISMATCH in x.diagnostics and _LIST_D.FAVORABLE_WITHOUT_PROOF in x.diagnostics for x in result.relation_results)
    forged = _payment_list_reseal(payment_list_panel[4], payment_list_extensions=(_payment_list_extension_for(e, candidate),))
    assert _LIST_V.PAYMENT_LIST_SEMANTIC_MISMATCH in _payment_list_check(payment_list_panel, forged)
    assert _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in _payment_list_check(payment_list_panel, forged)


@pytest.mark.parametrize("attack", ["lift_negative", "all_hemp", "swap_reference", "borrow_number", "swap_atom", "reverse_roles", "dangling", "drop_association"])
def test_false_semantic_attachments_reject_without_producer_success(payment_list_panel, attack, monkeypatch):
    e = payment_list_panel[4].payment_list_extensions[0]
    c = e.candidate
    roles, associations = list(c.meaning.roles), list(c.meaning.associations)
    if attack == "reverse_roles":
        roles.reverse()
    elif attack == "dangling":
        associations[0] = replace(associations[0], item_role_id="missing-role")
    elif attack == "drop_association":
        associations.pop()
    elif attack == "all_hemp":
        roles[6] = replace(roles[6], role="kitchen_garden")
    else:
        for index, a in enumerate(associations):
            if attack == "lift_negative" and isinstance(a, f.ListLocalNegativeV1):
                associations[index] = replace(a, item_role_id=roles[0].role_id)
            elif attack == "swap_reference" and isinstance(a, f.ListActReferenceV1):
                associations[index] = replace(a, point=3-a.point)
            elif attack == "borrow_number" and isinstance(a, f.ListActReferenceV1) and a.point == 2:
                number = next(x.number_span for x in associations if isinstance(x, f.ListActReferenceV1) and x.point == 1)
                associations[index] = replace(a, number_span=number)
            elif attack == "swap_atom" and isinstance(a, f.ListHempComparisonV1):
                associations[index] = replace(a, comparator_span=replace(a.comparator_span, atom_id=roles[8].atom_id))
    candidate = replace(c, meaning=replace(c.meaning, roles=tuple(roles), associations=tuple(associations)))
    def forbidden(*args, **kwargs):
        raise AssertionError("independent checker called producer semantics")
    monkeypatch.setattr(f, "_producer_list_meaning", forbidden)
    monkeypatch.setattr(f, "_producer_list_decisions", forbidden)
    assert _LIST_V.PAYMENT_LIST_SEMANTIC_MISMATCH in _payment_list_independent(payment_list_panel, candidate).violations
    assert _LIST_V.PAYMENT_LIST_SEMANTIC_MISMATCH in _payment_list_check(payment_list_panel, _payment_list_reseal(payment_list_panel[4], payment_list_extensions=(_payment_list_extension_for(e, candidate),)))


@pytest.mark.parametrize("attack", ["omit", "duplicate", "swap", "space", "digest", "topology", "ledger_omit", "ledger_parent", "ledger_owner", "j4", "j4_checked"])
def test_source_binding_and_ledger_contradictions(payment_list_panel, attack):
    e = payment_list_panel[4].payment_list_extensions[0]
    c = e.candidate
    bindings, ledger = list(c.bindings), list(c.ledger)
    if attack == "omit":
        bindings.pop()
    elif attack == "duplicate":
        bindings[2] = bindings[4]
    elif attack == "swap":
        bindings[1], bindings[3] = bindings[3], bindings[1]
    elif attack == "space":
        bindings[2] = replace(bindings[2], text="kasvimaasta;", text_length=11, end=11, text_digest=f._text_digest("kasvimaasta;"))
    elif attack == "digest":
        bindings[2] = replace(bindings[2], atom_root="sha256:" + "0"*64)
    elif attack == "topology":
        bindings[2] = replace(bindings[2], paragraph_occurrence_id=bindings[4].paragraph_occurrence_id)
    elif attack == "ledger_omit":
        ledger.pop()
    elif attack == "ledger_parent":
        ledger[1] = replace(ledger[1], parent_occurrence_id=ledger[1].occurrence_id)
    elif attack == "ledger_owner":
        index = next(i for i, v in enumerate(ledger) if v.disposition == "bound_channel")
        ledger[index] = replace(ledger[index], owner_or_residual_id="false-owner")
    candidate = replace(c, bindings=tuple(bindings), ledger=tuple(ledger))
    if attack == "j4":
        candidate = replace(candidate, subject=replace(candidate.subject, j4_completeness_account_root="sha256:" + "0"*64))
    elif attack == "j4_checked":
        candidate = replace(candidate, j4_contribution=replace(candidate.j4_contribution, checked=False))
    forged = _payment_list_reseal(payment_list_panel[4], payment_list_extensions=(_payment_list_extension_for(e, candidate),))
    violations = _payment_list_check(payment_list_panel, forged)
    assert _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in violations
    assert _LIST_V.SUBJECT_MISMATCH in violations or _LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED in violations


@pytest.mark.parametrize("field", [x.name for x in fields(f.ListSubjectV1)])
@pytest.mark.parametrize("available", [True, False])
def test_complete_subject_law_on_both_availability_paths(payment_list_panel, field, available):
    r = payment_list_panel[0] if available else _payment_list_missing_request(payment_list_panel[0])
    e = payment_list_panel[4].payment_list_extensions[0]
    subject = e.candidate.subject
    old = getattr(subject, field)
    changed = old[::-1] if isinstance(old, tuple) and len(old) > 1 else old + ("false-key",) if isinstance(old, tuple) else "sha256:" + "0"*64 if old.startswith("sha256:") else "false"
    c = replace(e.candidate, subject=replace(subject, **{field: changed}))
    result = f.check_payment_list_candidate(r, payment_list_panel[1], payment_list_panel[3], c,
        cut2_account_root=payment_list_panel[3].cut2_account_root, ordered_contribution_keys=payment_list_panel[3].ordered_contribution_keys,
        source_bytes=payment_list_panel[5] if available else None)
    # Unknown actual roots without bytes prove no source truth. Intrinsic and
    # actual receiver-context contradictions must still reject independently.
    known = {"work_id", "revision_id", "source_sha256", "request_root", "cut2_account_root", "int_p_bank_root", "ordered_contribution_keys", "baseline_profile_id"}
    if available or field in known:
        assert result.violations and not result.expected_decisions
    else:
        assert all(_LIST_D.DEPENDENCY_UNAVAILABLE in x.diagnostics for x in result.relation_results)
    assert all(x.result != "verified" for x in result.relation_results)


@pytest.mark.parametrize("relation", [0, 1])
@pytest.mark.parametrize("attack", ["copy", "rule", "conclusion", "omit", "overlap", "order", "blocking"])
def test_relation_specific_failure_preserves_other_proof(payment_list_panel, relation, attack):
    e = payment_list_panel[4].payment_list_extensions[0]
    decisions = list(e.candidate.decisions)
    d = decisions[relation]
    rows = list(d.records)
    if attack == "copy":
        d = decisions[1-relation]
    elif attack == "rule":
        d = replace(d, rule_id="copied-rule")
    elif attack == "omit":
        rows.pop()
    elif attack == "overlap":
        rows[0] = replace(rows[0], end=rows[0].end-1)
    elif attack == "order":
        rows.reverse()
    elif attack == "blocking":
        rows[0] = replace(rows[0], blocks_relation=True)
    else:
        rows[0] = replace(rows[0], conclusion="opposite-reading")
    decisions[relation] = replace(d, records=tuple(rows))
    c = replace(e.candidate, decisions=tuple(decisions))
    result = _payment_list_independent(payment_list_panel, c)
    assert _LIST_D.RELATION_MISMATCH in result.relation_results[relation].diagnostics
    assert result.relation_results[1-relation].result == "verified"
    assert len(result.expected_decisions) == 1
    assert _LIST_V.PAYMENT_LIST_RELATION_MISMATCH in _payment_list_check(payment_list_panel, _payment_list_reseal(payment_list_panel[4], payment_list_extensions=(_payment_list_extension_for(e, c),)))


@pytest.mark.parametrize("attack", ["verified", "false_failure", "wrong_expected_root", "extension_root", "producer_root", "decision_root", "checker_root", "omitted_evidence", "duplicate_extension", "dropped_span", "reorder_all_spans"])
def test_resealed_receipt_and_final_account_cannot_mint_proof(payment_list_panel, attack):
    account = payment_list_panel[4]
    e = account.payment_list_extensions[0]
    if attack in ("verified", "false_failure", "wrong_expected_root"):
        results = list(e.checker_receipt.relation_results)
        if attack == "wrong_expected_root":
            results[0] = replace(results[0], expected_records_root="sha256:" + "0"*64)
        else:
            results[0] = replace(results[0], result="unsupported", diagnostics=(_LIST_D.DEPENDENCY_UNAVAILABLE,), expected_records_root=None)
        receipt = replace(e.checker_receipt, relation_results=tuple(results))
        e = _payment_list_extension_for(e, e.candidate, receipt)
    elif attack == "decision_root":
        e = replace(e, decision_roots=("sha256:" + "0"*64,) + e.decision_roots[1:])
    elif attack in ("extension_root", "producer_root", "checker_root"):
        e = replace(e, **{attack: "sha256:" + "0"*64})
    if attack == "omitted_evidence":
        forged = _payment_list_reseal(account, payment_list_extensions=())
    elif attack == "duplicate_extension":
        forged = _payment_list_reseal(account, payment_list_extensions=(e, e))
    elif attack == "dropped_residual":
        assert account.named_residuals
        forged = _payment_list_reseal(account, named_residuals=())
    elif attack == "dropped_span":
        forged = _payment_list_reseal(account, span_disposition_records=account.span_disposition_records[:-1])
    elif attack == "reorder_all_spans":
        forged = _payment_list_reseal(account, span_disposition_records=tuple(reversed(account.span_disposition_records)))
    else:
        forged = _payment_list_reseal(account, payment_list_extensions=(e,))
    violations = _payment_list_check(payment_list_panel, forged)
    assert violations
    if attack == "dropped_residual":
        assert _LIST_V.RESIDUAL_DROPPED in violations


@pytest.mark.parametrize("attack", ["unknown_key", "unknown_kind", "null_j4", "missing_j4", "duplicate_json_key", "huge_integer", "bad_version"])
def test_closed_wire_rejects_before_nominal_evidence(payment_list_panel, attack):
    obj = f.payment_list_evidence_extension_projection(payment_list_panel[4].payment_list_extensions[0])
    candidate = f._grid_object(obj["candidate"], "subject j4_contribution bindings ledger grammar_id meaning decisions")
    meaning = f._grid_object(candidate["meaning"], "interpretation_version payment_predicate roles associations")
    subject = f._grid_object(candidate["subject"], "work_id revision_id source_sha256 selected_read_root selected_use_roots base_source_set_root exact_topology_root scoped_topology_check_root request_root cut2_account_root int_p_bank_root ordered_contribution_keys baseline_coverage_root baseline_account_root baseline_profile_id j4_completeness_account_root")
    if attack == "unknown_key":
        f._grid_object(f._grid_array(meaning["roles"])[0], "role_id atom_id start end source_text role item_order")["unowned"] = True
    elif attack == "unknown_kind":
        f._grid_object(f._grid_array(meaning["associations"])[0], "kind intro_role_id item_role_id")["kind"] = "unknown"
    elif attack == "null_j4":
        subject["j4_completeness_account_root"] = None
    elif attack == "missing_j4":
        del subject["j4_completeness_account_root"]
    elif attack == "bad_version":
        obj["version"] = "fi.fpcp.table_evidence_extension.v1"
    payload = json.dumps(obj).encode()
    if attack == "duplicate_json_key":
        payload = payload.replace(b'{"version":', b'{"version":"false","version":', 1)
    elif attack == "huge_integer":
        payload = payload.replace(b'"start": 0', b'"start": ' + b'1'*5000, 1)
    result = f.decode_payment_list_evidence_extension_v1(payload)
    assert result.evidence is None and result.violations == (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED,)


@pytest.mark.parametrize("attack", ["space", "label_space", "comparator", "negative", "reference", "item_missing", "intro_missing", "duplicate_item", "swap_labels", "attribute", "tail", "child", "sibling", "time", "member_edge"])
def test_actual_changed_source_stays_blocking_and_rejects_old_evidence(payment_list_panel, attack):
    from tests.test_fi_enactment_genesis import _closed_bss
    from tests.test_fi_enactment_genesis_witnesses import _genesis_for_produced_bss
    raw = payment_list_panel[5]
    text = raw.decode()
    if attack == "space":
        text = text.replace("kasvimaasta; ", "kasvimaasta;")
    elif attack == "label_space":
        text = text.replace("1)\u2002", "1) ", 1)
    elif attack == "comparator":
        text = text.replace("muun hampun kuin", "kaiken hampun ja")
    elif attack == "negative":
        text = text.replace("ei ole maatalousmaata", "on maatalousmaata")
    elif attack == "reference":
        text = text.replace("(1333/2022) 5 §:n 1 momentin 1", "(1333/2022) 5 §:n 1 momentin 2")
    elif attack == "item_missing":
        text = text.replace("kasvimaasta; ", "")
    elif attack == "intro_missing":
        text = text.replace("Luonnonhaittakorvausta ei makseta:", "")
    elif attack == "duplicate_item":
        text = text.replace("puuvartisten energiakasvien alasta;", "kasvimaasta; ")
    elif attack == "swap_labels":
        text = text.replace("1)\u2002", "swap-label", 1).replace("2)\u2002", "1)\u2002", 1).replace("swap-label", "2)\u2002")
    elif attack == "attribute":
        text = text.replace("<p>kasvimaasta; </p>", '<p extra="yes">kasvimaasta; </p>')
    elif attack == "tail":
        text = text.replace("<p>kasvimaasta; </p>", "<p>kasvimaasta; </p>tail")
    elif attack == "child":
        text = text.replace("<p>kasvimaasta; </p>", "<p>kasvi<i>maasta</i>; </p>")
    elif attack == "sibling":
        text = text.replace("<p>kasvimaasta; </p>", "<p>kasvimaasta; </p><p>extra</p>")
    elif attack == "time":
        text = text.replace("kasvimaasta; ", "kasvimaasta; tämä pykälä tulee voimaan 1.1.2024; ")
    else:
        text = text.replace("kasvimaasta; ", "kasvimaasta; 5 § tulee voimaan yhdessä 6 §:n kanssa; ")
    changed = text.encode()
    assert changed != raw, f"source attack did not execute: {attack}"
    revision = "rev:farchive:2023/127:" + hashlib.sha256(changed).hexdigest()[:16]
    bss, _, _ = _closed_bss(payload=changed, revision_id=revision)
    request, genesis = _genesis_for_produced_bss(bss, changed, revision)
    composition = compute_finland_body_fragment_composition(request, observation_genesis=genesis)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys, source_bytes=changed)
    baseline = f.produce_fragment_programme_claims(request, genesis, profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION, **kw)
    account = f.produce_fragment_programme_claims(request, genesis, profile_id=_PAYMENT_LIST_PROFILE, **kw)
    assert account.payment_list_extensions == ()
    assert account.coverage_atoms == baseline.coverage_atoms and account.atom_dispositions == baseline.atom_dispositions
    assert account.span_disposition_records == baseline.span_disposition_records and account.named_residuals == baseline.named_residuals
    assert f.check_fragment_programme_claims(request, genesis, account, **kw) == ()
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    old = _payment_list_reseal(account, payment_list_extensions=payment_list_panel[4].payment_list_extensions)
    violations = f.check_fragment_programme_claims(request, genesis, old, **kw)
    assert _LIST_V.SUBJECT_MISMATCH in violations and _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in violations
    if attack == "sibling":
        w = f.payment_list_evidence_crosswalk(request, baseline, account, source_bytes=changed)
        assert len(w.rows) == 796 and all(x.transition == "unchanged" for x in w.rows)
        assert f.check_payment_list_evidence_crosswalk(request, genesis, baseline, account, w, source_bytes=changed) == ()
    if attack == "member_edge":
        assert any(o.result is f.CueObservationResult.HIT for a in account.coverage_atoms for o in f._published_cue_observations(a.atom_id, f._atom_text(request, a)))
        assert account.grouping.disposition is f.GroupingArmDisposition.WITHHELD_RESIDUAL


def test_composition_entry_reentry_and_sibling_profile_isolation(payment_list_panel):
    from lawvm.finland.enactment_genesis.body_fragment_composition import _build_expected_cut4_commitment, _successor_profile_account
    r, g, composition, baseline, account, raw = payment_list_panel
    opted = _opted(r, g, _PAYMENT_LIST_PROFILE)
    assert opted.fpcp.account.profile_id == f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    _assert_cut4_missing_semantics(opted)
    computation = replace(composition.fpcp, account=account, profile_id=_PAYMENT_LIST_PROFILE)
    assert _successor_profile_account(computation) is None
    synthetic = _synthetic_ready_computation(r, g, composition)
    _, commitment = _build_expected_cut4_commitment(r, g, composition.cut2, composition.cut3, checked_account=synthetic)
    assert commitment is not None and _check_projected(r, g, composition, commitment, computation)
    table = f.produce_fragment_programme_claims(r, g, profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE,
        cut2_account_root=baseline.cut2_account_root, ordered_contribution_keys=baseline.ordered_contribution_keys, source_bytes=raw)
    assert table.account_root == "sha256:b8447f6e88b7101208f05605bc6623bd6af5c94209fe69838607b40a8574b424"
    assert table.payment_list_extensions == ()
    assert _LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED in _payment_list_check(payment_list_panel, replace(table, payment_list_extensions=account.payment_list_extensions))
    assert _LIST_V.TABLE_EVIDENCE_MALFORMED in _payment_list_check(payment_list_panel, replace(account, table_extensions=table.table_extensions))
    assert _payment_list_check(payment_list_panel, replace(account, profile_id=_PAYMENT_LIST_PROFILE + "/combined", table_extensions=table.table_extensions))


@pytest.mark.parametrize("profile", [
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_PREMISES,
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_J2_GROUPING_SECTION_LABEL,
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_A2_F9_J2_PROFILE_CONJUNCTION,
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
    "fi_fragment_programme_claim_population_v1/span_payment_list_evidence",
])
def test_historical_profiles_reject_list_extension_and_unknown_does_not_opt_in(payment_list_panel, profile):
    r, g, _, b, account, raw = payment_list_panel
    original = f.produce_fragment_programme_claims(r, g, profile_id=profile,
        cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys, source_bytes=raw)
    assert original.payment_list_extensions == () and _payment_list_check(payment_list_panel, original) == ()
    assert original.profile_id == (f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST if profile.endswith("/span_payment_list_evidence") else profile)
    assert _LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED in _payment_list_check(payment_list_panel, replace(original, payment_list_extensions=account.payment_list_extensions))
    # Root constructor itself refuses an attempted historical extension.
    with pytest.raises(ValueError, match="fpcp_payment_list_evidence_malformed"):
        f.fragment_programme_claim_account_root_for(profile_id=original.profile_id, work_id=original.work_id,
            bound_bss_claim_root=original.bound_bss_claim_root, bound_bss_source_set_root=original.bound_bss_source_set_root,
            int_p_bank_root=original.int_p_bank_root, cut2_account_root=original.cut2_account_root,
            ordered_contribution_keys=original.ordered_contribution_keys, occurrence_evidence_roots=(),
            member_summary_roots=(), attachment_evidence_root=None, grouping_disposition=original.grouping.disposition,
            grouping_evidence_root=original.grouping.grouping_evidence_root, residual_roots=(),
            coverage_account_root=original.coverage_account_root, empty_coverage_roots=(), outcome=original.outcome,
            payment_list_extensions=account.payment_list_extensions)


@pytest.mark.parametrize("attack", ["omit", "duplicate", "order", "unchanged_span", "root", "witness", "unit"])
def test_full_crosswalk_rejects_population_and_retained_record_drift(payment_list_panel, attack):
    r, g, _, b, a, raw = payment_list_panel
    w = f.payment_list_evidence_crosswalk(r, b, a, source_bytes=raw)
    rows = list(w.rows)
    if attack == "omit":
        rows.pop()
    elif attack == "duplicate":
        rows[-1] = rows[0]
    elif attack == "order":
        rows.reverse()
    elif attack == "unchanged_span":
        index = next(i for i, v in enumerate(rows) if len(v.baseline_span_records) > 1)
        rows[index] = replace(rows[index], baseline_span_records=rows[index].baseline_span_records[:1])
    elif attack == "root":
        w = replace(w, baseline_coverage_root="sha256:" + "0"*64)
    elif attack == "witness":
        rows[0] = replace(rows[0], baseline_witness_root="sha256:" + "0"*64)
    elif attack == "unit":
        rows[0] = replace(rows[0], unit_id=rows[1].unit_id + "wrong")
    w = replace(w, rows=tuple(rows))
    assert f.check_payment_list_evidence_crosswalk(r, g, b, a, w, source_bytes=raw) == (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED,)


def test_unavailable_source_reports_incomplete_without_invented_baseline(payment_list_panel):
    r, g, _, b, a, _ = payment_list_panel
    missing = _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    with pytest.raises(f.PaymentListSourceUnavailableError, match="INCOMPLETE"):
        f.produce_fragment_programme_claims(missing, g, profile_id=_PAYMENT_LIST_PROFILE, **kw)
    c = a.payment_list_extensions[0].candidate
    claimed = f.check_payment_list_candidate(missing, g, b, c, **kw)
    assert all(x.diagnostics == (_LIST_D.DEPENDENCY_UNAVAILABLE, _LIST_D.FAVORABLE_WITHOUT_PROOF) for x in claimed.relation_results)
    assert claimed.expected_decisions == ()
    # Honest retained baseline decisions have no favorable record/receipt.
    decisions = tuple(replace(d, records=tuple(x for x in b.span_disposition_records
        if x.relation_id == d.relation_id and x.atom_id in {v.atom_id for v in c.bindings})) for d in c.decisions)
    honest = replace(c, decisions=decisions)
    unsupported = f.check_payment_list_candidate(missing, g, b, honest, **kw)
    assert not unsupported.violations
    assert all(x.result == "unsupported" and x.expected_records_root is None and x.diagnostics == (_LIST_D.DEPENDENCY_UNAVAILABLE,) for x in unsupported.relation_results)
    assert unsupported.receipt is not None
    e = f.seal_payment_list_evidence_extension(honest, unsupported.receipt)
    assert f.decode_payment_list_evidence_extension_v1(json.dumps(f.payment_list_evidence_extension_projection(e)).encode()).evidence == e
    actual_baseline = f._payment_list_successor_account(r, g, b, (e,), ())
    with pytest.raises(f.PaymentListSourceUnavailableError, match="INCOMPLETE"):
        f.check_fragment_programme_claims(missing, g, actual_baseline, **kw)
    assert _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in f.check_fragment_programme_claims(missing, g, a, **kw)
    omitted = _payment_list_reseal(a, payment_list_extensions=())
    assert _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in f.check_fragment_programme_claims(missing, g, omitted, **kw)


def test_checker_never_calls_producer_meaning_or_decisions(payment_list_panel, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("producer semantics called across independent checking boundary")
    monkeypatch.setattr(f, "_producer_list_meaning", forbidden)
    monkeypatch.setattr(f, "_producer_list_decisions", forbidden)
    monkeypatch.setattr(f, "_produce_payment_list_evidence_account", forbidden)
    assert not _payment_list_independent(payment_list_panel, payment_list_panel[4].payment_list_extensions[0].candidate).violations
    assert _payment_list_check(payment_list_panel, payment_list_panel[4]) == ()


def test_forged_producer_is_blocked_on_full_compute_path(payment_list_panel, monkeypatch):
    original = f._producer_list_meaning
    def forge(view):
        meaning = original(view)
        return replace(meaning, associations=(replace(meaning.associations[0], item_role_id="false-item"),) + meaning.associations[1:])
    monkeypatch.setattr(f, "_producer_list_meaning", forge)
    r, g, _, b, _, raw = payment_list_panel
    result = f.compute_fragment_programme_claims(r, g, profile_id=_PAYMENT_LIST_PROFILE,
        cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys, source_bytes=raw)
    assert _LIST_V.PAYMENT_LIST_SEMANTIC_MISMATCH in result.check_violations
    assert _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in result.check_violations
    assert result.account.atom_dispositions == b.atom_dispositions
    assert result.account.span_disposition_records == b.span_disposition_records
    assert result.account.named_residuals == b.named_residuals


def test_combined_diagnostics_have_stable_stage_order(payment_list_panel):
    e = payment_list_panel[4].payment_list_extensions[0]
    c = e.candidate
    associations = (replace(c.meaning.associations[0], item_role_id="false"),) + c.meaning.associations[1:]
    decisions = (replace(c.decisions[0], rule_id="false"),) + c.decisions[1:]
    c = replace(c, subject=replace(c.subject, j4_completeness_account_root="sha256:"+"0"*64),
        meaning=replace(c.meaning, associations=associations), decisions=decisions)
    checked = _payment_list_independent(payment_list_panel, c)
    assert checked.relation_results[0].diagnostics == (_LIST_D.SOURCE_BINDING_MISMATCH, _LIST_D.SEMANTIC_MISMATCH, _LIST_D.RELATION_MISMATCH, _LIST_D.FAVORABLE_WITHOUT_PROOF)
    assert checked.relation_results[1].diagnostics == (_LIST_D.SOURCE_BINDING_MISMATCH, _LIST_D.SEMANTIC_MISMATCH, _LIST_D.FAVORABLE_WITHOUT_PROOF)
    assert checked.violations == (_LIST_V.SUBJECT_MISMATCH, _LIST_V.PAYMENT_LIST_SEMANTIC_MISMATCH, _LIST_V.PAYMENT_LIST_RELATION_MISMATCH, _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)


def test_actual_unresolved_inline_owner_residual_is_conserved_and_drop_rejected(payment_list_panel, monkeypatch):
    # Synthetic dependency-unavailable control at the public compute seam.
    # It creates the actual expiry residual through its owner, not a hand-built
    # residual assigned to a native list row.
    monkeypatch.setattr(f, "rebind_inline_source_condition", lambda *_args: None)
    r, g, _, b, _, raw = payment_list_panel
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys, source_bytes=raw)
    baseline = f.produce_fragment_programme_claims(r, g, profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION, **kw)
    result = f.compute_fragment_programme_claims(r, g, profile_id=_PAYMENT_LIST_PROFILE, **kw)
    assert result.check_violations == ()
    assert result.account.named_residuals == baseline.named_residuals and result.account.named_residuals
    assert len(result.account.payment_list_extensions) == 1
    assert _LIST_V.RESIDUAL_DROPPED in f.check_fragment_programme_claims(r, g, _payment_list_reseal(result.account, named_residuals=()), **kw)


def test_malformed_unrelated_field_does_not_hide_decidable_failures(payment_list_panel):
    e = payment_list_panel[4].payment_list_extensions[0]
    c = e.candidate
    c = replace(c, subject=replace(c.subject, j4_completeness_account_root=None),
        meaning=replace(c.meaning, associations=(replace(c.meaning.associations[0], item_role_id="false"),) + c.meaning.associations[1:]),
        decisions=(replace(c.decisions[0], rule_id="false"),) + c.decisions[1:])
    result = _payment_list_independent(payment_list_panel, c)
    assert result.receipt is None
    assert result.relation_results[0].diagnostics == (_LIST_D.EVIDENCE_MALFORMED, _LIST_D.SEMANTIC_MISMATCH, _LIST_D.RELATION_MISMATCH, _LIST_D.FAVORABLE_WITHOUT_PROOF)
    assert result.relation_results[1].diagnostics == (_LIST_D.EVIDENCE_MALFORMED, _LIST_D.SEMANTIC_MISMATCH, _LIST_D.FAVORABLE_WITHOUT_PROOF)


def test_zero_extension_crosswalk_has_actual_owner_context(payment_list_panel):
    r, g, _, b, _, raw = payment_list_panel
    a = f._payment_list_successor_account(r, g, b, (), ())
    assert _payment_list_check(payment_list_panel, a) == ()
    w = f.payment_list_evidence_crosswalk(r, b, a, source_bytes=raw)
    assert len(w.rows) == 792 and all(x.transition == "unchanged" for x in w.rows)
    assert f.check_payment_list_evidence_crosswalk(r, g, b, a, w, source_bytes=raw) == ()


def test_other_native_work_keeps_its_own_territorial_residual():
    from tests.test_fi_enactment_genesis_witnesses import _bss_and_bytes_for_work, _genesis_for_produced_bss
    bss, raw, revision = _bss_and_bytes_for_work("2024/716")
    r, g = _genesis_for_produced_bss(bss, raw, revision)
    composition = compute_finland_body_fragment_composition(r, observation_genesis=g)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=composition.cut2.account.account_root,
        ordered_contribution_keys=composition.cut2.account.ordered_contribution_keys, source_bytes=raw)
    b = f.produce_fragment_programme_claims(r, g, profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION, **kw)
    result = f.compute_fragment_programme_claims(r, g, profile_id=_PAYMENT_LIST_PROFILE, **kw)
    a = result.account
    assert result.check_violations == () and a.payment_list_extensions == ()
    assert a.atom_dispositions == b.atom_dispositions and a.named_residuals == b.named_residuals
    assert "unrecovered_territorial_applicability_sec_5" in {x.residual_id for x in a.named_residuals}
    assert a.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("attack", ["non_element_parent", "dangling_intro", "dangling_subsection", "paragraph_eid", "item_parent", "bound_children"])
def test_payment_list_retained_topology_rejects_without_actual_bytes(payment_list_panel, available, attack):
    e = payment_list_panel[4].payment_list_extensions[0]
    c = e.candidate
    j4 = c.j4_contribution
    ledger = list(c.ledger)
    if attack == "non_element_parent":
        index = next(i for i, v in enumerate(ledger) if v.occurrence_id == j4.intro_occurrence_id)
        ledger[index] = replace(ledger[index], node_kind=f.FrozenSyntaxUnitKind.COMMENT, expanded_name=None, attributes=())
    elif attack == "dangling_intro":
        j4 = replace(j4, intro_occurrence_id="missing-intro")
    elif attack == "dangling_subsection":
        j4 = replace(j4, subsection_occurrence_id="missing-subsection")
        c = replace(c, bindings=tuple(replace(b, subsection_occurrence_id="missing-subsection") for b in c.bindings))
    elif attack == "paragraph_eid":
        j4 = replace(j4, items=(replace(j4.items[0], paragraph_eid="missing-eid"),) + j4.items[1:])
    elif attack == "item_parent":
        index = next(i for i, v in enumerate(ledger) if v.occurrence_id == j4.items[0].item_occurrence_id)
        ledger[index] = replace(ledger[index], parent_occurrence_id=j4.items[0].label_occurrence_id)
    else:
        # Keep connected preorder and ordinals while putting a new structural
        # child beneath a channel whose retained grammar requires childless p.
        index = next(i for i, v in enumerate(ledger) if v.occurrence_id == j4.intro_paragraph_occurrence_id)
        extra = replace(ledger[index], occurrence_id="extra-child", parent_occurrence_id=ledger[index].occurrence_id,
            ordinal=0, text=None, atom_id=None, disposition="accepted_structural_boundary", owner_or_residual_id=j4.family_id)
        ledger.insert(index+1, extra)
    c = replace(c, j4_contribution=j4, ledger=tuple(ledger))
    r = payment_list_panel[0] if available else _payment_list_missing_request(payment_list_panel[0])
    checked = f.check_payment_list_candidate(r, payment_list_panel[1], payment_list_panel[3], c,
        cut2_account_root=payment_list_panel[3].cut2_account_root,
        ordered_contribution_keys=payment_list_panel[3].ordered_contribution_keys,
        source_bytes=payment_list_panel[5] if available else None)
    assert _LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED in checked.violations
    assert not checked.expected_decisions
    assert all(_LIST_D.EVIDENCE_MALFORMED in v.diagnostics for v in checked.relation_results)
    if checked.receipt is not None:
        forged = f.seal_payment_list_evidence_extension(c, checked.receipt)
        wire = json.dumps(f.payment_list_evidence_extension_projection(forged)).encode()
        assert f.decode_payment_list_evidence_extension_v1(wire).violations == (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED,)
        account = _payment_list_reseal(payment_list_panel[4], payment_list_extensions=(forged,))
        kwargs: _PaymentListSourceInputs = dict(cut2_account_root=payment_list_panel[3].cut2_account_root,
            ordered_contribution_keys=payment_list_panel[3].ordered_contribution_keys)
        if available:
            kwargs["source_bytes"] = payment_list_panel[5]
        assert _LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED in f.check_fragment_programme_claims(r, payment_list_panel[1], account, **kwargs)


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("changed", [(0, 1), (0,), (1,)])
def test_payment_list_readable_records_survive_unregistered_decision_headers(payment_list_panel, available, changed):
    r, g, _, b, a, raw = payment_list_panel
    c = a.payment_list_extensions[0].candidate
    c = replace(c, decisions=tuple(replace(d, relation_id="unregistered_relation") if i in changed else d
        for i, d in enumerate(c.decisions)))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, c, **kw)
    for i, result in enumerate(checked.relation_results):
        codes = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,))
        if i in changed:
            codes += (_LIST_D.RELATION_MISMATCH,)
        if codes:
            codes += (_LIST_D.FAVORABLE_WITHOUT_PROOF,)
        assert result.diagnostics == codes
        assert result.result == ("violation" if codes else "verified")
    assert checked.receipt is not None
    extension = f.seal_payment_list_evidence_extension(c, checked.receipt)
    assert f.decode_payment_list_evidence_extension_v1(json.dumps(
        f.payment_list_evidence_extension_projection(extension)).encode()).evidence is None
    # Keep every actual baseline row, even when the unchanged relation could
    # independently prove its positives. The candidate records still count.
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    violations = f.check_fragment_programme_claims(request, g, account, **kw)
    assert set(checked.violations) == {_LIST_V.PAYMENT_LIST_RELATION_MISMATCH, _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF}
    assert violations[:len(checked.violations)] == checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("field,value", [("rule_id", "wrong-rule"), ("relation_id", "unregistered_relation"), ("rule_version", 2), ("records", "opposite-reading")])
def test_payment_list_readable_envelopes_survive_malformed_subject(payment_list_panel, available, field, value):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    c = replace(original.candidate,
        subject=replace(original.candidate.subject, j4_completeness_account_root=None),
        decisions=tuple(replace(d, records=tuple(replace(record, conclusion=value) for record in d.records))
            if field == "records" else replace(d, **{field: value}) for d in original.candidate.decisions))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, c, **kw)
    expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,)) + (
        _LIST_D.EVIDENCE_MALFORMED, _LIST_D.RELATION_MISMATCH, _LIST_D.FAVORABLE_WITHOUT_PROOF)
    assert all(result.diagnostics == expected for result in checked.relation_results)
    assert checked.receipt is None and checked.expected_decisions == ()
    # A malformed subject cannot be sealed with a fabricated fresh receipt.
    # Submit the malformed candidate under its old extension and reseal only
    # the enclosing account; the receiver must independently find both defects.
    extension = replace(original, candidate=c)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    assert f.check_fragment_programme_claims(request, g, account, **kw) == (
        _LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED, _LIST_V.PAYMENT_LIST_RELATION_MISMATCH,
        _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)
    assert f.decode_payment_list_evidence_extension_v1(json.dumps(
        f.payment_list_evidence_extension_projection(extension)).encode()).evidence is None
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("attack", ["section_eid", "missing_section_eid", "qualified_section_eid", "j4_and_bindings", "binding", "paragraph_eid"])
def test_payment_list_retained_source_j4_identity_contradictions(payment_list_panel, available, attack):
    r, g, _, b, a, raw = payment_list_panel
    c = a.payment_list_extensions[0].candidate
    ids = {v.atom_id for v in c.bindings}
    # Honest full-span blocking records isolate retained identity consistency
    # from favorable claims and from unavailable actual source proof.
    c = replace(c, decisions=tuple(replace(d, records=tuple(record for record in b.span_disposition_records
        if record.relation_id == d.relation_id and record.atom_id in ids)) for d in c.decisions))
    ledger = list(c.ledger)
    if attack in ("section_eid", "missing_section_eid", "qualified_section_eid", "paragraph_eid"):
        occurrence = c.j4_contribution.items[0].paragraph_occurrence_id if attack == "paragraph_eid" else c.j4_contribution.section_occurrence_id
        index = next(i for i, entry in enumerate(ledger) if entry.occurrence_id == occurrence)
        assert any(attr.expanded_name == "eId" for attr in ledger[index].attributes)
        ledger[index] = replace(ledger[index], attributes=tuple(
            replace(attr, expanded_name=f"{{{f.AKN_NS}}}eId") if attack == "qualified_section_eid" and attr.expanded_name == "eId"
            else replace(attr, exact_value="sec_6") if attr.expanded_name == "eId" else attr
            for attr in ledger[index].attributes if not (attack == "missing_section_eid" and attr.expanded_name == "eId")))
        c = replace(c, ledger=tuple(ledger))
    elif attack == "j4_and_bindings":
        c = replace(c, j4_contribution=replace(c.j4_contribution, section_eid="sec_6"),
            bindings=tuple(replace(binding, section_eid="sec_6") for binding in c.bindings))
    else:
        c = replace(c, bindings=(replace(c.bindings[0], section_eid="sec_6"),) + c.bindings[1:])
    if attack in ("j4_and_bindings", "binding"):
        # Reseal the submitted channel's own commitment so the graph link,
        # rather than a stale atom root, must expose the contradiction.
        c = replace(c, bindings=tuple(replace(binding, atom_root=f.coverage_atom_root_for(
            atom_id=binding.atom_id, revision_id=binding.revision_id, unit_id=binding.unit_id,
            channel=f.CoverageChannel.ELEMENT_TEXT, section_eid=binding.section_eid,
            text_digest=binding.text_digest, text_length=binding.text_length)) for binding in c.bindings))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, c, **kw)
    expected = ((_LIST_D.EVIDENCE_MALFORMED, _LIST_D.SOURCE_BINDING_MISMATCH, _LIST_D.RELATION_MISMATCH)
        if available else (_LIST_D.DEPENDENCY_UNAVAILABLE, _LIST_D.EVIDENCE_MALFORMED))
    assert all(result.diagnostics == expected and result.result == "violation" and result.expected_records_root is None
        for result in checked.relation_results)
    assert checked.expected_decisions == () and checked.receipt is not None
    extension = f.seal_payment_list_evidence_extension(c, checked.receipt)
    decoded = f.decode_payment_list_evidence_extension_v1(json.dumps(
        f.payment_list_evidence_extension_projection(extension)).encode())
    assert decoded.evidence is None and decoded.violations == (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED,)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    assert f.check_fragment_programme_claims(request, g, account, **kw) == checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("malformed", [False, True])
@pytest.mark.parametrize("changed", [(0, 1), (0,), (1,)])
def test_payment_list_record_obligations_ignore_unrelated_associations(payment_list_panel, available, malformed, changed):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    c = replace(original.candidate, decisions=tuple(
        replace(d, records=tuple(replace(record, conclusion="opposite-reading") for record in d.records))
        if i in changed else d for i, d in enumerate(original.candidate.decisions)))
    if malformed:
        c = replace(c, meaning=replace(c.meaning, associations=(
            replace(c.meaning.associations[0], item_role_id=None),) + c.meaning.associations[1:]))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, c, **kw)
    for i, result in enumerate(checked.relation_results):
        expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,))
        if malformed:
            expected += (_LIST_D.EVIDENCE_MALFORMED,)
        if i in changed:
            expected += (_LIST_D.RELATION_MISMATCH,)
        if expected:
            expected += (_LIST_D.FAVORABLE_WITHOUT_PROOF,)
        assert result.diagnostics == expected
    assert (checked.receipt is None) == malformed
    extension = replace(original, candidate=c) if checked.receipt is None else f.seal_payment_list_evidence_extension(c, checked.receipt)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    violations = f.check_fragment_programme_claims(request, g, account, **kw)
    # Retained native decision roots expose a global integrity contradiction
    # even when only one decision changed. Stage 5 precedes favorable claims.
    if malformed:
        assert violations == (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED,
            _LIST_V.PAYMENT_LIST_RELATION_MISMATCH, _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)
    else:
        assert violations[:len(checked.violations)] == checked.violations
    assert _LIST_V.PAYMENT_LIST_RELATION_MISMATCH in violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("malformed", [False, True])
def test_payment_list_source_context_survives_unreadable_subject_root(payment_list_panel, available, malformed):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    c = original.candidate
    ids = {binding.atom_id for binding in c.bindings}
    subject = replace(c.subject, work_id="2023/128")
    if malformed:
        subject = replace(subject, j4_completeness_account_root=None)
    c = replace(c, subject=subject, decisions=tuple(replace(d, records=tuple(record for record in b.span_disposition_records
        if record.relation_id == d.relation_id and record.atom_id in ids)) for d in c.decisions))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, c, **kw)
    expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,))
    if malformed:
        expected += (_LIST_D.EVIDENCE_MALFORMED,)
    expected += (_LIST_D.SOURCE_BINDING_MISMATCH,)
    if available:
        expected += (_LIST_D.RELATION_MISMATCH,)
    assert all(result.diagnostics == expected for result in checked.relation_results)
    assert (checked.receipt is None) == malformed
    extension = replace(original, candidate=c) if checked.receipt is None else f.seal_payment_list_evidence_extension(c, checked.receipt)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    # Retained native root declarations contradict these readable meaning or
    # decision preimages even when unrelated shape failure prevents sealing.
    # This integrity observation needs no actual-source expected-record proof.
    expected_violations = (tuple(dict.fromkeys((*checked.violations, _LIST_V.PAYMENT_LIST_RELATION_MISMATCH)))
        if malformed else checked.violations)
    assert f.check_fragment_programme_claims(request, g, account, **kw) == expected_violations
    assert _LIST_V.SUBJECT_MISMATCH in checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("malformed", ["none", "subject", "decision"])
def test_payment_list_semantics_survive_unrelated_shape_failures(payment_list_panel, available, malformed):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    c = original.candidate
    ids = {binding.atom_id for binding in c.bindings}
    c = replace(c, decisions=tuple(replace(d, records=tuple(record for record in b.span_disposition_records
        if record.relation_id == d.relation_id and record.atom_id in ids)) for d in c.decisions),
        meaning=replace(c.meaning, associations=(replace(c.meaning.associations[0], item_role_id="unknown-role"),) + c.meaning.associations[1:]))
    if malformed == "subject":
        c = replace(c, subject=replace(c.subject, j4_completeness_account_root=None))
    elif malformed == "decision":
        c = replace(c, decisions=(replace(c.decisions[0], rule_version=True), c.decisions[1]))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, c, **kw)
    for result in checked.relation_results:
        expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,))
        if malformed != "none":
            expected += (_LIST_D.EVIDENCE_MALFORMED,)
        expected += (_LIST_D.SEMANTIC_MISMATCH,)
        # A boolean version is unreadable, not a conflicting version. Actual
        # source still independently establishes every residual disagreement.
        if available:
            expected += (_LIST_D.RELATION_MISMATCH,)
        assert result.diagnostics == expected
    assert (checked.receipt is None) == (malformed != "none")
    extension = replace(original, candidate=c) if checked.receipt is None else f.seal_payment_list_evidence_extension(c, checked.receipt)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    # Retained native root declarations contradict these readable meaning or
    # decision preimages even when unrelated shape failure prevents sealing.
    # This integrity observation needs no actual-source expected-record proof.
    expected_violations = (tuple(dict.fromkeys((*checked.violations, _LIST_V.PAYMENT_LIST_RELATION_MISMATCH)))
        if malformed != "none" else checked.violations)
    assert f.check_fragment_programme_claims(request, g, account, **kw) == expected_violations
    assert _LIST_V.PAYMENT_LIST_SEMANTIC_MISMATCH in checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("malformed", [False, True])
@pytest.mark.parametrize("field", ["producer_root", "binding_root", "meaning_root", "checker_subject_root", "decision_roots", "extension_root"])
def test_payment_list_commitments_survive_unreadable_sibling_root(payment_list_panel, available, malformed, field):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    bad_root = "sha256:" + "0" * 64
    extension = replace(original, **{field: (bad_root, original.decision_roots[1]) if field == "decision_roots" else bad_root})
    if malformed:
        extension = replace(extension, checker_root=None)
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    # The public candidate checker has no extension parameter. Its exact
    # candidate stays positive with bytes and claims favorable without them.
    checked = f.check_payment_list_candidate(request, g, b, extension.candidate, **kw)
    assert checked.receipt is not None
    assert all(result.diagnostics == (() if available else (
        _LIST_D.DEPENDENCY_UNAVAILABLE, _LIST_D.FAVORABLE_WITHOUT_PROOF)) for result in checked.relation_results)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    expected = ((_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED,) if malformed else ()) + (
        _LIST_V.PAYMENT_LIST_RELATION_MISMATCH, _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF)
    assert f.check_fragment_programme_claims(request, g, account, **kw) == expected
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("unreadable", ["association", "role", "same_record"])
def test_payment_list_accumulates_readable_peers_across_malformed_components(payment_list_panel, available, unreadable):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    c = original.candidate
    # Two unrelated malformed fields, a malformed edge and a malformed record
    # leave independent source, peer-edge and peer-record contradictions.
    c = replace(c, subject=replace(c.subject, work_id="2023/128", j4_completeness_account_root=None),
        meaning=replace(c.meaning, associations=(replace(c.meaning.associations[0], item_role_id=None),
            replace(c.meaning.associations[1], item_role_id="unknown-role")) + c.meaning.associations[2:]),
        decisions=tuple(replace(d, records=(replace(d.records[0], start=None),
            replace(d.records[1], conclusion="opposite-reading")) + d.records[2:]) for d in c.decisions))
    if unreadable == "role":
        c = replace(c, meaning=replace(c.meaning, roles=(replace(c.meaning.roles[0], role_id=None),) + c.meaning.roles[1:]))
    elif unreadable == "same_record":
        c = replace(c, decisions=tuple(replace(d, records=(
            replace(d.records[0], conclusion="opposite-reading"),) + original.candidate.decisions[i].records[1:])
            for i, d in enumerate(c.decisions)))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, c, **kw)
    expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,)) + (
        _LIST_D.EVIDENCE_MALFORMED, _LIST_D.SOURCE_BINDING_MISMATCH, _LIST_D.SEMANTIC_MISMATCH,
        _LIST_D.RELATION_MISMATCH, _LIST_D.FAVORABLE_WITHOUT_PROOF)
    assert all(result.diagnostics == expected for result in checked.relation_results)
    assert checked.receipt is None and checked.expected_decisions == ()
    account = f._payment_list_successor_account(r, g, b, (replace(original, candidate=c),), ())
    assert f.check_fragment_programme_claims(request, g, account, **kw) == checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


def _payment_list_blocking_candidate(panel):
    _, _, _, baseline, account, _ = panel
    candidate = account.payment_list_extensions[0].candidate
    ids = {binding.atom_id for binding in candidate.bindings}
    return replace(candidate, decisions=tuple(replace(d, records=tuple(
        record for record in baseline.span_disposition_records
        if record.relation_id == d.relation_id and record.atom_id in ids)) for d in candidate.decisions))


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("changed", [(0, 1), (0,), (1,)])
@pytest.mark.parametrize("flag", [True, None, 0, "", False], ids=["true", "null", "zero", "empty", "false"])
def test_payment_list_typed_flags_and_actual_record_dependencies(payment_list_panel, available, changed, flag):
    r, g, _, b, _, raw = payment_list_panel
    honest = _payment_list_blocking_candidate(payment_list_panel)
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    control = f.check_payment_list_candidate(request, g, b, honest, **kw)
    assert control.receipt is not None
    control_extension = f.seal_payment_list_evidence_extension(honest, control.receipt)
    candidate = replace(honest, decisions=tuple(replace(d, records=(
        replace(d.records[0], blocks_relation=flag),) + d.records[1:]) if index in changed else d
        for index, d in enumerate(honest.decisions)))
    checked = f.check_payment_list_candidate(request, g, b, candidate, **kw)
    malformed = type(flag) is not bool
    assert (checked.receipt is None) == malformed
    assert checked.expected_decisions == ()
    for index, result in enumerate(checked.relation_results):
        expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,))
        if malformed:
            expected += (_LIST_D.EVIDENCE_MALFORMED,)
        # Each actual native expectation disagrees with fourteen unchanged,
        # readable residual peers, independently of the first record's flag.
        if available or (flag is False and index in changed):
            expected += (_LIST_D.RELATION_MISMATCH,)
        if flag is False and index in changed:
            expected += (_LIST_D.FAVORABLE_WITHOUT_PROOF,)
        assert result.diagnostics == expected
    # Retain the actual non-favorable control receipt for malformed subjects.
    # Never seal a shape-invalid candidate or synthesize its checker subject.
    if malformed:
        extension = replace(control_extension, candidate=candidate)
    else:
        assert checked.receipt is not None
        extension = f.seal_payment_list_evidence_extension(candidate, checked.receipt)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    if not available and flag is True:
        assert control.violations == ()
        with pytest.raises(f.PaymentListSourceUnavailableError, match="INCOMPLETE"):
            f.check_fragment_programme_claims(request, g, account, **kw)
    else:
        assert f.check_fragment_programme_claims(request, g, account, **kw) == checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("unreadable", ["none", "intro_binding", "item_binding", "item_role", "number_start"])
@pytest.mark.parametrize("contradiction", ["none", "dangling", "reference_point", "reference_text"])
def test_payment_list_incidence_obligations_have_local_operands(payment_list_panel, available, unreadable, contradiction):
    r, g, _, b, _, raw = payment_list_panel
    candidate = _payment_list_blocking_candidate(payment_list_panel)
    associations = list(candidate.meaning.associations)
    ref_index = next(index for index, value in enumerate(associations) if type(value) is f.ListActReferenceV1)
    if contradiction == "dangling":
        associations[0] = replace(associations[0], item_role_id="unknown-role")
    elif contradiction == "reference_point":
        associations[ref_index] = replace(associations[ref_index], point=2)
    elif contradiction == "reference_text":
        value = associations[ref_index]
        associations[ref_index] = replace(value, subdivision_span=replace(value.subdivision_span,
            source_text="X" * len(value.subdivision_span.source_text)))
    if unreadable == "number_start":
        value = associations[ref_index]
        associations[ref_index] = replace(value, number_span=replace(value.number_span, start=None))
    candidate = replace(candidate, meaning=replace(candidate.meaning, associations=tuple(associations)))
    if unreadable in ("intro_binding", "item_binding"):
        bindings = list(candidate.bindings)
        bindings[0 if unreadable == "intro_binding" else 10] = None
        candidate = replace(candidate, bindings=tuple(bindings))
    elif unreadable == "item_role":
        roles = list(candidate.meaning.roles)
        roles[10] = replace(roles[10], role_id=None)
        candidate = replace(candidate, meaning=replace(candidate.meaning, roles=tuple(roles)))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, candidate, **kw)
    for result in checked.relation_results:
        assert (_LIST_D.SEMANTIC_MISMATCH in result.diagnostics) == (contradiction != "none")
        assert (_LIST_D.EVIDENCE_MALFORMED in result.diagnostics) == (unreadable != "none")
        assert (_LIST_D.RELATION_MISMATCH in result.diagnostics) == available
        assert _LIST_D.FAVORABLE_WITHOUT_PROOF not in result.diagnostics
        assert result.diagnostics == tuple(code for code in _LIST_D if code in result.diagnostics)
    assert (checked.receipt is None) == (unreadable != "none")
    if checked.receipt is not None:
        extension = f.seal_payment_list_evidence_extension(candidate, checked.receipt)
    else:
        # A real honest unsupported receipt; the malformed candidate gets none.
        honest = _payment_list_blocking_candidate(payment_list_panel)
        control = f.check_payment_list_candidate(request, g, b, honest, **kw)
        assert control.receipt is not None
        extension = replace(f.seal_payment_list_evidence_extension(honest, control.receipt), candidate=candidate)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    if not available and unreadable == "none" and contradiction == "none":
        with pytest.raises(f.PaymentListSourceUnavailableError, match="INCOMPLETE"):
            f.check_fragment_programme_claims(request, g, account, **kw)
    else:
        violations = f.check_fragment_programme_claims(request, g, account, **kw)
        assert (_LIST_V.PAYMENT_LIST_SEMANTIC_MISMATCH in violations) == (contradiction != "none")
        assert (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED in violations) == (unreadable != "none")
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("unreadable", ["none", "meaning", "first_decision", "binding", "receipt"])
@pytest.mark.parametrize("root_field", ["binding_root", "meaning_root", "first_decision_root", "second_decision_root",
    "producer_root", "checker_subject_root", "checker_root", "extension_root"])
def test_payment_list_commitment_dag_requires_exact_preimages(payment_list_panel, available, unreadable, root_field):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    candidate = original.candidate
    extension = original
    if unreadable == "meaning":
        candidate = replace(candidate, meaning=replace(candidate.meaning, associations=(
            replace(candidate.meaning.associations[0], item_role_id=None),) + candidate.meaning.associations[1:]))
    elif unreadable == "first_decision":
        decision = candidate.decisions[0]
        candidate = replace(candidate, decisions=(replace(decision, records=(
            replace(decision.records[0], blocks_relation=None),) + decision.records[1:]), candidate.decisions[1]))
    elif unreadable == "binding":
        candidate = replace(candidate, bindings=(None,) + candidate.bindings[1:])
    elif unreadable == "receipt":
        extension = replace(extension, checker_receipt=replace(extension.checker_receipt, relation_results=(None, None)))
    extension = replace(extension, candidate=candidate)
    bad_root = "sha256:" + "0" * 64
    if root_field in ("first_decision_root", "second_decision_root"):
        roots = list(extension.decision_roots)
        roots[0 if root_field == "first_decision_root" else 1] = bad_root
        corrupted = replace(extension, decision_roots=tuple(roots))
    else:
        corrupted = replace(extension, **{root_field: bad_root})
    # A retained parent-root declaration is an integrity operand, even if its
    # underlying component cannot decode. Every corrupt root here has either
    # its own readable preimage or a readable dependent edge/cross-link.
    # Neither observation supplies a missing complete producer/checker subject.
    assert f._list_readable_commitments_match(extension)
    assert not f._list_readable_commitments_match(corrupted)
    if root_field in ("first_decision_root", "second_decision_root"):
        roots = list(extension.decision_roots)
        roots[0 if root_field == "first_decision_root" else 1] = None
        absent = replace(extension, decision_roots=tuple(roots))
    else:
        absent = replace(extension, **{root_field: None})
    # Missing root syntax skips only its dependent comparisons. With no
    # remaining contradiction, it cannot fabricate an integrity mismatch.
    assert f._list_readable_commitments_match(absent)
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, candidate, **kw)
    assert (checked.receipt is None) == (unreadable in ("meaning", "first_decision", "binding"))
    assert all(_LIST_D.RELATION_MISMATCH not in result.diagnostics for result in checked.relation_results)
    account = f._payment_list_successor_account(r, g, b, (corrupted,), ())
    violations = f.check_fragment_programme_claims(request, g, account, **kw)
    assert _LIST_V.PAYMENT_LIST_RELATION_MISMATCH in violations
    assert (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED in violations) == (unreadable != "none")
    assert _LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("terminal", ["remaining_residual", "construction_accounted", "unknown-terminal"])
@pytest.mark.parametrize("malformed_flag", [False, True])
def test_payment_list_terminal_codec_and_flag_dependencies(payment_list_panel, available, terminal, malformed_flag):
    r, g, _, b, _, raw = payment_list_panel
    honest = _payment_list_blocking_candidate(payment_list_panel)
    candidate = replace(honest, decisions=tuple(replace(d, records=(replace(d.records[0],
        terminal=terminal, blocks_relation=None if malformed_flag else True),) + d.records[1:]) for d in honest.decisions))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, candidate, **kw)
    malformed = malformed_flag or terminal == "unknown-terminal"
    favorable = terminal == "construction_accounted"
    for result in checked.relation_results:
        expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,))
        if malformed:
            expected += (_LIST_D.EVIDENCE_MALFORMED,)
        if available or favorable:
            expected += (_LIST_D.RELATION_MISMATCH,)
        if favorable:
            expected += (_LIST_D.FAVORABLE_WITHOUT_PROOF,)
        assert result.diagnostics == expected
    assert (checked.receipt is None) == malformed
    if checked.receipt is None:
        control = f.check_payment_list_candidate(request, g, b, honest, **kw)
        assert control.receipt is not None
        extension = replace(f.seal_payment_list_evidence_extension(honest, control.receipt), candidate=candidate)
    else:
        extension = f.seal_payment_list_evidence_extension(candidate, checked.receipt)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    if not available and not malformed and not favorable:
        with pytest.raises(f.PaymentListSourceUnavailableError, match="INCOMPLETE"):
            f.check_fragment_programme_claims(request, g, account, **kw)
    else:
        assert f.check_fragment_programme_claims(request, g, account, **kw) == checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("changed", [0, 1])
def test_payment_list_registered_terminal_preserves_canonical_comparison(payment_list_panel, available, changed):
    r, g, _, b, a, raw = payment_list_panel
    original = a.payment_list_extensions[0]
    candidate = replace(original.candidate, decisions=tuple(replace(d, records=(
        replace(d.records[0], terminal="remaining_residual"),) + d.records[1:]) if index == changed else d
        for index, d in enumerate(original.candidate.decisions)))
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    checked = f.check_payment_list_candidate(request, g, b, candidate, **kw)
    assert checked.receipt is not None
    for index, result in enumerate(checked.relation_results):
        assert (_LIST_D.RELATION_MISMATCH in result.diagnostics) == (index == changed)
        assert (_LIST_D.FAVORABLE_WITHOUT_PROOF in result.diagnostics) == (not available or index == changed)
        assert _LIST_D.EVIDENCE_MALFORMED not in result.diagnostics
    extension = f.seal_payment_list_evidence_extension(candidate, checked.receipt)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    violations = f.check_fragment_programme_claims(request, g, account, **kw)
    assert violations[:len(checked.violations)] == checked.violations
    assert _LIST_V.PAYMENT_LIST_RELATION_MISMATCH in violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("relation", [_LIST_T, _LIST_G])
@pytest.mark.parametrize("claim", ["baseline", "blocking", "null", "zero", "empty", "false",
    "terminal", "conclusion", "both", "terminal_null_flag", "unknown_terminal"])
def test_payment_list_outer_records_use_typed_claim_operands(payment_list_panel, available, relation, claim):
    r, g, _, b, a, raw = payment_list_panel
    base = f._payment_list_successor_account(r, g, b, (), ())
    ids = {binding.atom_id for binding in a.payment_list_extensions[0].candidate.bindings}
    index = next(i for i, record in enumerate(base.span_disposition_records)
        if record.atom_id in ids and record.relation_id == relation)
    original = base.span_disposition_records[index]
    record = original if claim == "baseline" else replace(original, grammar_id=f._PAYMENT_LIST_GRAMMAR)
    flags = {"null": None, "zero": 0, "empty": "", "false": False, "terminal_null_flag": None}
    if claim in flags:
        record = replace(record, blocks_relation=flags[claim])
    if claim in ("terminal", "both", "terminal_null_flag"):
        record = replace(record, terminal=f.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED)
    if claim in ("conclusion", "both"):
        record = replace(record, conclusion="no_temporal_occurrence" if relation == _LIST_T else "no_fragment_member_edge")
    if claim == "unknown_terminal":
        record = replace(record, terminal="unknown-terminal")
    records = base.span_disposition_records[:index] + (record,) + base.span_disposition_records[index + 1:]
    account = _payment_list_reseal(base, span_disposition_records=records)
    assert account.payment_list_extensions == ()
    assert account.atom_dispositions == b.atom_dispositions
    assert account.named_residuals == b.named_residuals
    assert account.span_disposition_records[:index] == base.span_disposition_records[:index]
    assert account.span_disposition_records[index + 1:] == base.span_disposition_records[index + 1:]
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    malformed = claim in ("null", "zero", "empty", "terminal_null_flag", "unknown_terminal")
    favorable = claim in ("false", "terminal", "conclusion", "both", "terminal_null_flag")
    expected = (_LIST_V.PAYMENT_LIST_EVIDENCE_MALFORMED,) if malformed else ()
    if available and claim != "baseline":
        expected += (_LIST_V.ATOM_TOTALITY,)
    if favorable:
        expected += (_LIST_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF,)
    if available and claim != "baseline":
        expected += (_LIST_V.ACCOUNT_ROOT,)
    if not available and not expected:
        with pytest.raises(f.PaymentListSourceUnavailableError, match="INCOMPLETE"):
            f.check_fragment_programme_claims(request, g, account, **kw)
    else:
        assert f.check_fragment_programme_claims(request, g, account, **kw) == expected


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("changed", [0, 1])
@pytest.mark.parametrize("contradict_record", [False, True])
@pytest.mark.parametrize("basis", ["native", "residual"])
@pytest.mark.parametrize("field,value,malformed,contradict_header", [
    ("rule_version", 1, False, False),
    ("rule_version", None, True, False), ("rule_version", False, True, False),
    ("rule_version", -1, True, False),
    ("relation_id", None, True, False), ("relation_id", False, True, False),
    ("rule_id", None, True, False), ("rule_id", False, True, False),
    ("rule_version", 2, False, True), ("relation_id", "wrong-relation", False, True),
    ("rule_id", "wrong-rule", False, True),
])
def test_payment_list_headers_skip_only_unreadable_operands(
    payment_list_panel, available, changed, contradict_record, basis, field, value, malformed, contradict_header,
):
    r, g, _, b, a, raw = payment_list_panel
    honest = a.payment_list_extensions[0].candidate if basis == "native" else _payment_list_blocking_candidate(payment_list_panel)
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    control = f.check_payment_list_candidate(request, g, b, honest, **kw)
    assert control.receipt is not None
    control_result = "verified" if available and basis == "native" else "unsupported" if not available and basis == "residual" else "violation"
    assert all(result.result == control_result for result in control.relation_results)
    decision = replace(honest.decisions[changed], **{field: value})
    if contradict_record:
        decision = replace(decision, records=(replace(decision.records[0], start=1),) + decision.records[1:])
    candidate = replace(honest, decisions=honest.decisions[:changed] + (decision,) + honest.decisions[changed + 1:])
    checked = f.check_payment_list_candidate(request, g, b, candidate, **kw)
    assert (checked.receipt is None) == malformed
    for index, result in enumerate(checked.relation_results):
        expected = () if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,)
        if malformed:
            expected += (_LIST_D.EVIDENCE_MALFORMED,)
        if (available and basis == "residual") or (index == changed and (contradict_header or contradict_record)):
            expected += (_LIST_D.RELATION_MISMATCH,)
        if basis == "native" and expected:
            expected += (_LIST_D.FAVORABLE_WITHOUT_PROOF,)
        assert result.diagnostics == expected
        assert result.expected_records_root is None or not expected
    if checked.receipt is None:
        # Retain the real honest receipt; never mint one for malformed input.
        extension = replace(f.seal_payment_list_evidence_extension(honest, control.receipt), candidate=candidate)
    else:
        extension = f.seal_payment_list_evidence_extension(candidate, checked.receipt)
    account = f._payment_list_successor_account(r, g, b, (extension,), checked.expected_decisions)
    if not available and not checked.violations:
        with pytest.raises(f.PaymentListSourceUnavailableError, match="INCOMPLETE"):
            f.check_fragment_programme_claims(request, g, account, **kw)
    else:
        assert f.check_fragment_programme_claims(request, g, account, **kw) == checked.violations
    assert account.named_residuals == b.named_residuals
    accepted = {d.relation_id for d in checked.expected_decisions}
    for relation in (_LIST_T, _LIST_G):
        if relation not in accepted:
            assert tuple(row for row in account.atom_dispositions if row.relation_id == relation) == tuple(
                row for row in b.atom_dispositions if row.relation_id == relation)
            assert tuple(record for record in account.span_disposition_records if record.relation_id == relation) == tuple(
                record for record in b.span_disposition_records if record.relation_id == relation)


@pytest.mark.parametrize("available", [True, False])
@pytest.mark.parametrize("changed", [0, 1])
@pytest.mark.parametrize("contradiction", [False, True])
@pytest.mark.parametrize("surface", ["header_peer", "record_start", "record_end"])
def test_payment_list_envelope_comparisons_require_canonical_operands(payment_list_panel, available, changed, contradiction, surface):
    r, g, _, b, _, raw = payment_list_panel
    honest = _payment_list_blocking_candidate(payment_list_panel)
    request = r if available else _payment_list_missing_request(r)
    kw: _PaymentListSourceInputs = dict(cut2_account_root=b.cut2_account_root, ordered_contribution_keys=b.ordered_contribution_keys)
    if available:
        kw["source_bytes"] = raw
    control = f.check_payment_list_candidate(request, g, b, honest, **kw)
    assert control.receipt is not None
    decision = honest.decisions[changed]
    if surface == "header_peer":
        decision = replace(decision, rule_version=None, rule_id="wrong-rule" if contradiction else decision.rule_id)
    else:
        record = replace(decision.records[0], **{"start" if surface == "record_start" else "end": -1})
        decision = replace(decision, records=(record,) + decision.records[1:], rule_id="wrong-rule" if contradiction else decision.rule_id)
    candidate = replace(honest, decisions=honest.decisions[:changed] + (decision,) + honest.decisions[changed + 1:])
    checked = f.check_payment_list_candidate(request, g, b, candidate, **kw)
    assert checked.receipt is None and checked.expected_decisions == ()
    for index, result in enumerate(checked.relation_results):
        expected = (() if available else (_LIST_D.DEPENDENCY_UNAVAILABLE,)) + (_LIST_D.EVIDENCE_MALFORMED,)
        if available or (index == changed and contradiction):
            expected += (_LIST_D.RELATION_MISMATCH,)
        assert result.diagnostics == expected
    extension = replace(f.seal_payment_list_evidence_extension(honest, control.receipt), candidate=candidate)
    account = f._payment_list_successor_account(r, g, b, (extension,), ())
    assert f.check_fragment_programme_claims(request, g, account, **kw) == checked.violations
    assert account.atom_dispositions == b.atom_dispositions
    assert account.span_disposition_records == b.span_disposition_records
    assert account.named_residuals == b.named_residuals


_COMBINED_PROFILE = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_EVIDENCE
_COMBINED_V = f.FpcpCheckViolation


@pytest.fixture(scope="module")
def combined_panel():
    request, genesis, composition, baseline, raw = _span_native()
    result = f.compute_fragment_programme_claims(
        request,
        genesis,
        profile_id=_COMBINED_PROFILE,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    )
    assert result.check_violations == ()
    return request, genesis, composition, baseline, result.account, raw


def _combined_check(panel, account, *, request=None, raw=None):
    r, g, _, b, _, source = panel
    return f.check_fragment_programme_claims(
        r if request is None else request,
        g,
        account,
        cut2_account_root=b.cut2_account_root,
        ordered_contribution_keys=b.ordered_contribution_keys,
        source_bytes=source if raw is None else raw,
    )


def _combined_reseal(account, **changes):
    account = replace(account, **changes)
    coverage = f.coverage_account_root_for(
        atom_roots=tuple(a.atom_root for a in account.coverage_atoms),
        disposition_witness_roots=tuple(r.witness_root for r in account.atom_dispositions),
    )
    account = replace(account, coverage_account_root=coverage)
    return replace(account, account_root=f._recomputed_account_root(account))


def test_combined_native_positive_and_helpers_withheld(combined_panel):
    r, g, composition, baseline, account, raw = combined_panel
    assert account.profile_id == _COMBINED_PROFILE
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert len(account.table_extensions) == 2
    assert len(account.payment_list_extensions) == 1
    assert tuple(e.candidate.section_eid for e in account.table_extensions) == ("sec_6", "sec_7")
    subjects = [e.candidate.subject for e in account.table_extensions] + [
        e.candidate.subject for e in account.payment_list_extensions
    ]
    assert all(s == subjects[0] for s in subjects)
    assert account.named_residuals == baseline.named_residuals
    assert account.span_supersession == baseline.span_supersession
    assert _combined_check(combined_panel, account) == ()
    _assert_helpers_literal_false(r, g, composition.cut2)
    assert not shared_exact_checked_account_ready(
        account,
        (),
        r,
        g,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )


def test_combined_full_crosswalk_68_transitions(combined_panel):
    r, _g, _c, baseline, account, raw = combined_panel
    crosswalk = f.combined_table_list_evidence_crosswalk(r, baseline, account, source_bytes=raw)
    assert crosswalk.version == "fi.fpcp.table_list_crosswalk.v1"
    assert len(crosswalk.rows) == 792
    assert len({(row.revision_id, row.atom_id, row.relation_id) for row in crosswalk.rows}) == 792
    table_rows = [row for row in crosswalk.rows if row.transition == "checked_table_successor"]
    list_rows = [row for row in crosswalk.rows if row.transition == "checked_list_successor"]
    unchanged = [row for row in crosswalk.rows if row.transition == "unchanged"]
    assert len(table_rows) == 38 and len(list_rows) == 30 and len(unchanged) == 724
    table_keys = {(row.atom_id, row.relation_id) for row in table_rows}
    list_keys = {(row.atom_id, row.relation_id) for row in list_rows}
    assert table_keys.isdisjoint(list_keys)
    for row in table_rows:
        assert all(x is not None for x in (
            row.table_source_binding_root, row.table_meaning_root,
            row.table_producer_decision_root, row.table_checker_root,
        ))
        assert (row.list_binding_root, row.list_meaning_root,
                row.list_producer_decision_root, row.list_checker_root) == (None,) * 4
        assert row.successor_disposition.disposition is f.AtomDispositionKind.RELATION_SPAN_ACCOUNTED
    for row in list_rows:
        assert all(x is not None for x in (
            row.list_binding_root, row.list_meaning_root,
            row.list_producer_decision_root, row.list_checker_root,
        ))
        assert (row.table_source_binding_root, row.table_meaning_root,
                row.table_producer_decision_root, row.table_checker_root) == (None,) * 4
    assert any(len(row.baseline_span_records) > 1 for row in unchanged)
    for row in unchanged:
        assert row.baseline_disposition == row.successor_disposition
        assert row.baseline_span_records == row.successor_span_records
        assert (row.table_source_binding_root, row.list_binding_root) == (None, None)
    assert f.check_combined_table_list_evidence_crosswalk(
        r, _g, baseline, account, crosswalk, source_bytes=raw
    ) == ()
    projection = f.combined_table_list_evidence_crosswalk_projection(crosswalk)
    assert isinstance(projection["rows"], list) and len(projection["rows"]) == 792


def test_combined_checker_independent_of_family_producers(combined_panel, monkeypatch):
    def forbidden(*_a, **_k):
        raise AssertionError("combined checker re-entered family producer")

    monkeypatch.setattr(f, "_producer_grid_meaning", forbidden)
    monkeypatch.setattr(f, "_producer_grid_decisions", forbidden)
    monkeypatch.setattr(f, "_producer_list_meaning", forbidden)
    monkeypatch.setattr(f, "_producer_list_decisions", forbidden)
    original = f.produce_fragment_programme_claims

    def forbid_combined(*args, **kwargs):
        if kwargs.get("profile_id") == _COMBINED_PROFILE:
            raise AssertionError("combined checker re-entered combined producer")
        return original(*args, **kwargs)

    monkeypatch.setattr(f, "produce_fragment_programme_claims", forbid_combined)
    assert _combined_check(combined_panel, combined_panel[4]) == ()


def test_combined_omitted_family_and_both_empty_still_withheld(combined_panel):
    _r, _g, _c, baseline, account, _raw = combined_panel
    table_only = _combined_reseal(account, payment_list_extensions=())
    # Dropping list extensions without restoring those 30 keys fails totality.
    assert _COMBINED_V.ATOM_TOTALITY in _combined_check(combined_panel, table_only)
    list_only = _combined_reseal(account, table_extensions=())
    assert _COMBINED_V.ATOM_TOTALITY in _combined_check(combined_panel, list_only)
    empty = f._table_list_successor_account(
        combined_panel[0], combined_panel[1], baseline, (), (), (), (),
    )
    assert empty.table_extensions == () and empty.payment_list_extensions == ()
    assert empty.atom_dispositions == baseline.atom_dispositions
    assert _combined_check(combined_panel, empty) == ()
    assert empty.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD


def test_combined_conflict_preserves_baseline_keys(combined_panel):
    r, g, _c, baseline, account, raw = combined_panel
    list_ext = account.payment_list_extensions[0]
    # Force overlapping keys by grafting a table decision record id into list.
    table_key = next(
        (rec.atom_id, rec.relation_id)
        for ext in account.table_extensions
        for dec in ext.candidate.decisions
        for rec in dec.records
    )
    forged_records = tuple(
        replace(rec, atom_id=table_key[0], relation_id=table_key[1]) if i == 0 else rec
        for i, rec in enumerate(list_ext.candidate.decisions[0].records)
    )
    forged_decision = replace(list_ext.candidate.decisions[0], records=forged_records)
    forged_candidate = replace(
        list_ext.candidate,
        decisions=(forged_decision,) + list_ext.candidate.decisions[1:],
    )
    # Keep honest receipt seal; checker must still see conflict or favorable-without-proof.
    forged_ext = replace(list_ext, candidate=forged_candidate)
    forged = _combined_reseal(account, payment_list_extensions=(forged_ext,))
    violations = _combined_check(combined_panel, forged)
    assert violations
    assert (
        _COMBINED_V.COMBINED_EVIDENCE_CONFLICT in violations
        or _COMBINED_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF in violations
        or _COMBINED_V.ATOM_TOTALITY in violations
    )


@pytest.mark.parametrize("attack", ["omit", "duplicate", "order", "root", "witness"])
def test_combined_crosswalk_rejects_population_drift(combined_panel, attack):
    r, g, _c, baseline, account, raw = combined_panel
    w = f.combined_table_list_evidence_crosswalk(r, baseline, account, source_bytes=raw)
    rows = list(w.rows)
    if attack == "omit":
        rows.pop()
    elif attack == "duplicate":
        rows[-1] = rows[0]
    elif attack == "order":
        rows.reverse()
    elif attack == "root":
        w = replace(w, baseline_coverage_root="sha256:" + "0" * 64)
    elif attack == "witness":
        rows[0] = replace(rows[0], baseline_witness_root="sha256:" + "0" * 64)
    w = replace(w, rows=tuple(rows))
    assert f.check_combined_table_list_evidence_crosswalk(
        r, g, baseline, account, w, source_bytes=raw
    ) == (_COMBINED_V.COMBINED_EVIDENCE_MALFORMED,)


@pytest.mark.parametrize(
    "profile",
    [
        f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST,
        f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION,
        f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_EVIDENCE,
        f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_PAYMENT_LIST_EVIDENCE,
    ],
)
def test_historical_profiles_reject_combined_both_families(combined_panel, profile):
    r, g, _c, baseline, account, raw = combined_panel
    original = f.produce_fragment_programme_claims(
        r,
        g,
        profile_id=profile,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    )
    with pytest.raises(ValueError, match="fpcp_combined_evidence_malformed|fpcp_table_evidence_malformed|fpcp_payment_list_evidence_malformed"):
        f.fragment_programme_claim_account_root_for(
            profile_id=original.profile_id,
            work_id=original.work_id,
            bound_bss_claim_root=original.bound_bss_claim_root,
            bound_bss_source_set_root=original.bound_bss_source_set_root,
            int_p_bank_root=original.int_p_bank_root,
            cut2_account_root=original.cut2_account_root,
            ordered_contribution_keys=original.ordered_contribution_keys,
            occurrence_evidence_roots=(),
            member_summary_roots=(),
            attachment_evidence_root=None,
            grouping_disposition=original.grouping.disposition,
            grouping_evidence_root=original.grouping.grouping_evidence_root,
            residual_roots=(),
            coverage_account_root=original.coverage_account_root,
            empty_coverage_roots=(),
            outcome=original.outcome,
            table_extensions=account.table_extensions,
            payment_list_extensions=account.payment_list_extensions,
        )


def test_combined_composition_entry_still_refuses_non_j3(combined_panel):
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        _successor_profile_account,
    )

    r, g, composition, _b, account, _raw = combined_panel
    opted = _opted(r, g, _COMBINED_PROFILE)
    assert opted.fpcp.account.profile_id == f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_FIRST
    _assert_cut4_missing_semantics(opted)
    computation = replace(composition.fpcp, account=account, profile_id=_COMBINED_PROFILE)
    assert _successor_profile_account(computation) is None


def test_combined_actual_unresolved_residual_drop_rejected(combined_panel, monkeypatch):
    # Synthetic dependency-unavailable control creates the actual expiry residual
    # through its owner; native 2023/127 otherwise has empty named_residuals.
    monkeypatch.setattr(f, "rebind_inline_source_condition", lambda *_args: None)
    r, g, _c, b, _account, raw = combined_panel
    kw = dict(
        cut2_account_root=b.cut2_account_root,
        ordered_contribution_keys=b.ordered_contribution_keys,
        source_bytes=raw,
    )
    baseline = f.produce_fragment_programme_claims(
        r, g, profile_id=f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_DISPOSITION, **kw
    )
    result = f.compute_fragment_programme_claims(r, g, profile_id=_COMBINED_PROFILE, **kw)
    assert result.check_violations == ()
    assert result.account.named_residuals == baseline.named_residuals
    assert result.account.named_residuals
    assert len(result.account.table_extensions) == 2
    assert len(result.account.payment_list_extensions) == 1
    forged = _combined_reseal(result.account, named_residuals=())
    assert _COMBINED_V.RESIDUAL_DROPPED in f.check_fragment_programme_claims(r, g, forged, **kw)


def test_combined_unavailable_source_raises_after_retained(combined_panel):
    r, g, _c, baseline, account, _raw = combined_panel
    request = _payment_list_missing_request(r)
    kw = dict(
        cut2_account_root=account.cut2_account_root,
        ordered_contribution_keys=account.ordered_contribution_keys,
    )
    empty = f._table_list_successor_account(r, g, baseline, (), (), (), ())
    with pytest.raises(f.GridSourceUnavailableError, match="INCOMPLETE"):
        f.check_fragment_programme_claims(request, g, empty, **kw)


def _combined_e0(combined_panel):
    r, g, _c, baseline, _account, _raw = combined_panel
    return f._table_list_successor_account(r, g, baseline, (), (), (), ())


def test_combined_e0_list_grammar_favorable_matches_design_control1(combined_panel):
    # Design §4.2.5 control 1 available tuple (COMB-IMPL-FAV-1 acceptance).
    e0 = _combined_e0(combined_panel)
    assert _combined_check(combined_panel, e0) == ()
    s0 = e0.span_disposition_records[40]
    forged = replace(
        s0,
        grammar_id=f._PAYMENT_LIST_GRAMMAR,
        blocks_relation=False,
        terminal=f.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
        conclusion="no_temporal_occurrence",
        retained_classification=None,
    )
    spans = list(e0.span_disposition_records)
    spans[40] = forged
    account = _combined_reseal(e0, span_disposition_records=tuple(spans))
    assert _combined_check(combined_panel, account) == (
        _COMBINED_V.ATOM_TOTALITY,
        _COMBINED_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF,
        _COMBINED_V.ACCOUNT_ROOT,
    )


def test_combined_e0_table_grammar_favorable_does_not_emit_list(combined_panel):
    # COMB-IMPL-FAV-1: table-grammar span must not trip list favorable.
    e0 = _combined_e0(combined_panel)
    s0 = e0.span_disposition_records[40]
    forged = replace(
        s0,
        grammar_id=f._GRANT_GRID_GRAMMAR,
        blocks_relation=False,
        terminal=f.SpanDispositionTerminal.CONSTRUCTION_ACCOUNTED,
        conclusion="no_temporal_occurrence",
        retained_classification=None,
    )
    spans = list(e0.span_disposition_records)
    spans[40] = forged
    account = _combined_reseal(e0, span_disposition_records=tuple(spans))
    violations = _combined_check(combined_panel, account)
    assert _COMBINED_V.ATOM_TOTALITY in violations
    assert _COMBINED_V.TABLE_FAVORABLE_WITHOUT_PROOF in violations
    assert _COMBINED_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF not in violations
    assert _COMBINED_V.ACCOUNT_ROOT in violations


def test_combined_e0_disposition_only_does_not_invent_table_favorable(combined_panel):
    # COMB-IMPL-FAV-2: untagged disposition forge → no family favorable codes.
    e0 = _combined_e0(combined_panel)
    blocking = next(
        row for row in e0.atom_dispositions if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
    )
    forged_row = f._rewrite_disposition_row(
        blocking,
        disposition=f.AtomDispositionKind.RELATION_SPAN_ACCOUNTED,
        irrelevance_rule_id=None,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
        retained_classification=None,
    )
    rows = tuple(forged_row if row is blocking else row for row in e0.atom_dispositions)
    account = _combined_reseal(e0, atom_dispositions=rows)
    violations = _combined_check(combined_panel, account)
    assert _COMBINED_V.ATOM_TOTALITY in violations
    assert _COMBINED_V.ACCOUNT_ROOT in violations
    assert _COMBINED_V.TABLE_FAVORABLE_WITHOUT_PROOF not in violations
    assert _COMBINED_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF not in violations


def test_combined_blocking_family_grammar_does_not_attribute_favorable(combined_panel):
    # COMB-IMPL-FAV-2 residual: blocking family grammar + favorable disposition
    # must not invent TABLE/LIST favorable codes.
    e0 = _combined_e0(combined_panel)
    blocking = next(
        row for row in e0.atom_dispositions if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
    )
    s0 = next(
        span
        for span in e0.span_disposition_records
        if (span.atom_id, span.relation_id) == (blocking.atom_id, blocking.relation_id)
    )
    forged_row = f._rewrite_disposition_row(
        blocking,
        disposition=f.AtomDispositionKind.RELATION_SPAN_ACCOUNTED,
        irrelevance_rule_id=None,
        residual_id=None,
        consumed_span_start=None,
        consumed_span_end=None,
        retained_classification=None,
    )
    rows = tuple(forged_row if row is blocking else row for row in e0.atom_dispositions)
    for grammar in (f._GRANT_GRID_GRAMMAR, f._PAYMENT_LIST_GRAMMAR):
        span = replace(
            s0,
            grammar_id=grammar,
            blocks_relation=True,
            terminal=f.SpanDispositionTerminal.REMAINING_RESIDUAL,
            retained_classification=None,
        )
        spans = tuple(span if item is s0 else item for item in e0.span_disposition_records)
        account = _combined_reseal(e0, atom_dispositions=rows, span_disposition_records=spans)
        violations = _combined_check(combined_panel, account)
        assert _COMBINED_V.ATOM_TOTALITY in violations
        assert _COMBINED_V.ACCOUNT_ROOT in violations
        assert _COMBINED_V.TABLE_FAVORABLE_WITHOUT_PROOF not in violations
        assert _COMBINED_V.PAYMENT_LIST_FAVORABLE_WITHOUT_PROOF not in violations


_HEADING_PROFILE = (
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_CONSTRUCTION
)
_HEADING_GAP = f.FPCP_HEADING_CONTEXTUAL_CONSTRUCTION_GAP_V1


def test_heading_construction_pin_is_full_text_not_a_prefix():
    assert f.heading_construction_pin_matches("sec_1", "Soveltamisala")
    assert not f.heading_construction_pin_matches("sec_1", "Soveltamisala ja muuta")
    assert not f.heading_construction_pin_matches("sec_1", "Soveltamis")
    assert not f.heading_construction_pin_matches("sec_2", "Soveltamisala")
    assert not f.heading_construction_pin_matches("sec_9", "Voimaantulo")
    assert not f.heading_construction_pin_matches(None, "Soveltamisala")


def test_heading_construction_names_gap_and_keeps_rows_blocking(combined_panel):
    request, genesis, _composition, baseline, combined, raw = combined_panel
    again = f.produce_fragment_programme_claims(
        request,
        genesis,
        profile_id=_COMBINED_PROFILE,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    )
    assert again == combined
    account = f.produce_fragment_programme_claims(
        request,
        genesis,
        profile_id=_HEADING_PROFILE,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    )
    assert account.profile_id == _HEADING_PROFILE
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert account.table_extensions == combined.table_extensions
    assert account.payment_list_extensions == combined.payment_list_extensions
    gaps = [
        row
        for row in account.atom_dispositions
        if row.retained_classification == _HEADING_GAP
    ]
    assert len(gaps) == 16
    assert {row.residual_id for row in gaps} == {_HEADING_GAP}
    assert {row.disposition for row in gaps} == {
        f.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
    }
    assert all(row.irrelevance_rule_id is None for row in gaps)

    def blocking(rows):
        return sum(
            1 for row in rows if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
        )

    assert blocking(account.atom_dispositions) == blocking(combined.atom_dispositions)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()
    assert not shared_exact_checked_account_ready(
        account,
        (),
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )


def test_heading_construction_forged_discharge_fails(combined_panel):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = f.produce_fragment_programme_claims(
        request,
        genesis,
        profile_id=_HEADING_PROFILE,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    )
    gap = next(row for row in account.atom_dispositions if row.residual_id == _HEADING_GAP)
    forged_row = f._rewrite_disposition_row(
        gap,
        disposition=f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=f.FPCP_IRREL_TEMPORAL_HEADING_TITLE_TOKEN_V1,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=13,
        retained_classification=None,
    )
    rows = tuple(forged_row if row is gap else row for row in account.atom_dispositions)
    forged = _combined_reseal(account, atom_dispositions=rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)


def test_heading_construction_checker_does_not_call_its_producer(combined_panel, monkeypatch):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = f.produce_fragment_programme_claims(
        request,
        genesis,
        profile_id=_HEADING_PROFILE,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    )

    def forbidden(*_args, **_kwargs):
        raise AssertionError("heading checker re-entered heading producer")

    monkeypatch.setattr(f, "_produce_heading_construction_account", forbidden)
    monkeypatch.setattr(f, "_mark_heading_construction_gap", forbidden)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()


_TOPIC_PROFILE = (
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_HEADING_TOPIC_RELATION
)
_TOPIC_RULE = f.FPCP_HEADING_TOPIC_NO_TG_RELATION_V1
_SEC3_ELIGIBILITY = "tuen myöntämistä koskevana vuonna"
_SEC8_PROVISO = (
    "Tässä asetuksessa tarkoitettu korvaus myönnetään, jollei Euroopan "
    "komission sitä koskevasta päätöksestä muuta johdu."
)


def _heading_blocking_count(rows) -> int:
    return sum(1 for row in rows if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS)


def _produce_profile(panel, profile_id):
    request, genesis, _composition, baseline, _combined, raw = panel
    return f.produce_fragment_programme_claims(
        request,
        genesis,
        profile_id=profile_id,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    )


def test_heading_topic_id_is_exact_pin_not_a_suffix():
    assert f.heading_topic_id("sec_1", "Soveltamisala") == "heading_topic_scope_v1"
    assert f.heading_topic_id("sec_4", "Luonnonhaittakorvauksen maksamisen yleiset edellytykset") == (
        "heading_topic_payment_conditions_v1"
    )
    assert f.heading_topic_id(
        "sec_4", "Luonnonhaittakorvauksen maksamisen yleiset edellytykset"
    ) != "heading_topic_granting_conditions_v1"
    assert f.heading_topic_id(
        "sec_7", "Maatilan koon vaikutus luonnonhaittakorvauksen määrään"
    ) == "heading_topic_farm_size_v1"
    assert f.heading_topic_id(
        "sec_8", "Euroopan komission päätöksen huomioon ottaminen"
    ) == "heading_topic_commission_decision_v1"
    assert f.heading_topic_id("sec_1", "Soveltamisala tulee voimaan") is None
    assert f.heading_topic_id("sec_1", "Soveltamisala ja muuta") is None
    assert f.heading_topic_id("sec_2", "Soveltamisala") is None
    assert f.heading_topic_id("sec_9", "Voimaantulo") is None
    assert f.heading_topic_id(None, "Soveltamisala") is None


def test_heading_topic_relation_discharges_only_sixteen_heading_rows(combined_panel):
    request, genesis, composition, baseline, combined, raw = combined_panel
    assert _produce_profile(combined_panel, _COMBINED_PROFILE) == combined
    gap = _produce_profile(combined_panel, _HEADING_PROFILE)
    assert _produce_profile(combined_panel, _HEADING_PROFILE) == gap
    account = _produce_profile(combined_panel, _TOPIC_PROFILE)
    assert account.profile_id == _TOPIC_PROFILE
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert account.table_extensions == gap.table_extensions == combined.table_extensions
    assert account.payment_list_extensions == gap.payment_list_extensions
    assert account.span_disposition_records == gap.span_disposition_records
    assert account.span_supersession == gap.span_supersession
    assert account.temporal_occurrences == gap.temporal_occurrences
    assert account.grouping == gap.grouping
    assert account.grouping.edges == ()
    assert account.member_bundles == gap.member_bundles
    assert account.named_residuals == gap.named_residuals
    assert all(
        occurrence.construction_family_id != "heading_topic_commission_decision_v1"
        for occurrence in account.temporal_occurrences
    )

    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    gap_rows = {(row.atom_id, row.relation_id): row for row in gap.atom_dispositions}
    discharged = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _TOPIC_RULE
    ]
    assert len(discharged) == 16
    sections: dict[str, set[str]] = {}
    for row in discharged:
        atom = atoms[row.atom_id]
        text = f._atom_text(request, atom)
        assert atom.channel is f.CoverageChannel.ELEMENT_TEXT
        assert row.disposition is f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        assert row.residual_id is None
        assert row.retained_classification == f.heading_topic_id(atom.section_eid, text)
        assert row.consumed_span_start == 0
        assert row.consumed_span_end == len(text) == atom.text_length
        assert atom.section_eid is not None
        sections.setdefault(atom.section_eid, set()).add(row.relation_id)
        assert _SEC3_ELIGIBILITY not in text
        assert _SEC8_PROVISO not in text
        assert "Voimaantulo" not in text
    assert set(sections) == {f"sec_{index}" for index in range(1, 9)}
    assert all(
        relations
        == {
            f.TEMPORAL_APPLICABILITY_POPULATION,
            f.GENESIS_GROUPING_DEPENDENCY_POPULATION,
        }
        for relations in sections.values()
    )
    assert sections["sec_4"] and all(
        row.retained_classification == "heading_topic_payment_conditions_v1"
        for row in discharged
        if atoms[row.atom_id].section_eid == "sec_4"
    )
    assert _heading_blocking_count(account.atom_dispositions) == (
        _heading_blocking_count(gap.atom_dispositions) - 16
    )
    for row in account.atom_dispositions:
        previous = gap_rows[(row.atom_id, row.relation_id)]
        if row.irrelevance_rule_id == _TOPIC_RULE:
            assert previous.residual_id == _HEADING_GAP
            assert previous.disposition is f.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            continue
        assert row == previous

    def rows_with(snippet: str):
        ids = {
            atom.atom_id
            for atom in account.coverage_atoms
            if snippet in f._atom_text(request, atom)
        }
        assert ids
        return [row for row in account.atom_dispositions if row.atom_id in ids]

    for snippet in (_SEC3_ELIGIBILITY, _SEC8_PROVISO, "Voimaantulo"):
        matched = rows_with(snippet)
        assert matched
        assert all(row.irrelevance_rule_id != _TOPIC_RULE for row in matched)
        assert all(
            row == gap_rows[(row.atom_id, row.relation_id)] for row in matched
        )
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()
    assert not shared_exact_checked_account_ready(
        account,
        (),
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_heading_topic_forged_discharge_and_wrong_topic_fail(combined_panel):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _TOPIC_PROFILE)
    blocking = next(
        row
        for row in account.atom_dispositions
        if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
    )
    extra = f._rewrite_disposition_row(
        blocking,
        disposition=f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=_TOPIC_RULE,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=1,
        retained_classification="heading_topic_scope_v1",
    )
    extra_rows = tuple(extra if row is blocking else row for row in account.atom_dispositions)
    forged_extra = _combined_reseal(account, atom_dispositions=extra_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_extra,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)

    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    sec_4 = next(
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _TOPIC_RULE
        and atoms[row.atom_id].section_eid == "sec_4"
    )
    wrong = replace(sec_4, retained_classification="heading_topic_granting_conditions_v1")
    wrong_rows = tuple(wrong if row is sec_4 else row for row in account.atom_dispositions)
    forged_topic = _combined_reseal(account, atom_dispositions=wrong_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_topic,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)


def test_heading_topic_checker_does_not_call_its_producer(combined_panel, monkeypatch):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _TOPIC_PROFILE)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("topic checker re-entered topic producer")

    monkeypatch.setattr(f, "_produce_heading_topic_relation_account", forbidden)
    monkeypatch.setattr(f, "_mark_heading_topic_relation", forbidden)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()


_SIGNATORY_PROFILE = (
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SIGNATORY_IDENTITY
)
_SIGNATORY_RULE = f.FPCP_SIGNATORY_IDENTITY_NO_TG_RELATION_V1
_SIGNATORY_PLACE_DATE = "Helsingissä 26.1.2023"


def _signatory_unit(unit_id, local_name, text, children=(), attributes=()):
    return f.FinlandFrozenSyntaxUnit(
        unit_id=unit_id,
        kind=f.FrozenSyntaxUnitKind.ELEMENT,
        namespace_uri="http://docs.oasis-open.org/legaldocml/ns/akn/3.0",
        local_name=local_name,
        attributes=attributes,
        text=text,
        tail=None,
        children=children,
        source_path="",
        document_order_index=0,
    )


def _signatory_tree(*, person_text="Antti Kurvinen", parent_local="signature", place=True):
    person = _signatory_unit("u://0/3/1/1/0/1/0/1", "person", person_text)
    pair = _signatory_unit("u://0/3/1/1/0/1/0", parent_local, None, children=(person,))
    children = [pair]
    if place:
        children.insert(0, _signatory_unit("u://0/3/1/1/0/0", "p", _SIGNATORY_PLACE_DATE))
    content = _signatory_unit("u://0/3/1/1/0", "content", None, children=tuple(children))
    container = _signatory_unit(
        "u://0/3/1/1",
        "hcontainer",
        None,
        children=(content,),
        attributes=(("name", "signatures"),),
    )
    units = {}

    def walk(unit):
        units[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    walk(container)
    return units


def _signatory_id(units, text, unit_id="u://0/3/1/1/0/1/0/1", section_eid=None):
    return f.signatory_identity_id_in_units(
        units,
        unit_id=unit_id,
        section_eid=section_eid,
        channel=f.CoverageChannel.ELEMENT_TEXT,
        text=text,
    )


def test_signatory_identity_needs_the_signature_leaf_not_a_suffix():
    units = _signatory_tree()
    assert _signatory_id(units, "Antti Kurvinen") == "signatory_person_antti_kurvinen_v1"
    assert _signatory_id(units, "Antti Kurvinen tulee voimaan") is None
    assert _signatory_id(_signatory_tree(parent_local="p"), "Antti Kurvinen") is None
    assert _signatory_id(_signatory_tree(place=False), "Antti Kurvinen") is None
    assert _signatory_id(units, "Antti Kurvinen", section_eid="sec_1") is None
    assert _signatory_id(
        units, _SIGNATORY_PLACE_DATE, unit_id="u://0/3/1/1/0/0"
    ) is None
    role_leaf = _signatory_unit("u://0/3/1/1/0/1/0/1", "role", "Antti Kurvinen")
    pair = _signatory_unit("u://0/3/1/1/0/1/0", "signature", None, children=(role_leaf,))
    place = _signatory_unit("u://0/3/1/1/0/0", "p", _SIGNATORY_PLACE_DATE)
    content = _signatory_unit("u://0/3/1/1/0", "content", None, children=(place, pair))
    container = _signatory_unit(
        "u://0/3/1/1",
        "hcontainer",
        None,
        children=(content,),
        attributes=(("name", "signatures"),),
    )
    renamed = {}

    def walk(unit):
        renamed[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    walk(container)
    assert _signatory_id(renamed, "Antti Kurvinen") is None


def test_signatory_identity_discharges_only_eight_leaves(combined_panel):
    request, genesis, composition, baseline, _combined, raw = combined_panel
    topic = _produce_profile(combined_panel, _TOPIC_PROFILE)
    assert _produce_profile(combined_panel, _TOPIC_PROFILE) == topic
    account = _produce_profile(combined_panel, _SIGNATORY_PROFILE)
    assert account.profile_id == _SIGNATORY_PROFILE
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert account.table_extensions == topic.table_extensions
    assert account.payment_list_extensions == topic.payment_list_extensions
    assert account.span_disposition_records == topic.span_disposition_records
    assert account.temporal_occurrences == topic.temporal_occurrences
    assert account.grouping == topic.grouping
    assert account.grouping.edges == ()
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    topic_rows = {(row.atom_id, row.relation_id): row for row in topic.atom_dispositions}
    discharged = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _SIGNATORY_RULE
    ]
    assert len(discharged) == 8
    units = {}
    for row in discharged:
        atom = atoms[row.atom_id]
        text = f._atom_text(request, atom)
        assert atom.section_eid is None
        assert atom.channel is f.CoverageChannel.ELEMENT_TEXT
        assert row.disposition is f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        assert row.residual_id is None
        assert row.retained_classification == f.signatory_identity_id(request, atom)
        assert row.consumed_span_start == 0
        assert row.consumed_span_end == len(text) == atom.text_length
        assert text != _SIGNATORY_PLACE_DATE
        units.setdefault(atom.unit_id, set()).add(row.relation_id)
    assert set(units) == {
        "u://0/3/1/1/0/1/0/0",
        "u://0/3/1/1/0/1/0/1",
        "u://0/3/1/1/0/1/1/0",
        "u://0/3/1/1/0/1/1/1",
    }
    assert all(
        relations
        == {
            f.TEMPORAL_APPLICABILITY_POPULATION,
            f.GENESIS_GROUPING_DEPENDENCY_POPULATION,
        }
        for relations in units.values()
    )
    assert all(
        row.retained_classification == "signatory_person_suvi_ruuska_v1"
        for row in discharged
        if atoms[row.atom_id].unit_id == "u://0/3/1/1/0/1/1/1"
    )
    assert _heading_blocking_count(account.atom_dispositions) == (
        _heading_blocking_count(topic.atom_dispositions) - 8
    )
    for row in account.atom_dispositions:
        previous = topic_rows[(row.atom_id, row.relation_id)]
        if row.irrelevance_rule_id == _SIGNATORY_RULE:
            assert previous.disposition is f.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            assert previous.residual_id is None
            continue
        assert row == previous

    def rows_with_exact(text: str):
        ids = {
            atom.atom_id
            for atom in account.coverage_atoms
            if f._atom_text(request, atom) == text
        }
        assert ids
        return [row for row in account.atom_dispositions if row.atom_id in ids]

    for text in (
        _SIGNATORY_PLACE_DATE,
        "2023",
        "127/2023",
        "Valtioneuvoston asetus luonnonhaittakorvauksesta",
    ):
        matched = rows_with_exact(text)
        assert all(row == topic_rows[(row.atom_id, row.relation_id)] for row in matched)
        assert all(row.irrelevance_rule_id != _SIGNATORY_RULE for row in matched)
    for snippet in (_SEC3_ELIGIBILITY, _SEC8_PROVISO, "nojalla:", "2021/2115"):
        ids = {
            atom.atom_id
            for atom in account.coverage_atoms
            if snippet in f._atom_text(request, atom)
        }
        assert ids
        matched = [row for row in account.atom_dispositions if row.atom_id in ids]
        assert all(row.irrelevance_rule_id != _SIGNATORY_RULE for row in matched)
        assert all(row == topic_rows[(row.atom_id, row.relation_id)] for row in matched)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()
    assert not shared_exact_checked_account_ready(
        account,
        (),
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_signatory_identity_forged_discharge_and_wrong_id_fail(combined_panel):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _SIGNATORY_PROFILE)
    blocking = next(
        row
        for row in account.atom_dispositions
        if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
    )
    extra = f._rewrite_disposition_row(
        blocking,
        disposition=f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=_SIGNATORY_RULE,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=1,
        retained_classification="signatory_person_antti_kurvinen_v1",
    )
    extra_rows = tuple(extra if row is blocking else row for row in account.atom_dispositions)
    forged_extra = _combined_reseal(account, atom_dispositions=extra_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_extra,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    person = next(
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _SIGNATORY_RULE
        and atoms[row.atom_id].unit_id == "u://0/3/1/1/0/1/1/1"
    )
    wrong = replace(
        person, retained_classification="signatory_role_agriculture_minister_v1"
    )
    wrong_rows = tuple(wrong if row is person else row for row in account.atom_dispositions)
    forged_id = _combined_reseal(account, atom_dispositions=wrong_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_id,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)


def test_signatory_identity_checker_does_not_call_its_producer(combined_panel, monkeypatch):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _SIGNATORY_PROFILE)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("signatory checker re-entered signatory producer")

    monkeypatch.setattr(f, "_produce_signatory_identity_account", forbidden)
    monkeypatch.setattr(f, "_mark_signatory_identity", forbidden)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()


_WORK_TITLE_PROFILE = f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_WORK_TITLE
_WORK_TITLE_RULE = f.FPCP_WORK_TITLE_NO_TG_RELATION_V1
_WORK_TITLE_TEXT = "Valtioneuvoston asetus luonnonhaittakorvauksesta"
_WORK_TITLE_RETAINED = "work_title_natural_handicap_decree_v1"


def _work_title_tree(*, title_text=_WORK_TITLE_TEXT, parent_local="p", number=True, title_local="docTitle"):
    title = _signatory_unit("u://0/1/0/1", title_local, title_text)
    children = [title]
    if number:
        children.insert(0, _signatory_unit("u://0/1/0/0", "docNumber", "127/2023"))
    paragraph = _signatory_unit("u://0/1/0", parent_local, None, children=tuple(children))
    preface = _signatory_unit("u://0/1", "preface", None, children=(paragraph,))
    units = {}

    def walk(unit):
        units[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    walk(preface)
    return units


def _work_title_id(units, text, unit_id="u://0/1/0/1", section_eid=None):
    return f.work_title_id_in_units(
        units,
        unit_id=unit_id,
        section_eid=section_eid,
        channel=f.CoverageChannel.ELEMENT_TEXT,
        text=text,
    )


def test_work_title_needs_the_preface_leaf_not_a_suffix():
    units = _work_title_tree()
    assert _work_title_id(units, _WORK_TITLE_TEXT) == _WORK_TITLE_RETAINED
    assert _work_title_id(units, _WORK_TITLE_TEXT + " tulee voimaan") is None
    assert _work_title_id(_work_title_tree(parent_local="preface"), _WORK_TITLE_TEXT) is None
    assert _work_title_id(_work_title_tree(number=False), _WORK_TITLE_TEXT) is None
    assert _work_title_id(units, _WORK_TITLE_TEXT, section_eid="sec_1") is None
    assert _work_title_id(units, "127/2023", unit_id="u://0/1/0/0") is None
    numbered = _work_title_tree()
    numbered["u://0/1/0/0"] = _signatory_unit(
        "u://0/1/0/0", "docTitle", _WORK_TITLE_TEXT
    )
    assert _work_title_id(numbered, _WORK_TITLE_TEXT, unit_id="u://0/1/0/0") is None


def test_work_title_discharges_only_the_preface_leaf(combined_panel):
    request, genesis, composition, baseline, _combined, raw = combined_panel
    signatory = _produce_profile(combined_panel, _SIGNATORY_PROFILE)
    assert _produce_profile(combined_panel, _SIGNATORY_PROFILE) == signatory
    account = _produce_profile(combined_panel, _WORK_TITLE_PROFILE)
    assert account.profile_id == _WORK_TITLE_PROFILE
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert account.span_disposition_records == signatory.span_disposition_records
    assert account.temporal_occurrences == signatory.temporal_occurrences
    assert account.grouping == signatory.grouping
    assert account.grouping.edges == ()
    assert account.table_extensions == signatory.table_extensions
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    previous_rows = {
        (row.atom_id, row.relation_id): row for row in signatory.atom_dispositions
    }
    discharged = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _WORK_TITLE_RULE
    ]
    assert len(discharged) == 2
    assert {atoms[row.atom_id].unit_id for row in discharged} == {"u://0/1/0/1"}
    assert {row.relation_id for row in discharged} == {
        f.TEMPORAL_APPLICABILITY_POPULATION,
        f.GENESIS_GROUPING_DEPENDENCY_POPULATION,
    }
    for row in discharged:
        atom = atoms[row.atom_id]
        text = f._atom_text(request, atom)
        assert text == _WORK_TITLE_TEXT
        assert atom.section_eid is None
        assert row.disposition is f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        assert row.residual_id is None
        assert row.retained_classification == _WORK_TITLE_RETAINED
        assert row.retained_classification == f.work_title_id(request, atom)
        assert row.consumed_span_start == 0
        assert row.consumed_span_end == len(text) == 48
    assert _heading_blocking_count(account.atom_dispositions) == (
        _heading_blocking_count(signatory.atom_dispositions) - 2
    )
    for row in account.atom_dispositions:
        previous = previous_rows[(row.atom_id, row.relation_id)]
        if row.irrelevance_rule_id == _WORK_TITLE_RULE:
            assert previous.disposition is f.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            assert previous.residual_id is None
            continue
        assert row == previous
    for text in ("2023", "127/2023", _SIGNATORY_PLACE_DATE):
        ids = {
            atom.atom_id
            for atom in account.coverage_atoms
            if f._atom_text(request, atom) == text
        }
        assert ids
        matched = [row for row in account.atom_dispositions if row.atom_id in ids]
        assert all(row.irrelevance_rule_id != _WORK_TITLE_RULE for row in matched)
        assert all(row == previous_rows[(row.atom_id, row.relation_id)] for row in matched)
    for snippet in (_SEC3_ELIGIBILITY, _SEC8_PROVISO, "nojalla:", "2021/2115"):
        ids = {
            atom.atom_id
            for atom in account.coverage_atoms
            if snippet in f._atom_text(request, atom)
        }
        assert ids
        matched = [row for row in account.atom_dispositions if row.atom_id in ids]
        assert all(row.irrelevance_rule_id != _WORK_TITLE_RULE for row in matched)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()
    assert not shared_exact_checked_account_ready(
        account,
        (),
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_work_title_forged_discharge_and_wrong_id_fail(combined_panel):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _WORK_TITLE_PROFILE)
    blocking = next(
        row
        for row in account.atom_dispositions
        if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
    )
    extra = f._rewrite_disposition_row(
        blocking,
        disposition=f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=_WORK_TITLE_RULE,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=1,
        retained_classification=_WORK_TITLE_RETAINED,
    )
    extra_rows = tuple(extra if row is blocking else row for row in account.atom_dispositions)
    forged_extra = _combined_reseal(account, atom_dispositions=extra_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_extra,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)
    title = next(
        row for row in account.atom_dispositions if row.irrelevance_rule_id == _WORK_TITLE_RULE
    )
    wrong = replace(title, retained_classification="work_title_other_v1")
    wrong_rows = tuple(wrong if row is title else row for row in account.atom_dispositions)
    forged_id = _combined_reseal(account, atom_dispositions=wrong_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_id,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)


def test_work_title_checker_does_not_call_its_producer(combined_panel, monkeypatch):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _WORK_TITLE_PROFILE)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("work-title checker re-entered its producer")

    monkeypatch.setattr(f, "_produce_work_title_account", forbidden)
    monkeypatch.setattr(f, "_mark_work_title", forbidden)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()


_CITATION_PROFILE = (
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_PRELIMINARY_CITATION
)
_CITATION_RULE = f.FPCP_PRELIMINARY_CITATION_NO_TG_RELATION_V1
_CITATION_TEXT = (
    "Euroopan parlamentin ja neuvoston asetus (EU) 2021/2115 "
    "(32021R2115) EUVL L 435, 6.12.2021, s. 1"
)
_CITATION_RETAINED = "preliminary_work_citation_eu_2021_2115_v1"
_CITATION_UNIT = "u://0/3/1/0/0/0"


def _citation_tree(
    *,
    text=_CITATION_TEXT,
    parent_local="content",
    extra_child=False,
    container_name="preliminaryWork",
    conclusions_name="conclusions",
):
    leaf = _signatory_unit(_CITATION_UNIT, "p", text)
    children = [leaf]
    if extra_child:
        children.append(_signatory_unit("u://0/3/1/0/0/1", "p", "x"))
    content = _signatory_unit(
        "u://0/3/1/0/0", parent_local, None, children=tuple(children)
    )
    preliminary = _signatory_unit(
        "u://0/3/1/0",
        "hcontainer",
        None,
        children=(content,),
        attributes=(("name", container_name),),
    )
    conclusions = _signatory_unit(
        "u://0/3/1",
        "hcontainer",
        None,
        children=(preliminary,),
        attributes=(("name", conclusions_name),),
    )
    units = {}

    def walk(unit):
        units[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    walk(conclusions)
    return units


def _citation_id(units, text, unit_id=_CITATION_UNIT, section_eid=None):
    return f.preliminary_citation_id_in_units(
        units,
        unit_id=unit_id,
        section_eid=section_eid,
        channel=f.CoverageChannel.ELEMENT_TEXT,
        text=text,
    )


def test_preliminary_citation_needs_the_closed_partition():
    units = _citation_tree()
    assert len(_CITATION_TEXT) == 96
    assert _citation_id(units, _CITATION_TEXT) == _CITATION_RETAINED
    assert _citation_id(units, _CITATION_TEXT + " tulee voimaan") is None
    assert _citation_id(_citation_tree(parent_local="p"), _CITATION_TEXT) is None
    assert _citation_id(_citation_tree(extra_child=True), _CITATION_TEXT) is None
    assert _citation_id(_citation_tree(container_name="signatures"), _CITATION_TEXT) is None
    assert _citation_id(_citation_tree(conclusions_name="body"), _CITATION_TEXT) is None
    assert _citation_id(units, _CITATION_TEXT, section_eid="sec_1") is None
    assert _citation_id(units, "Helsingissä 26.1.2023", unit_id="u://0/3/1/1/0/0") is None


def test_preliminary_citation_discharges_only_that_leaf(combined_panel):
    request, genesis, composition, baseline, _combined, raw = combined_panel
    work_title = _produce_profile(combined_panel, _WORK_TITLE_PROFILE)
    assert _produce_profile(combined_panel, _WORK_TITLE_PROFILE) == work_title
    account = _produce_profile(combined_panel, _CITATION_PROFILE)
    assert account.profile_id == _CITATION_PROFILE
    assert account.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert account.span_disposition_records == work_title.span_disposition_records
    assert account.temporal_occurrences == work_title.temporal_occurrences
    assert account.grouping == work_title.grouping
    assert account.grouping.edges == ()
    assert account.table_extensions == work_title.table_extensions
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    previous_rows = {
        (row.atom_id, row.relation_id): row for row in work_title.atom_dispositions
    }
    discharged = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _CITATION_RULE
    ]
    assert len(discharged) == 2
    assert {atoms[row.atom_id].unit_id for row in discharged} == {_CITATION_UNIT}
    assert {row.relation_id for row in discharged} == {
        f.TEMPORAL_APPLICABILITY_POPULATION,
        f.GENESIS_GROUPING_DEPENDENCY_POPULATION,
    }
    for row in discharged:
        atom = atoms[row.atom_id]
        text = f._atom_text(request, atom)
        assert text == _CITATION_TEXT
        assert atom.section_eid is None
        assert row.disposition is f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        assert row.residual_id is None
        assert row.retained_classification == _CITATION_RETAINED
        assert row.retained_classification == f.preliminary_citation_id(request, atom)
        assert row.consumed_span_start == 0
        assert row.consumed_span_end == len(text) == 96
    assert _heading_blocking_count(account.atom_dispositions) == (
        _heading_blocking_count(work_title.atom_dispositions) - 2
    )
    for row in account.atom_dispositions:
        previous = previous_rows[(row.atom_id, row.relation_id)]
        if row.irrelevance_rule_id == _CITATION_RULE:
            assert previous.disposition is f.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            assert previous.residual_id is None
            continue
        assert row == previous
    for text in ("2023", "127/2023", _SIGNATORY_PLACE_DATE):
        ids = {
            atom.atom_id
            for atom in account.coverage_atoms
            if f._atom_text(request, atom) == text
        }
        assert ids
        matched = [row for row in account.atom_dispositions if row.atom_id in ids]
        assert all(row.irrelevance_rule_id != _CITATION_RULE for row in matched)
        assert all(row == previous_rows[(row.atom_id, row.relation_id)] for row in matched)
    for snippet in (_SEC3_ELIGIBILITY, _SEC8_PROVISO, "nojalla:"):
        ids = {
            atom.atom_id
            for atom in account.coverage_atoms
            if snippet in f._atom_text(request, atom)
        }
        assert ids
        matched = [row for row in account.atom_dispositions if row.atom_id in ids]
        assert all(row.irrelevance_rule_id != _CITATION_RULE for row in matched)
    sec1 = [
        row
        for row in account.atom_dispositions
        if atoms[row.atom_id].unit_id == "u://0/3/0/0/2/0/0"
    ]
    assert sec1
    assert all(row == previous_rows[(row.atom_id, row.relation_id)] for row in sec1)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()
    assert not shared_exact_checked_account_ready(
        account,
        (),
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_preliminary_citation_forged_discharge_and_wrong_id_fail(combined_panel):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _CITATION_PROFILE)
    blocking = next(
        row
        for row in account.atom_dispositions
        if row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
    )
    extra = f._rewrite_disposition_row(
        blocking,
        disposition=f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=_CITATION_RULE,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=1,
        retained_classification=_CITATION_RETAINED,
    )
    extra_rows = tuple(
        extra if row is blocking else row for row in account.atom_dispositions
    )
    forged_extra = _combined_reseal(account, atom_dispositions=extra_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_extra,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)
    citation = next(
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id == _CITATION_RULE
    )
    wrong = replace(citation, retained_classification="preliminary_citation_other_v1")
    wrong_rows = tuple(
        wrong if row is citation else row for row in account.atom_dispositions
    )
    forged_id = _combined_reseal(account, atom_dispositions=wrong_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_id,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)


def test_preliminary_citation_checker_does_not_call_its_producer(
    combined_panel, monkeypatch
):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _CITATION_PROFILE)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("citation checker re-entered its producer")

    monkeypatch.setattr(f, "_produce_preliminary_citation_account", forbidden)
    monkeypatch.setattr(f, "_mark_preliminary_citation", forbidden)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()


from lawvm.finland.enactment_genesis.furniture_source_construction import (
    DOCUMENT_NUMBER_RETAINED,
    DOCUMENT_NUMBER_TEXT,
    DOCUMENT_NUMBER_UNIT,
    DOCUMENT_TITLE_TEXT,
    DOCUMENT_YEAR_RETAINED,
    DOCUMENT_YEAR_TEXT,
    DOCUMENT_YEAR_UNIT,
    FORMULA_CITE_SURFACE,
    FORMULA_RETAINED,
    FORMULA_TEXT,
    FORMULA_UNIT,
    FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1,
    FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1,
    FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1,
    FURNITURE_RULE_IDS,
    ORIGINAL_REVISION_ID,
    ORIGINAL_WORK_ID,
    PROPRIETARY_SOURCE,
    SIGNING_DATE,
    SIGNING_RETAINED,
    SIGNING_TEXT,
    SIGNING_UNIT,
    enacting_formula_partition,
    furniture_relation_in_units,
    signing_line_date,
)
from lawvm.finland.enactment_genesis.operative_source_construction import (
    OPERATIVE_RETAINED_IDS,
    OPERATIVE_RULE_IDS,
    SEC2_GROUPING_RETAINED,
    SEC2_TEMPORAL_RETAINED,
    SEC2_UNIT,
    SEC3_GROUPING_RETAINED,
    SEC3_TEMPORAL_RETAINED,
    SEC3_UNIT,
    SEC4_GROUPING_RETAINED,
    SEC4_TEMPORAL_RETAINED,
    SEC4_UNIT,
    SEC8_GROUPING_RETAINED,
    SEC8_TEMPORAL_RETAINED,
    SEC8_UNIT,
)
from lawvm.finland.fi_dates import FiDateForm, match_fi_date
from lawvm.finland.legal_surface.delegation_parse import extract_authority_bases
from lawvm.finland.references.ref_mention_extractor import (
    PlainTextStatuteCitationRecognizer,
)

_SOURCE_CONSTRUCTION_PROFILE = (
    f.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_SPAN_TABLE_LIST_SOURCE_CONSTRUCTION
)
_OPERATIVE_UNITS = (SEC2_UNIT, SEC3_UNIT, SEC4_UNIT, SEC8_UNIT)
_OPERATIVE_RETAINED_BY_UNIT = {
    SEC2_UNIT: (SEC2_TEMPORAL_RETAINED, SEC2_GROUPING_RETAINED),
    SEC3_UNIT: (SEC3_TEMPORAL_RETAINED, SEC3_GROUPING_RETAINED),
    SEC4_UNIT: (SEC4_TEMPORAL_RETAINED, SEC4_GROUPING_RETAINED),
    SEC8_UNIT: (SEC8_TEMPORAL_RETAINED, SEC8_GROUPING_RETAINED),
}


def _furniture_units(nodes):
    units = {}

    def walk(unit):
        units[unit.unit_id] = unit
        for child in unit.children:
            walk(child)

    for node in nodes:
        walk(node)
    return units


def _identity_units(*, year_text=DOCUMENT_YEAR_TEXT, number_text=DOCUMENT_NUMBER_TEXT):
    year = _signatory_unit(DOCUMENT_YEAR_UNIT, "documentYear", year_text)
    proprietary = _signatory_unit(
        "u://0/0/2",
        "proprietary",
        None,
        children=(year,),
        attributes=(("source", PROPRIETARY_SOURCE),),
    )
    meta = _signatory_unit("u://0/0", "meta", None, children=(proprietary,))
    number = _signatory_unit(DOCUMENT_NUMBER_UNIT, "docNumber", number_text)
    title = _signatory_unit("u://0/1/0/1", "docTitle", DOCUMENT_TITLE_TEXT)
    paragraph = _signatory_unit(
        "u://0/1/0", "p", None, children=(number, title)
    )
    preface = _signatory_unit("u://0/1", "preface", None, children=(paragraph,))
    act = _signatory_unit(
        "u://0",
        "act",
        None,
        children=(meta, preface),
        attributes=(("contains", "originalVersion"), ("name", "main")),
    )
    return _furniture_units((act,))


def _signing_units(*, text=SIGNING_TEXT, container_name="signatures", under_section=False):
    leaf = _signatory_unit(SIGNING_UNIT, "p", text)
    content = _signatory_unit("u://0/3/1/1/0", "content", None, children=(leaf,))
    container = _signatory_unit(
        "u://0/3/1/1",
        "hcontainer",
        None,
        children=(content,),
        attributes=(("name", container_name),),
    )
    if under_section:
        container = _signatory_unit(
            "u://0/3/0/1", "section", None, children=(container,)
        )
    return _furniture_units((container,))


def _formula_units(*, text=FORMULA_TEXT, formula_name="enactingClause"):
    leaf = _signatory_unit(FORMULA_UNIT, "p", text)
    formula = _signatory_unit(
        "u://0/2/0",
        "formula",
        None,
        children=(leaf,),
        attributes=(("name", formula_name),),
    )
    preamble = _signatory_unit("u://0/2", "preamble", None, children=(formula,))
    return _furniture_units((preamble,))


def _furniture_id(units, text, unit_id, *, section_eid=None, work_id=ORIGINAL_WORK_ID, revision_id=ORIGINAL_REVISION_ID):
    return furniture_relation_in_units(
        units,
        unit_id=unit_id,
        section_eid=section_eid,
        channel="element_text",
        text=text,
        work_id=work_id,
        revision_id=revision_id,
    )


def test_signing_line_is_issuance_not_a_commencement():
    assert len(SIGNING_TEXT) == 21
    lexed = match_fi_date(SIGNING_TEXT, forms={FiDateForm.DOTTED})
    assert lexed is not None
    assert lexed.form is FiDateForm.DOTTED
    assert lexed.value == SIGNING_DATE
    assert signing_line_date(SIGNING_TEXT) == SIGNING_DATE
    assert match_fi_date("Helsingissä 31.2.2023", forms={FiDateForm.DOTTED}) is None
    assert signing_line_date("Helsingissä 31.2.2023") is None
    suffixed = SIGNING_TEXT + " tulee voimaan"
    assert match_fi_date(suffixed, forms={FiDateForm.DOTTED}) is not None
    assert signing_line_date(suffixed) is None
    assert signing_line_date("Helsingissä 27.1.2023") is None
    units = _signing_units()
    relation = _furniture_id(units, SIGNING_TEXT, SIGNING_UNIT)
    assert relation is not None
    assert relation.retained_id == SIGNING_RETAINED
    assert relation.rule_id == FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1
    assert _furniture_id(_signing_units(container_name="conclusions"), SIGNING_TEXT, SIGNING_UNIT) is None
    assert _furniture_id(_signing_units(under_section=True), SIGNING_TEXT, SIGNING_UNIT) is None
    assert _furniture_id(units, SIGNING_TEXT, SIGNING_UNIT, section_eid="sec_2") is None
    assert _furniture_id(units, suffixed, SIGNING_UNIT) is None


def test_document_identity_agrees_with_the_work_and_is_not_a_date():
    assert match_fi_date(DOCUMENT_YEAR_TEXT, forms={FiDateForm.DOTTED}) is None
    assert match_fi_date(DOCUMENT_NUMBER_TEXT, forms={FiDateForm.DOTTED}) is None
    units = _identity_units()
    year = _furniture_id(units, DOCUMENT_YEAR_TEXT, DOCUMENT_YEAR_UNIT)
    number = _furniture_id(units, DOCUMENT_NUMBER_TEXT, DOCUMENT_NUMBER_UNIT)
    assert year is not None and number is not None
    assert year.retained_id == DOCUMENT_YEAR_RETAINED
    assert number.retained_id == DOCUMENT_NUMBER_RETAINED
    assert year.rule_id == number.rule_id == FPCP_DOCUMENT_IDENTITY_NO_TG_RELATION_V1
    assert _furniture_id(units, DOCUMENT_YEAR_TEXT, DOCUMENT_YEAR_UNIT, work_id="2024/127") is None
    assert _furniture_id(units, DOCUMENT_NUMBER_TEXT, DOCUMENT_NUMBER_UNIT, revision_id="rev:other") is None
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_REVISION_ID,
    )

    canonical = _furniture_id(
        units,
        DOCUMENT_YEAR_TEXT,
        DOCUMENT_YEAR_UNIT,
        revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
    )
    assert canonical is not None
    assert canonical.retained_id == DOCUMENT_YEAR_RETAINED
    assert (
        _furniture_id(
            units,
            DOCUMENT_YEAR_TEXT,
            DOCUMENT_YEAR_UNIT,
            revision_id="fi_farchive_content:" + ("0" * 64),
        )
        is None
    )
    assert (
        _furniture_id(
            units,
            DOCUMENT_YEAR_TEXT,
            DOCUMENT_YEAR_UNIT,
            revision_id="fi_farchive_content:7e63b4f72a67c558",
        )
        is None
    )
    assert (
        _furniture_id(
            units,
            DOCUMENT_YEAR_TEXT,
            DOCUMENT_YEAR_UNIT,
            revision_id=ORIGINAL_ENACTMENT_REVISION_ID,
            work_id="2024/1",
        )
        is None
    )
    assert _furniture_id(_identity_units(year_text="2024"), "2024", DOCUMENT_YEAR_UNIT) is None
    assert _furniture_id(_identity_units(number_text="128/2023"), "128/2023", DOCUMENT_NUMBER_UNIT) is None
    assert f._GRID_REVISION == ORIGINAL_REVISION_ID


def test_enacting_formula_closes_past_the_citation_token():
    assert len(FORMULA_TEXT) == 124
    assert FORMULA_TEXT.endswith("nojalla:")
    units = _formula_units()
    relation = _furniture_id(units, FORMULA_TEXT, FORMULA_UNIT)
    assert relation is not None
    assert relation.retained_id == FORMULA_RETAINED
    assert relation.rule_id == FPCP_ENACTING_AUTHORITY_NO_TG_RELATION_V1
    suffixed = FORMULA_TEXT + " tulee voimaan 1.2.2023"
    assert PlainTextStatuteCitationRecognizer().scan_text(suffixed)[0].surface_text == (
        FORMULA_CITE_SURFACE
    )
    assert extract_authority_bases(suffixed)[0].num == "1333"
    assert not enacting_formula_partition(suffixed)
    assert _furniture_id(units, suffixed, FORMULA_UNIT) is None
    assert not enacting_formula_partition(FORMULA_TEXT[:-1])
    assert _furniture_id(units, "(1333/2022)", FORMULA_UNIT) is None
    assert _furniture_id(_formula_units(formula_name="citation"), FORMULA_TEXT, FORMULA_UNIT) is None
    other = (
        "luonnonhaittakorvauksesta annetun lain (1333/2022) 5 §:n 1 momentin 1 kohdassa"
    )
    assert _furniture_id(_formula_units(text=other), other, FORMULA_UNIT) is None


def test_source_construction_discharges_only_the_furniture_leaves(combined_panel):
    request, genesis, composition, baseline, _combined, raw = combined_panel
    citation = _produce_profile(combined_panel, _CITATION_PROFILE)
    assert _heading_blocking_count(citation.atom_dispositions) == 16
    account = _produce_profile(combined_panel, _SOURCE_CONSTRUCTION_PROFILE)
    assert account.profile_id == _SOURCE_CONSTRUCTION_PROFILE
    assert citation.outcome is f.FragmentProgrammeClaimOutcome.WITHHELD
    assert account.outcome is f.FragmentProgrammeClaimOutcome.PRODUCED
    assert account.span_disposition_records == citation.span_disposition_records
    assert account.temporal_occurrences == citation.temporal_occurrences
    assert account.member_bundles == citation.member_bundles
    assert account.named_residuals == ()
    assert [row.payload.calendar_date for row in account.temporal_occurrences] == [
        "2023-01-31"
    ]
    assert account.grouping.disposition is f.GroupingArmDisposition.EVIDENCED_EMPTY_NA
    assert account.grouping.edges == ()
    assert account.grouping.empty_coverage is not None
    assert account.empty_coverages == (account.grouping.empty_coverage,)
    assert (
        account.grouping.empty_coverage.relation_id
        == f.GENESIS_GROUPING_DEPENDENCY_POPULATION
    )
    assert account.grouping.empty_coverage.relevant_claim_count == 0
    assert account.grouping.empty_coverage.blocking_unknown_count == 0
    assert f._grouping_empty_coverage_law(account)
    assert account.account_root == f._recomputed_account_root(account)
    assert account.table_extensions == citation.table_extensions
    assert account.payment_list_extensions == citation.payment_list_extensions
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    previous_rows = {
        (row.atom_id, row.relation_id): row for row in citation.atom_dispositions
    }
    discharged = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id in FURNITURE_RULE_IDS
    ]
    assert len(discharged) == 8
    assert {atoms[row.atom_id].unit_id for row in discharged} == {
        DOCUMENT_YEAR_UNIT,
        DOCUMENT_NUMBER_UNIT,
        SIGNING_UNIT,
        FORMULA_UNIT,
    }
    expected_retained = {
        DOCUMENT_YEAR_UNIT: DOCUMENT_YEAR_RETAINED,
        DOCUMENT_NUMBER_UNIT: DOCUMENT_NUMBER_RETAINED,
        SIGNING_UNIT: SIGNING_RETAINED,
        FORMULA_UNIT: FORMULA_RETAINED,
    }
    for row in discharged:
        atom = atoms[row.atom_id]
        text = f._atom_text(request, atom)
        relation = f.furniture_relation_id(request, atom)
        assert relation is not None
        assert row.retained_classification == relation.retained_id
        assert row.retained_classification == expected_retained[atom.unit_id]
        assert row.irrelevance_rule_id == relation.rule_id
        assert row.disposition is f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        assert row.residual_id is None
        assert atom.section_eid is None
        assert row.consumed_span_start == 0
        assert row.consumed_span_end == len(text)
        assert "2023-01-26" not in (row.retained_classification or "")
    operative = [
        row
        for row in account.atom_dispositions
        if row.irrelevance_rule_id in OPERATIVE_RULE_IDS
    ]
    assert len(operative) == 8
    assert {atoms[row.atom_id].unit_id for row in operative} == set(_OPERATIVE_UNITS)
    for row in operative:
        atom = atoms[row.atom_id]
        text = f._atom_text(request, atom)
        temporal_retained, grouping_retained = _OPERATIVE_RETAINED_BY_UNIT[atom.unit_id]
        assert temporal_retained != grouping_retained
        assert row.retained_classification in OPERATIVE_RETAINED_IDS
        if row.relation_id == f.TEMPORAL_APPLICABILITY_POPULATION:
            assert row.retained_classification == temporal_retained
            assert row.irrelevance_rule_id == (
                "fpcp_domain_condition_no_text_state_commencement_v1"
            )
        else:
            assert row.relation_id == f.GENESIS_GROUPING_DEPENDENCY_POPULATION
            assert row.retained_classification == grouping_retained
            assert row.irrelevance_rule_id == "fpcp_operative_no_genesis_member_edge_v1"
        assert row.disposition is f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM
        assert row.residual_id is None
        assert row.consumed_span_start == 0
        assert row.consumed_span_end == len(text)
        assert atom.section_eid is not None
    assert _heading_blocking_count(account.atom_dispositions) == 0
    for row in account.atom_dispositions:
        previous = previous_rows[(row.atom_id, row.relation_id)]
        if row.irrelevance_rule_id in FURNITURE_RULE_IDS | OPERATIVE_RULE_IDS:
            assert previous.disposition is f.AtomDispositionKind.RESIDUAL_UNKNOWN_RELEVANCE
            assert previous.residual_id is None
            continue
        assert row == previous
    assert not any(
        row.disposition in f._BLOCKING_ATOM_DISPOSITIONS
        for row in account.atom_dispositions
    )
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()
    assert not shared_exact_checked_account_ready(
        account,
        (),
        request,
        genesis,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
    )
    _assert_helpers_literal_false(request, genesis, composition.cut2)


def test_source_construction_forged_discharge_and_wrong_id_fail(combined_panel):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _SOURCE_CONSTRUCTION_PROFILE)
    atoms = {atom.atom_id: atom for atom in account.coverage_atoms}
    signing = next(
        row
        for row in account.atom_dispositions
        if row.retained_classification == SIGNING_RETAINED
        and row.relation_id == f.TEMPORAL_APPLICABILITY_POPULATION
    )
    extra = f._rewrite_disposition_row(
        signing,
        disposition=f.AtomDispositionKind.PROVED_IRRELEVANT_WHOLE_ATOM,
        irrelevance_rule_id=FPCP_SIGNING_ISSUANCE_NO_TG_RELATION_V1,
        residual_id=None,
        consumed_span_start=0,
        consumed_span_end=1,
        retained_classification=SIGNING_RETAINED,
    )
    extra_rows = tuple(extra if row is signing else row for row in account.atom_dispositions)
    forged_extra = _combined_reseal(account, atom_dispositions=extra_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_extra,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)
    wrong = replace(signing, retained_classification=FORMULA_RETAINED)
    wrong_rows = tuple(wrong if row is signing else row for row in account.atom_dispositions)
    forged_id = _combined_reseal(account, atom_dispositions=wrong_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_id,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)
    temporal = next(
        row
        for row in account.atom_dispositions
        if atoms[row.atom_id].unit_id == SEC2_UNIT
        and row.relation_id == f.TEMPORAL_APPLICABILITY_POPULATION
    )
    grouping = next(
        row
        for row in account.atom_dispositions
        if atoms[row.atom_id].unit_id == SEC2_UNIT
        and row.relation_id == f.GENESIS_GROUPING_DEPENDENCY_POPULATION
    )
    copied = replace(grouping, retained_classification=temporal.retained_classification)
    copied_rows = tuple(
        copied if row is grouping else row for row in account.atom_dispositions
    )
    forged_copy = _combined_reseal(account, atom_dispositions=copied_rows)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        forged_copy,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == (_COMBINED_V.ACCOUNT_ROOT,)


def test_source_construction_checker_does_not_call_its_producer(combined_panel, monkeypatch):
    request, genesis, _composition, baseline, _combined, raw = combined_panel
    account = _produce_profile(combined_panel, _SOURCE_CONSTRUCTION_PROFILE)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("source-construction checker re-entered its producer")

    monkeypatch.setattr(f, "_produce_source_construction_account", forbidden)
    monkeypatch.setattr(f, "_mark_source_construction", forbidden)
    assert f.check_fragment_programme_claims(
        request,
        genesis,
        account,
        cut2_account_root=baseline.cut2_account_root,
        ordered_contribution_keys=baseline.ordered_contribution_keys,
        source_bytes=raw,
    ) == ()

