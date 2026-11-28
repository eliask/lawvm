"""Independent checker for amendment whole-section Replace unit compilation."""


from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.amendment_member_effect_check import (
    check_finland_amendment_member_effect_population,
)
from lawvm.finland.amendment_source_unit.compilation_account import (
    FinlandAmendmentSourceUnitCompilationAccount,
    FinlandAmendmentUnitCompilationOutcome,
)
from lawvm.finland.amendment_source_unit.compilation_value import (
    FinlandAmendmentCompilationValue,
    compute_unit_crosswalk_root,
    label_scope_for_profile,
)
from lawvm.finland.amendment_source_unit.unit_closed_evidence import (
    FinlandAmendmentUnitClosedEvidence,
)
from lawvm.finland.compiled_exact_section_replace_verification import (
    FinlandCompiledExactSectionReplaceVerificationAgreement,
    verify_finland_compiled_exact_section_replace,
)
from lawvm.finland.compiler_source_selection.check_compiler_source_input import (
    check_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.compiler_source_input import (
    CompilerSourceInputComputation,
    SelectedCompilerSourceInput,
    bind_effective_policy_on_selected_compiler_source_input,
)
from lawvm.finland.compiler_source_selection.selection import (
    FinlandSelectedCompilerSourceUse,
)
from lawvm.finland.compiler_source_selection.process_handoff import SelectedHandoffReady
from lawvm.finland.johtolause.source_expression_denominator import (
    SourceExpressionDenominatorAccount,
)
from lawvm.finland.source_verb import SourceVerb
from lawvm.finland.parser_denominator_eligibility import (
    EligibleExactWholeSectionReplace,
)
from lawvm.finland.source_compilation_plan.check_source_compilation_plan import (
    FinlandSourceCompilationPlanCheckOutcome,
    FinlandSourceCompilationPlanCheckResult,
)
from lawvm.finland.source_compilation_plan.plan_account import (
    FinlandAmendmentVerticalPlanAccount,
)
from lawvm.finland.source_compilation_plan.plan_member import (
    FinlandAmendmentSourcePlanDisposition,
)
from lawvm.finland.source_formula_carriage import (
    validate_finland_source_formula_occurrence_account,
)
from lawvm.core.source_witness import SourceWitness


class FinlandAmendmentUnitCompilationCheckOutcome(StrEnum):
    AGREED = "AmendmentUnitCompilationAgreed"
    CONTRADICTED = "AmendmentUnitCompilationContradicted"
    CHECK_UNAVAILABLE = "AmendmentUnitCompilationCheckUnavailable"


@dataclass(frozen=True, slots=True)
class FinlandAmendmentUnitCompilationCheckResult:
    """Unit check outcome plus exact checked-subject commitments for joins.

    Commitment roots bind the check to the plan/receiving/eligibility/formula
    unit-account/value subject actually examined. Ordinary remainder and other
    consumers must join supplied evidence to these roots rather than trusting
    outcome alone.
    """

    outcome: FinlandAmendmentUnitCompilationCheckOutcome
    violations: tuple[str, ...]
    checked_plan_account_root: str | None = None
    checked_plan_row_population_root: str | None = None
    checked_selected_input_root: str | None = None
    checked_receiving_relation_root: str | None = None
    checked_eligibility_account_root: str | None = None
    checked_formula_evidence_root: str | None = None
    checked_unit_account_root: str | None = None
    checked_unit_value_root: str | None = None
    checked_covered_labels: tuple[str, ...] | None = None


def _check_result(
    *,
    outcome: FinlandAmendmentUnitCompilationCheckOutcome,
    violations: tuple[str, ...] | list[str],
    plan_account: FinlandAmendmentVerticalPlanAccount | None = None,
    ready: SelectedHandoffReady | None = None,
    closed_evidence: FinlandAmendmentUnitClosedEvidence | None = None,
    producer_account: FinlandAmendmentSourceUnitCompilationAccount | None = None,
    covered_labels: tuple[str, ...] | None = None,
) -> FinlandAmendmentUnitCompilationCheckResult:
    receiving_root = None
    eligibility_root = None
    formula_root = None
    if closed_evidence is not None and closed_evidence.is_complete:
        if closed_evidence.receiving_agreement is None:
            raise AssertionError("invariant violated: closed_evidence.receiving_agreement is not None")
        if closed_evidence.eligibility_agreement is None:
            raise AssertionError("invariant violated: closed_evidence.eligibility_agreement is not None")
        if closed_evidence.formula_account is None:
            raise AssertionError("invariant violated: closed_evidence.formula_account is not None")
        receiving_root = closed_evidence.receiving_agreement.relation_root
        eligibility_root = closed_evidence.eligibility_agreement.account_root
        formula_root = closed_evidence.formula_account.evidence_root
    value_root = None
    account_root = None
    if producer_account is not None:
        account_root = producer_account.account_root
        if producer_account.value is not None:
            value_root = producer_account.value.value_root
    return FinlandAmendmentUnitCompilationCheckResult(
        outcome=outcome,
        violations=tuple(violations),
        checked_plan_account_root=(
            None if plan_account is None else plan_account.checked_plan_account_root
        ),
        checked_plan_row_population_root=(
            None
            if plan_account is None
            else plan_account.checked_plan_row_population_root
        ),
        checked_selected_input_root=(
            None if ready is None else ready.selected_input.input_root
        ),
        checked_receiving_relation_root=receiving_root,
        checked_eligibility_account_root=eligibility_root,
        checked_formula_evidence_root=formula_root,
        checked_unit_account_root=account_root,
        checked_unit_value_root=value_root,
        checked_covered_labels=covered_labels,
    )


def _account_value_correspondence_violations(
    *,
    producer_value: FinlandAmendmentCompilationValue | None,
    producer_account: FinlandAmendmentSourceUnitCompilationAccount,
) -> list[str]:
    """Join the separate producer_value argument to producer_account.value."""
    violations: list[str] = []
    if producer_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
        if producer_account.value is None:
            violations.append("produced_account_missing_embedded_value")
        if producer_value is None:
            violations.append("produced_without_value")
        elif producer_account.value is not None:
            if (
                producer_account.value is not producer_value
                and producer_account.value.value_root != producer_value.value_root
            ):
                violations.append("producer_value_vs_account_value_mismatch")
            if producer_account.selected_input_root != producer_value.selected_input_root:
                violations.append("account_selected_input_vs_value")
            if (
                producer_account.checked_plan_membership_ref
                != producer_value.checked_plan_membership_ref
            ):
                violations.append("account_membership_vs_value")
            if producer_account.label_scope != producer_value.label_scope:
                violations.append("account_label_scope_vs_value")
    else:
        if producer_account.value is not None:
            violations.append("non_produced_account_with_embedded_value")
        if producer_value is not None:
            violations.append("non_produced_account_with_value")
    return violations


def _non_positive_covered_labels_from_dispositions(
    *,
    producer_account: FinlandAmendmentSourceUnitCompilationAccount,
) -> tuple[tuple[str, ...], list[str]]:
    """Derive non-positive coverage from owned dispositions only.

    A bare covered_labels claim on a WITHHELD/UNAVAILABLE/CONTRADICTED account is
    not disposition proof. Without owned non-positive member dispositions on the
    account, only empty coverage is admitted; a non-empty claim is contradicted.
    """
    if producer_account.covered_labels:
        return (), ["non_positive_coverage_without_disposition"]
    return (), []


def _policy_bind_ok(
    *,
    input_computation: CompilerSourceInputComputation,
    ready: SelectedHandoffReady,
    owned_bytes: bytes,
    source_witness: SourceWitness,
) -> list[str]:
    """C0 check + bind → I1 root equality (no literal C0==I1)."""
    violations: list[str] = []
    c0_violations = check_selected_compiler_source_input(
        input_computation,
        owned_bytes=owned_bytes,
        source_witness=source_witness,
    )
    if c0_violations:
        violations.extend(f"c0_input:{v.value}" for v in c0_violations)
        return violations
    if input_computation.input is None:
        violations.append("c0_input_absent")
        return violations
    fingerprint = ready.effective_profile.fingerprint_payload()
    derived = bind_effective_policy_on_selected_compiler_source_input(
        input_computation.input,
        effective_policy_fingerprint=fingerprint,
    )
    if derived.input_root != ready.selected_input.input_root:
        violations.append("policy_bound_input_root_mismatch")
    if derived.selected_use != input_computation.input.selected_use:
        violations.append("policy_bind_selected_use_drift")
    if derived.owned_bytes != input_computation.input.owned_bytes:
        violations.append("policy_bind_owned_bytes_drift")
    if derived.effective_policy_fingerprint != ready.selected_input.effective_policy_fingerprint:
        violations.append("policy_fingerprint_mismatch")
    return violations


def _sha256_identity(value: str) -> str | None:
    """Bare sha256 hex carried by a digest or revision id, when that is its form."""
    if value.startswith("sha256:"):
        body = value[len("sha256:") :]
    elif value.startswith("fi_farchive_content:"):
        body = value[len("fi_farchive_content:") :]
    else:
        body = value
    if len(body) == 64 and all(char in "0123456789abcdef" for char in body):
        return body
    return None


def _same_sha256_identity(left: str, right: str) -> bool:
    left_id = _sha256_identity(left)
    right_id = _sha256_identity(right)
    if left_id is not None and right_id is not None:
        return left_id == right_id
    return left == right


def _selected_revision_digest_violations(
    *,
    selected_use: FinlandSelectedCompilerSourceUse,
    selected_input: SelectedCompilerSourceInput,
    closed_evidence: FinlandAmendmentUnitClosedEvidence,
) -> list[str]:
    """Require selected digest/revision to match receiving hash and formula revision.

    A missing digest or revision on either side is not invented and is not a
    contradiction. Present values must be the same sha256 identity.
    """
    digest = selected_use.content_digest
    if not digest:
        digest = (
            selected_input.observed_content_digest
            or selected_input.expected_content_digest
        )
    revision = selected_use.selected_revision_id
    if not digest or not revision:
        return []
    receiving = closed_evidence.receiving_agreement
    formula = closed_evidence.formula_account
    if receiving is None or formula is None:
        return []
    source_hash = receiving.relation.source_xml_hash
    occurrence = formula.occurrence
    if not source_hash or occurrence is None or not occurrence.source_revision_id:
        return []
    if (
        not _same_sha256_identity(digest, source_hash)
        or not _same_sha256_identity(revision, occurrence.source_revision_id)
    ):
        return ["selected_revision_digest_mismatch"]
    return []


def _expression_labels(expression) -> tuple[str, ...]:
    labels: list[str] = []
    for number in expression.draft.numbers:
        labels.append(number.number + number.suffix)
    return tuple(labels)


def _joined_scope_expression(
    *,
    label_scope: tuple[str, ...],
    closed_evidence: FinlandAmendmentUnitClosedEvidence,
):
    """Return the unique denominator expression joined to in-scope eligible terminals."""
    if closed_evidence.receiving_agreement is None:
        raise AssertionError("invariant violated: closed_evidence.receiving_agreement is not None")
    if closed_evidence.eligibility_agreement is None:
        raise AssertionError("invariant violated: closed_evidence.eligibility_agreement is not None")
    receiving = closed_evidence.receiving_agreement
    eligibility = closed_evidence.eligibility_agreement
    denominator = receiving.relation.received_denominator
    if type(denominator) is not SourceExpressionDenominatorAccount:
        return None
    matches: list = []
    for terminal in eligibility.account.terminals:
        if type(terminal) is not EligibleExactWholeSectionReplace:
            continue
        if not any(label in terminal.subject.profile.target_labels for label in label_scope):
            continue
        for expression in denominator.expressions:
            if (
                expression.root == terminal.source_unit_root
                and expression.source_order == terminal.source_order
            ):
                matches.append(expression)
    unique = list({expression.root: expression for expression in matches}.values())
    if len(unique) != 1:
        return None
    return unique[0]


def _complete_sole_muuttaa_footing(
    denominator: SourceExpressionDenominatorAccount,
) -> bool:
    """Complete sole-MUUTTAA footing for a positive whole-clause formula."""
    return (
        denominator.action_count == 1
        and denominator.expression_count == 1
        and denominator.residual_count == 0
        and denominator.unit_count == 1
        and len(denominator.overflows) == 0
        and denominator.actions == (SourceVerb.MUUTTAA,)
        and len(denominator.expressions) == 1
        and denominator.expressions[0].action is SourceVerb.MUUTTAA
    )


def _formula_subject_composition_predicates(
    *,
    label_scope: tuple[str, ...],
    closed_evidence: FinlandAmendmentUnitClosedEvidence,
) -> list[str]:
    """Eligible-terminal / expression / sole-footing predicates from closed evidence.

    Does not call the producer formula-assembly helper. Missing evidence is a
    distinct non-positive violation, not a skipped predicate. Complete
    sole-MUUTTAA footing applies to every positive whole-clause formula
    regardless of eligible-terminal count. Label joins are ordered.
    """
    violations: list[str] = []
    if not closed_evidence.is_complete:
        violations.append("formula_subject_closed_evidence_absent")
        return violations
    if closed_evidence.receiving_agreement is None:
        raise AssertionError("invariant violated: closed_evidence.receiving_agreement is not None")
    if closed_evidence.eligibility_agreement is None:
        raise AssertionError("invariant violated: closed_evidence.eligibility_agreement is not None")
    receiving = closed_evidence.receiving_agreement
    eligibility = closed_evidence.eligibility_agreement
    denominator = receiving.relation.received_denominator
    if type(denominator) is not SourceExpressionDenominatorAccount:
        violations.append("receiving_denominator_absent")
        return violations

    eligible_by_label: dict[str, list[EligibleExactWholeSectionReplace]] = {
        label: [] for label in label_scope
    }
    eligible_terminals = [
        terminal
        for terminal in eligibility.account.terminals
        if type(terminal) is EligibleExactWholeSectionReplace
    ]
    for terminal in eligible_terminals:
        for label in terminal.subject.profile.target_labels:
            if label in eligible_by_label:
                eligible_by_label[label].append(terminal)

    for label in label_scope:
        count = len(eligible_by_label[label])
        if count != 1:
            violations.append(f"eligible_terminal_not_unique:{label}:{count}")
        else:
            terminal = eligible_by_label[label][0]
            matches = [
                expression
                for expression in denominator.expressions
                if expression.root == terminal.source_unit_root
                and expression.source_order == terminal.source_order
            ]
            if len(matches) != 1:
                violations.append(
                    f"eligible_terminal_expression_join_failed:{label}:{len(matches)}"
                )
            else:
                expression = matches[0]
                # Ordered label correspondence (sets would miss 4,3 vs 3,4).
                if _expression_labels(expression) != terminal.subject.profile.target_labels:
                    violations.append(f"eligible_terminal_label_join_mismatch:{label}")
                if (
                    terminal.subject.denominator_account_root
                    != denominator.account_root
                ):
                    violations.append(
                        f"eligible_terminal_denominator_root_mismatch:{label}"
                    )
                if (
                    terminal.subject.receiving_relation_root
                    != receiving.relation_root
                ):
                    violations.append(
                        f"eligible_terminal_receiving_root_mismatch:{label}"
                    )

    # Same-label multi-expression / residual material in the full denominator.
    for label in label_scope:
        mentioning = [
            expression
            for expression in denominator.expressions
            if label in _expression_labels(expression)
        ]
        if len(mentioning) > 1:
            violations.append(f"multi_expr_without_disposition:{label}")
    if denominator.residual_count > 0:
        violations.append("residual_without_disposition")

    # Sole-MUUTTAA footing for every positive whole-clause formula — not gated
    # on eligible-terminal count (a second eligible expression must not bypass).
    if not _complete_sole_muuttaa_footing(denominator):
        violations.append("incomplete_sole_muuttaa_footing")
    elif not eligible_terminals:
        violations.append("incomplete_sole_muuttaa_footing")

    return violations


def check_finland_amendment_whole_section_replace_compilation(
    *,
    plan_account: FinlandAmendmentVerticalPlanAccount,
    plan_check: FinlandSourceCompilationPlanCheckResult,
    ready: SelectedHandoffReady,
    input_computation: CompilerSourceInputComputation,
    owned_bytes: bytes,
    source_witness: SourceWitness,
    producer_value: FinlandAmendmentCompilationValue | None,
    producer_account: FinlandAmendmentSourceUnitCompilationAccount,
    requirement_id: str,
    closed_evidence: FinlandAmendmentUnitClosedEvidence | None = None,
) -> FinlandAmendmentUnitCompilationCheckResult:
    """Independent unit check: plan admission + closed receiving/eligibility/formula joins."""
    violations: list[str] = []
    if type(source_witness) is not SourceWitness:
        return _check_result(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE,
            violations=("source_witness_species",),
            plan_account=plan_account,
            ready=ready,
            producer_account=producer_account,
        )

    if plan_check.outcome is not FinlandSourceCompilationPlanCheckOutcome.AGREED:
        if producer_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
            violations.append("produced_without_agreed_plan")
        return _check_result(
            outcome=(
                FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
                if violations
                else FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE
            ),
            violations=tuple(violations) or ("plan_check_not_agreed",),
            plan_account=plan_account,
            ready=ready,
            producer_account=producer_account,
        )

    if (
        plan_check.checked_plan_account_root
        != plan_account.checked_plan_account_root
    ):
        violations.append("checked_plan_account_root_mismatch")
    if (
        plan_check.checked_plan_row_population_root
        != plan_account.checked_plan_row_population_root
    ):
        violations.append("checked_plan_row_population_root_mismatch")

    row = plan_account.row_for_requirement(requirement_id)
    if row is None:
        return _check_result(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=("checked_plan_row_absent",),
            plan_account=plan_account,
            ready=ready,
            producer_account=producer_account,
        )
    if row.plan_row_root not in {r.plan_row_root for r in plan_account.rows}:
        violations.append("checked_plan_row_ref_not_in_population")

    violations.extend(
        _policy_bind_ok(
            input_computation=input_computation,
            ready=ready,
            owned_bytes=owned_bytes,
            source_witness=source_witness,
        )
    )
    violations.extend(
        _account_value_correspondence_violations(
            producer_value=producer_value,
            producer_account=producer_account,
        )
    )

    if row.disposition is not FinlandAmendmentSourcePlanDisposition.COMPILE_AMENDMENT_SOURCE:
        if producer_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
            violations.append("produced_for_non_compile_disposition")
        derived_covered, cover_violations = (
            _non_positive_covered_labels_from_dispositions(
                producer_account=producer_account,
            )
            if producer_account.outcome
            is not FinlandAmendmentUnitCompilationOutcome.PRODUCED
            else (producer_account.covered_labels, [])
        )
        violations.extend(cover_violations)
        return _check_result(
            outcome=(
                FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
                if violations
                else FinlandAmendmentUnitCompilationCheckOutcome.AGREED
            ),
            violations=tuple(dict.fromkeys(violations)),
            plan_account=plan_account,
            ready=ready,
            producer_account=producer_account,
            covered_labels=derived_covered,
        )

    if closed_evidence is None or not closed_evidence.is_complete:
        # Missing required closed evidence is never a positive agreement.
        if producer_account.outcome is FinlandAmendmentUnitCompilationOutcome.PRODUCED:
            violations.append("produced_without_closed_evidence")
        violations.append("formula_subject_closed_evidence_absent")
        derived_covered, cover_violations = (
            _non_positive_covered_labels_from_dispositions(
                producer_account=producer_account,
            )
            if producer_account.outcome
            is not FinlandAmendmentUnitCompilationOutcome.PRODUCED
            else (producer_account.covered_labels, [])
        )
        violations.extend(cover_violations)
        return _check_result(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CHECK_UNAVAILABLE
            if not violations
            or set(violations) <= {"formula_subject_closed_evidence_absent"}
            else FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=tuple(dict.fromkeys(violations)),
            plan_account=plan_account,
            ready=ready,
            closed_evidence=closed_evidence,
            producer_account=producer_account,
            covered_labels=derived_covered,
        )

    label_scope = label_scope_for_profile(plan_account.subject.profile_id)
    violations.extend(
        _formula_subject_composition_predicates(
            label_scope=label_scope,
            closed_evidence=closed_evidence,
        )
    )

    if producer_account.outcome is not FinlandAmendmentUnitCompilationOutcome.PRODUCED:
        derived_covered, cover_violations = (
            _non_positive_covered_labels_from_dispositions(
                producer_account=producer_account,
            )
        )
        violations.extend(cover_violations)
        return _check_result(
            outcome=(
                FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED
                if violations
                else FinlandAmendmentUnitCompilationCheckOutcome.AGREED
            ),
            violations=tuple(dict.fromkeys(violations)),
            plan_account=plan_account,
            ready=ready,
            closed_evidence=closed_evidence,
            producer_account=producer_account,
            covered_labels=derived_covered,
        )

    if producer_value is None:
        return _check_result(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=tuple(dict.fromkeys([*violations, "produced_without_value"])),
            plan_account=plan_account,
            ready=ready,
            closed_evidence=closed_evidence,
            producer_account=producer_account,
            covered_labels=producer_account.covered_labels,
        )

    if (
        producer_value.checked_plan_membership_ref
        != row.checked_plan_membership_ref
    ):
        violations.append("checked_plan_membership_ref_mismatch")
    if producer_value.selected_input_root != row.compiler_input_root:
        violations.append("selected_input_root_vs_checked_row")
    if producer_value.selected_input_root != ready.selected_input.input_root:
        violations.append("selected_input_root_vs_ready")

    if producer_value.label_scope != label_scope:
        violations.append("label_scope_mismatch")

    population = producer_value.member_population
    request = population.request
    selected_use = ready.selected_input.selected_use
    if request.affecting_work_id != selected_use.selected_amendment_id:
        violations.append("population_affecting_work_vs_ready")
    if request.affected_work_id != selected_use.work_binding_affected:
        violations.append("population_affected_work_vs_ready")

    if closed_evidence.eligibility_agreement is None:
        raise AssertionError("invariant violated: closed_evidence.eligibility_agreement is not None")
    if closed_evidence.formula_account is None:
        raise AssertionError("invariant violated: closed_evidence.formula_account is not None")
    for terminal in closed_evidence.eligibility_agreement.account.terminals:
        if type(terminal) is not EligibleExactWholeSectionReplace:
            continue
        if terminal.subject.affecting_work_id != selected_use.selected_amendment_id:
            violations.append("eligibility_affecting_work_vs_ready")
        if terminal.subject.affected_work_id != selected_use.work_binding_affected:
            violations.append("eligibility_affected_work_vs_ready")

    violations.extend(
        _selected_revision_digest_violations(
            selected_use=selected_use,
            selected_input=ready.selected_input,
            closed_evidence=closed_evidence,
        )
    )

    if not population.members:
        violations.append("empty_member_population_forbidden")
    else:
        try:
            check_finland_amendment_member_effect_population(population)
        # The population checker reports a non-reconstructible population as
        # TypeError/ValueError; any other exception is a defect and propagates.
        except (TypeError, ValueError) as exc:
            violations.append(f"member_population_check_failed:{type(exc).__name__}")

    try:
        validate_finland_source_formula_occurrence_account(
            closed_evidence.formula_account,
            request=population.request,
        )
    # Formula-account rejections are FinlandSourceFormulaAccountError
    # (ValueError) or TypeError; any other exception is a defect and propagates.
    except (TypeError, ValueError) as exc:
        violations.append(
            f"formula_account_validation_failed:{type(exc).__name__}"
        )
    if (
        population.formula_account is not None
        and (
            closed_evidence.formula_account.evidence_root
            != population.formula_account.evidence_root
        )
    ):
        violations.append("formula_account_vs_population_mismatch")

    # Ordered expression / action / draft / source ↔ formula / SEP / member.
    joined = _joined_scope_expression(
        label_scope=label_scope,
        closed_evidence=closed_evidence,
    )
    if joined is None:
        violations.append("ordered_expression_formula_join_absent")
    else:
        ordered_expression = _expression_labels(joined)
        expected = population.request.source_expression_request.expected_labels
        member_labels = tuple(member.label for member in population.members)
        if ordered_expression != expected:
            violations.append("ordered_expression_labels_vs_formula_request")
        if ordered_expression != member_labels:
            violations.append("ordered_expression_labels_vs_members")
        for terminal in closed_evidence.eligibility_agreement.account.terminals:
            if type(terminal) is not EligibleExactWholeSectionReplace:
                continue
            if not any(
                label in terminal.subject.profile.target_labels for label in label_scope
            ):
                continue
            if terminal.subject.profile.target_labels != expected:
                violations.append("ordered_eligible_labels_vs_formula_request")
            if terminal.subject.profile.target_labels != ordered_expression:
                violations.append("ordered_eligible_labels_vs_expression")

    verification = verify_finland_compiled_exact_section_replace(
        checked_population=population,
        product=producer_value.compiled_product,
    )
    if type(verification) is not FinlandCompiledExactSectionReplaceVerificationAgreement:
        violations.append("compiled_product_verification_disagreement")

    expected_crosswalk = compute_unit_crosswalk_root(
        member_population_root=population.population_root,
        compiled_account_root=producer_value.compiled_product.account_root,
        member_labels=tuple(m.label for m in population.members),
    )
    if expected_crosswalk != producer_value.unit_crosswalk_root:
        violations.append("unit_crosswalk_mismatch")

    actual_labels = tuple(member.label for member in population.members)
    if producer_account.covered_labels != actual_labels:
        violations.append("covered_labels_vs_population")
    missing = tuple(label for label in label_scope if label not in actual_labels)
    if missing:
        violations.append(f"coverage_incomplete:{missing!r}")

    if violations:
        return _check_result(
            outcome=FinlandAmendmentUnitCompilationCheckOutcome.CONTRADICTED,
            violations=tuple(dict.fromkeys(violations)),
            plan_account=plan_account,
            ready=ready,
            closed_evidence=closed_evidence,
            producer_account=producer_account,
            covered_labels=producer_account.covered_labels,
        )
    return _check_result(
        outcome=FinlandAmendmentUnitCompilationCheckOutcome.AGREED,
        violations=(),
        plan_account=plan_account,
        ready=ready,
        closed_evidence=closed_evidence,
        producer_account=producer_account,
        covered_labels=producer_account.covered_labels,
    )
