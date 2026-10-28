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
        span_disposition_records=account.span_disposition_records,
        span_supersession=account.span_supersession,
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
# A synthetic account is not native PRODUCED and not cut-4 PRODUCED for
# 2023/127 or 2024/716.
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
    """Self-consistent successor account. Not a statute the producer sealed."""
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
    """H-J3-R12 / H-J3-R16 — no unconditional True; both helpers agree."""
    import inspect

    request, genesis, composition = _lab_composition()
    synthetic = _synthetic_ready_computation(request, genesis, composition)
    assert _j3_ready(synthetic.account, (), request, genesis, composition) is True
    omitted = _helpers_on(request, genesis, composition, None)
    paired = _helpers_on(request, genesis, composition, synthetic)
    assert omitted == (False, False)
    assert paired == (True, True)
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


def test_h_j3_synthetic_projection_checker_accepts_summary_roots() -> None:
    """§7 projection on a synthetic account. Not a native or lab PRODUCED claim."""
    from lawvm.finland.enactment_genesis.body_fragment_composition import (
        _build_expected_cut4_commitment,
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
    assert outcome is ProgrammeClosureOutcome.PRODUCED
    assert commitment is not None
    assert all(
        row.claim_kind is FragmentTemporalClaimKind.SOURCE_FIXED_DATE_RETAINED
        and row.evidence_root == bundle.summary_evidence_root
        and row.evidence_root is not None
        for row, bundle in zip(
            commitment.temporal_claims,
            synthetic.account.member_bundles,
            strict=True,
        )
    )
    assert (
        commitment.grouping_dependency_disposition == "evidenced_empty_na"
    )
    assert commitment.grouping_dependency_evidence_root == (
        synthetic.account.grouping.grouping_evidence_root
    )
    assert (
        _check_projected(
            request, genesis, composition, commitment, synthetic
        )
        == ()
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
    assert _helpers_on(request, genesis, composition, synthetic) == (True, True)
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


def test_h_j3_r13_r14_r22_natives_stay_false() -> None:
    """H-J3-R13 / R14 / R22 — the two natives stay false. J1 stays open."""
    request_127, genesis_127, composition_127 = _native_bundle("2023/127")
    opted_127 = _opted(request_127, genesis_127, _J3_PROFILE)
    assert opted_127.fpcp is not None
    assert RESIDUAL_EXPIRY_STRATEGY_PLAN_VALIDITY_SEC_1 in {
        row.residual_id for row in opted_127.fpcp.account.named_residuals
    }
    assert opted_127.fpcp.account.outcome is not FragmentProgrammeClaimOutcome.PRODUCED
    assert opted_127.cut4.outcome is not ProgrammeClosureOutcome.PRODUCED
    assert _helpers_on(request_127, genesis_127, opted_127, opted_127.fpcp) == (
        False,
        False,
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
        request, observation_genesis=genesis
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
    assert SENTENCE_3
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
        fpcp_module.FI_FRAGMENT_PROGRAMME_CLAIM_POPULATION_V1_J3_CHECKED_ACCOUNT_READY,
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
