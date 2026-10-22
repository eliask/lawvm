"""Pure synthetic W3B source-unit hostile minimizers (Lane C prep).

EMISSION: BANK / CLAIM: OBSERVATION / SERVING: NO

Exercises a tests-local witness checker for source-unit denominator completeness
and direct compiled-occurrence conservation on immutable fixtures. Aligned with
 §4
negative variants and Gate 3 Lane C. Does not import ``process_pipeline``,
``replay_xml``, or production source-unit compiler owners.
"""

import hashlib
from dataclasses import dataclass
from enum import StrEnum

import pytest

_W3B_PROFILE = "lawvm.fi.compiled_exact_whole_section_replace.v1"
_W3B_AMENDMENT = "2026/87"
_W3B_AFFECTED = "2023/127"
_PINNED_COMPILER_INPUT_BASIS = "fixture:revision/1@a9e120117ff6af7997aabf63eb476bb9dbd5eab1"


class PhysicalFormulaOutcome(StrEnum):
    VERIFIED = "physical_formula_verified"
    WITHHELD = "physical_formula_withheld"
    DIGEST_MISMATCH = "physical_formula_digest_mismatch"


class MemberDisposition(StrEnum):
    ACCEPTED = "accepted"
    PAYLOAD_NOT_COMPUTED = "payload_not_computed"
    UNAVAILABLE = "unavailable"
    REJECTED = "rejected"


class UnitCompilationOutcome(StrEnum):
    COMPLETE = "source_unit_account_complete"
    PHYSICAL_UNAVAILABLE = "source_unit_physical_unavailable"
    MEMBER_DENOMINATOR_INCOMPLETE = "source_unit_member_denominator_incomplete"
    COMPILED_OCCURRENCE_REFUSED = "source_unit_compiled_occurrence_refused"


class W3bViolation(StrEnum):
    DENOMINATOR_INCOMPLETE = "denominator_incomplete"
    DENOMINATOR_EXTRANEOUS = "denominator_extraneous"
    DUPLICATE_INTRINSIC_MEMBER = "duplicate_intrinsic_member"
    SILENT_MEMBER_SKIP = "silent_member_skip"
    ACCEPTED_WITHOUT_DIRECT_OCCURRENCE = "accepted_without_direct_occurrence"
    ACCEPTED_WITH_DOUBLE_OUTPUT = "accepted_with_double_output"
    PHYSICAL_WITHHELD_BUT_MEMBERS_EMITTED = "physical_withheld_but_members_emitted"
    DIGEST_MISMATCH_BUT_MEMBERS_EMITTED = "digest_mismatch_but_members_emitted"
    LABEL_CARDINALITY_MISMATCH = "label_cardinality_mismatch"
    COVERAGE_UNDERCOUNT = "coverage_undercount"


@dataclass(frozen=True, slots=True)
class CompilerInputStub:
    selected_revision_ref: str
    expected_digest: str
    observed_digest: str | None


@dataclass(frozen=True, slots=True)
class MemberOutputRow:
    label: str
    disposition: MemberDisposition
    compiled_occurrence_root: str | None
    terminal_code: str | None


@dataclass(frozen=True, slots=True)
class SourceUnitCoverage:
    members_declared: int
    members_owned: int
    outputs_emitted: int


@dataclass(frozen=True, slots=True)
class W3bSourceUnitWitness:
    profile_id: str
    amendment_id: str
    affected_work_id: str
    compiler_input: CompilerInputStub
    physical_outcome: PhysicalFormulaOutcome
    request_labels: tuple[str, ...]
    member_rows: tuple[MemberOutputRow, ...]
    coverage: SourceUnitCoverage
    unit_outcome: UnitCompilationOutcome


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def check_source_unit_conservation(
    witness: W3bSourceUnitWitness,
) -> tuple[W3bViolation, ...]:
    """Return violations; empty tuple means checker-consistent immutable account."""
    violations: list[W3bViolation] = []

    declared = witness.request_labels
    row_labels = [row.label for row in witness.member_rows]

    if len(row_labels) != len(set(row_labels)):
        violations.append(W3bViolation.DUPLICATE_INTRINSIC_MEMBER)

    physical_blocks_member_denominator = (
        witness.physical_outcome is not PhysicalFormulaOutcome.VERIFIED
    )

    declared_set = set(declared)
    row_set = set(row_labels)
    if not physical_blocks_member_denominator:
        if declared_set - row_set:
            violations.append(W3bViolation.DENOMINATOR_INCOMPLETE)
            violations.append(W3bViolation.SILENT_MEMBER_SKIP)
        if row_set - declared_set:
            violations.append(W3bViolation.DENOMINATOR_EXTRANEOUS)

        if witness.coverage.members_declared != len(declared):
            violations.append(W3bViolation.LABEL_CARDINALITY_MISMATCH)
        if witness.coverage.members_owned != len(row_set):
            violations.append(W3bViolation.COVERAGE_UNDERCOUNT)

    if physical_blocks_member_denominator:
        if witness.member_rows:
            if witness.physical_outcome is PhysicalFormulaOutcome.WITHHELD:
                violations.append(W3bViolation.PHYSICAL_WITHHELD_BUT_MEMBERS_EMITTED)
            else:
                violations.append(W3bViolation.DIGEST_MISMATCH_BUT_MEMBERS_EMITTED)

    for row in witness.member_rows:
        has_occ = row.compiled_occurrence_root is not None
        has_term = row.terminal_code is not None
        if row.disposition is MemberDisposition.ACCEPTED:
            if not has_occ and not has_term:
                violations.append(W3bViolation.ACCEPTED_WITHOUT_DIRECT_OCCURRENCE)
            if has_occ and has_term:
                violations.append(W3bViolation.ACCEPTED_WITH_DOUBLE_OUTPUT)

    return tuple(dict.fromkeys(violations))


def _good_compiler_input() -> CompilerInputStub:
    payload = b"<amendment id='2026/87'><muutos kohde='2023/127' label='3'/></amendment>"
    digest = _digest(payload)
    return CompilerInputStub(
        selected_revision_ref=_PINNED_COMPILER_INPUT_BASIS,
        expected_digest=digest,
        observed_digest=digest,
    )


def _two_member_positive_rows() -> tuple[MemberOutputRow, ...]:
    return (
        MemberOutputRow("3", MemberDisposition.ACCEPTED, "occ-root:sec-3", None),
        MemberOutputRow("4", MemberDisposition.ACCEPTED, "occ-root:sec-4", None),
    )


def test_su_positive_two_label_denominator_and_occurrences_conserved() -> None:
    """Positive: declared labels 3/4 each own one direct compiled occurrence."""
    rows = _two_member_positive_rows()
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.VERIFIED,
        request_labels=("3", "4"),
        member_rows=rows,
        coverage=SourceUnitCoverage(
            members_declared=2,
            members_owned=2,
            outputs_emitted=2,
        ),
        unit_outcome=UnitCompilationOutcome.COMPLETE,
    )
    assert check_source_unit_conservation(witness) == ()


def test_su_n2_label_cardinality_mismatch_detected() -> None:
    """N2: request declares two labels; coverage claims one — hostile."""
    rows = (MemberOutputRow("3", MemberDisposition.ACCEPTED, "occ-root:sec-3", None),)
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.VERIFIED,
        request_labels=("3", "4"),
        member_rows=rows,
        coverage=SourceUnitCoverage(
            members_declared=2,
            members_owned=1,
            outputs_emitted=1,
        ),
        unit_outcome=UnitCompilationOutcome.MEMBER_DENOMINATOR_INCOMPLETE,
    )
    violations = check_source_unit_conservation(witness)
    assert W3bViolation.DENOMINATOR_INCOMPLETE in violations
    assert W3bViolation.SILENT_MEMBER_SKIP in violations


def test_su_coverage_declared_count_mismatch_detected() -> None:
    """Coverage ledger must match request label cardinality (N2 ledger variant)."""
    rows = _two_member_positive_rows()
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.VERIFIED,
        request_labels=("3", "4"),
        member_rows=rows,
        coverage=SourceUnitCoverage(
            members_declared=3,
            members_owned=2,
            outputs_emitted=2,
        ),
        unit_outcome=UnitCompilationOutcome.MEMBER_DENOMINATOR_INCOMPLETE,
    )
    assert W3bViolation.LABEL_CARDINALITY_MISMATCH in check_source_unit_conservation(
        witness
    )


def test_su_n3_duplicate_intrinsic_member_refused() -> None:
    """N3: duplicate label in population — compiled verification must refuse."""
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.VERIFIED,
        request_labels=("3",),
        member_rows=(
            MemberOutputRow("3", MemberDisposition.ACCEPTED, "occ-a", None),
            MemberOutputRow("3", MemberDisposition.ACCEPTED, "occ-b", None),
        ),
        coverage=SourceUnitCoverage(
            members_declared=1,
            members_owned=2,
            outputs_emitted=2,
        ),
        unit_outcome=UnitCompilationOutcome.COMPILED_OCCURRENCE_REFUSED,
    )
    assert W3bViolation.DUPLICATE_INTRINSIC_MEMBER in check_source_unit_conservation(
        witness
    )


def test_su_n4_withheld_physical_formula_no_silent_member_population() -> None:
    """N4: withheld physical formula — member rows must not appear."""
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.WITHHELD,
        request_labels=("3", "4"),
        member_rows=(),
        coverage=SourceUnitCoverage(
            members_declared=2,
            members_owned=0,
            outputs_emitted=0,
        ),
        unit_outcome=UnitCompilationOutcome.PHYSICAL_UNAVAILABLE,
    )
    assert check_source_unit_conservation(witness) == ()
    hostile = W3bSourceUnitWitness(
        profile_id=witness.profile_id,
        amendment_id=witness.amendment_id,
        affected_work_id=witness.affected_work_id,
        compiler_input=witness.compiler_input,
        physical_outcome=PhysicalFormulaOutcome.WITHHELD,
        request_labels=witness.request_labels,
        member_rows=_two_member_positive_rows(),
        coverage=SourceUnitCoverage(
            members_declared=2,
            members_owned=2,
            outputs_emitted=2,
        ),
        unit_outcome=witness.unit_outcome,
    )
    assert (
        W3bViolation.PHYSICAL_WITHHELD_BUT_MEMBERS_EMITTED
        in check_source_unit_conservation(hostile)
    )


def test_su_n1_digest_mismatch_blocks_member_emission() -> None:
    """N1: digest mismatch on compiler input stub — no member denominator build."""
    good = _good_compiler_input()
    bad = CompilerInputStub(
        selected_revision_ref=good.selected_revision_ref,
        expected_digest=good.expected_digest,
        observed_digest=_digest(b"<tampered/>"),
    )
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=bad,
        physical_outcome=PhysicalFormulaOutcome.DIGEST_MISMATCH,
        request_labels=("3", "4"),
        member_rows=(),
        coverage=SourceUnitCoverage(
            members_declared=2,
            members_owned=0,
            outputs_emitted=0,
        ),
        unit_outcome=UnitCompilationOutcome.PHYSICAL_UNAVAILABLE,
    )
    assert check_source_unit_conservation(witness) == ()
    assert (
        W3bViolation.DIGEST_MISMATCH_BUT_MEMBERS_EMITTED
        in check_source_unit_conservation(
            W3bSourceUnitWitness(
                profile_id=witness.profile_id,
                amendment_id=witness.amendment_id,
                affected_work_id=witness.affected_work_id,
                compiler_input=witness.compiler_input,
                physical_outcome=witness.physical_outcome,
                request_labels=witness.request_labels,
                member_rows=_two_member_positive_rows(),
                coverage=SourceUnitCoverage(2, 2, 2),
                unit_outcome=witness.unit_outcome,
            )
        )
    )


def test_su_accepted_member_requires_exactly_one_direct_output() -> None:
    """Direct occurrence conservation: ACCEPTED cannot be silent or double-emitted."""
    base = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.VERIFIED,
        request_labels=("3",),
        member_rows=(
            MemberOutputRow("3", MemberDisposition.ACCEPTED, "occ-only", None),
        ),
        coverage=SourceUnitCoverage(1, 1, 1),
        unit_outcome=UnitCompilationOutcome.COMPLETE,
    )
    assert check_source_unit_conservation(base) == ()

    silent = W3bSourceUnitWitness(
        profile_id=base.profile_id,
        amendment_id=base.amendment_id,
        affected_work_id=base.affected_work_id,
        compiler_input=base.compiler_input,
        physical_outcome=base.physical_outcome,
        request_labels=base.request_labels,
        member_rows=(
            MemberOutputRow("3", MemberDisposition.ACCEPTED, None, None),
        ),
        coverage=base.coverage,
        unit_outcome=UnitCompilationOutcome.COMPILED_OCCURRENCE_REFUSED,
    )
    assert (
        W3bViolation.ACCEPTED_WITHOUT_DIRECT_OCCURRENCE
        in check_source_unit_conservation(silent)
    )

    double = W3bSourceUnitWitness(
        profile_id=base.profile_id,
        amendment_id=base.amendment_id,
        affected_work_id=base.affected_work_id,
        compiler_input=base.compiler_input,
        physical_outcome=base.physical_outcome,
        request_labels=base.request_labels,
        member_rows=(
            MemberOutputRow(
                "3",
                MemberDisposition.ACCEPTED,
                "occ-root",
                "terminal:duplicate",
            ),
        ),
        coverage=base.coverage,
        unit_outcome=UnitCompilationOutcome.COMPILED_OCCURRENCE_REFUSED,
    )
    assert (
        W3bViolation.ACCEPTED_WITH_DOUBLE_OUTPUT
        in check_source_unit_conservation(double)
    )


def test_su_extraneous_member_not_in_request_detected() -> None:
    """Declared denominator is closed: stray member label is extraneous."""
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.VERIFIED,
        request_labels=("3",),
        member_rows=(
            MemberOutputRow("3", MemberDisposition.ACCEPTED, "occ-3", None),
            MemberOutputRow("99", MemberDisposition.ACCEPTED, "occ-99", None),
        ),
        coverage=SourceUnitCoverage(members_declared=1, members_owned=2, outputs_emitted=2),
        unit_outcome=UnitCompilationOutcome.MEMBER_DENOMINATOR_INCOMPLETE,
    )
    assert W3bViolation.DENOMINATOR_EXTRANEOUS in check_source_unit_conservation(
        witness
    )


@pytest.mark.parametrize(
    "terminal_only",
    (True,),
)
def test_su_accepted_terminal_without_occurrence_allowed(terminal_only: bool) -> None:
    """Closed terminal on a member satisfies direct-output conservation (no silent drop)."""
    witness = W3bSourceUnitWitness(
        profile_id=_W3B_PROFILE,
        amendment_id=_W3B_AMENDMENT,
        affected_work_id=_W3B_AFFECTED,
        compiler_input=_good_compiler_input(),
        physical_outcome=PhysicalFormulaOutcome.VERIFIED,
        request_labels=("3",),
        member_rows=(
            MemberOutputRow(
                "3",
                MemberDisposition.PAYLOAD_NOT_COMPUTED,
                None,
                "terminal:payload_not_computed",
            ),
        ),
        coverage=SourceUnitCoverage(members_declared=1, members_owned=1, outputs_emitted=1),
        unit_outcome=UnitCompilationOutcome.COMPLETE,
    )
    assert check_source_unit_conservation(witness) == ()
