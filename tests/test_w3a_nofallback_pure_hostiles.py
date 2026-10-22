"""Pure synthetic W3A no-fallback hostile minimizers (Lane S).

EMISSION: BANK / CLAIM: OBSERVATION / SERVING: NO

Exercises a tests-local witness checker aligned with
.
Does not import Finland replay/selection serving owners or assert incumbent
``read_source_staged`` behavior as gold authority.
"""

import hashlib
from dataclasses import dataclass
from enum import StrEnum

import pytest

# Profile anchor (observation labels only — not production profile refs).
_W3A_PRIMARY_AMENDMENT = "2026/87"
_W3A_AFFECTED_WORK = "2023/127"
_PINNED_UNIVERSE_BASIS = "pinned_farchive_at_a9e120117ff6af7997aabf63eb476bb9dbd5eab1"


class ReadOutcome(StrEnum):
    PRODUCED = "SelectedSourceReadProduced"
    UNAVAILABLE = "SelectedSourceReadUnavailable"
    CONTRADICTED = "SelectedSourceReadContradicted"


class CompilationOutcome(StrEnum):
    CONSUMED = "SelectedSourceConsumedByCompiler"
    READ_UNAVAILABLE = "SelectedSourceReadUnavailable"
    READ_CONTRADICTED = "SelectedSourceReadContradicted"
    COMPILATION_UNAVAILABLE = "SelectedSourceCompilationUnavailable"
    COMPILATION_CONTRADICTED = "SelectedSourceCompilationContradicted"
    WITHHELD = "SelectedSourceCompilationWithheld"


class NofallbackViolation(StrEnum):
    REVISION_SUBSTITUTION = "revision_substitution"
    SELECTION_ROOT_REWRITE = "selection_root_rewrite"
    IMPLICIT_LATEST_UNIVERSE = "implicit_latest_universe"
    DIGEST_MISMATCH_AS_PRODUCED = "digest_mismatch_as_produced"
    SELECTOR_RERUN_AFTER_FAILURE = "selector_rerun_after_failure"
    ID_KEYED_SEMANTIC_READ = "id_keyed_semantic_read"


@dataclass(frozen=True, slots=True)
class RevisionRef:
    revision_id: str
    amendment_id: str


@dataclass(frozen=True, slots=True)
class SelectionFrozen:
    """Minimal immutable selection account root (synthetic)."""

    selection_root: str
    selected_revision: RevisionRef
    expected_content_digest: str


@dataclass(frozen=True, slots=True)
class ReadAttempt:
    revision: RevisionRef
    expected_digest: str
    observed_digest: str | None
    outcome: ReadOutcome


@dataclass(frozen=True, slots=True)
class W3aWitnessScenario:
    profile_amendment: str
    affected_work: str
    universe_basis: str
    selection: SelectionFrozen
    read_attempts: tuple[ReadAttempt, ...]
    read_outcome: ReadOutcome
    compilation_outcome: CompilationOutcome | None
    selector_rerun_after_read_failure: bool = False
    id_keyed_substitute_read: bool = False


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def check_nofallback_invariants(scenario: W3aWitnessScenario) -> tuple[NofallbackViolation, ...]:
    """Return violations; empty tuple means the hostile shape is checker-consistent."""
    violations: list[NofallbackViolation] = []

    if scenario.universe_basis.startswith("latest_cached_editorial"):
        violations.append(NofallbackViolation.IMPLICIT_LATEST_UNIVERSE)
    if "keeper_global_latest" in scenario.universe_basis:
        violations.append(NofallbackViolation.IMPLICIT_LATEST_UNIVERSE)

    selected = scenario.selection.selected_revision
    for attempt in scenario.read_attempts:
        if attempt.revision.revision_id != selected.revision_id:
            violations.append(NofallbackViolation.REVISION_SUBSTITUTION)
        if attempt.expected_digest != scenario.selection.expected_content_digest:
            violations.append(NofallbackViolation.SELECTION_ROOT_REWRITE)

    # Derive contradiction from evidence: a PRODUCED attempt (or aggregate
    # PRODUCED outcome) with a wrong observed digest is a violation whether or
    # not the producer already labeled the aggregate CONTRADICTED.
    for attempt in scenario.read_attempts:
        digest_mismatches = (
            attempt.observed_digest is not None
            and attempt.observed_digest != attempt.expected_digest
        )
        if not digest_mismatches:
            continue
        if attempt.outcome is ReadOutcome.PRODUCED:
            violations.append(NofallbackViolation.DIGEST_MISMATCH_AS_PRODUCED)
        elif (
            scenario.read_outcome is ReadOutcome.PRODUCED
            and attempt.outcome is not ReadOutcome.CONTRADICTED
        ):
            violations.append(NofallbackViolation.DIGEST_MISMATCH_AS_PRODUCED)

    if scenario.selector_rerun_after_read_failure:
        violations.append(NofallbackViolation.SELECTOR_RERUN_AFTER_FAILURE)

    if scenario.id_keyed_substitute_read:
        violations.append(NofallbackViolation.ID_KEYED_SEMANTIC_READ)

    return tuple(dict.fromkeys(violations))


def _selection_for_revision_a() -> SelectionFrozen:
    good_bytes = b"<amendment id='2026/87'/>"
    return SelectionFrozen(
        selection_root="sel-root:fi_amend_2026_87_instruction@rev-a",
        selected_revision=RevisionRef("rev-a", _W3A_PRIMARY_AMENDMENT),
        expected_content_digest=_digest(good_bytes),
    )


def test_nf_digest_contradicted_never_lowers_to_produced() -> None:
    """NF-DIGEST: digest mismatch → Contradicted; not id-keyed re-read."""
    selection = _selection_for_revision_a()
    wrong = _digest(b"<tampered/>")
    scenario = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis=_PINNED_UNIVERSE_BASIS,
        selection=selection,
        read_attempts=(
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=selection.expected_content_digest,
                observed_digest=wrong,
                outcome=ReadOutcome.CONTRADICTED,
            ),
        ),
        read_outcome=ReadOutcome.CONTRADICTED,
        compilation_outcome=CompilationOutcome.READ_CONTRADICTED,
    )
    assert check_nofallback_invariants(scenario) == ()
    bad = scenario.read_attempts[0]
    forgiving = ReadAttempt(
        revision=bad.revision,
        expected_digest=bad.expected_digest,
        observed_digest=bad.observed_digest,
        outcome=ReadOutcome.PRODUCED,
    )
    assert NofallbackViolation.DIGEST_MISMATCH_AS_PRODUCED in check_nofallback_invariants(
        W3aWitnessScenario(
            profile_amendment=scenario.profile_amendment,
            affected_work=scenario.affected_work,
            universe_basis=scenario.universe_basis,
            selection=scenario.selection,
            read_attempts=(forgiving,),
            read_outcome=ReadOutcome.CONTRADICTED,
            compilation_outcome=scenario.compilation_outcome,
        )
    )


def test_nf_digest_mismatch_under_produced_aggregate_is_violation() -> None:
    """Checker must derive contradiction from evidence, not producer labels.

    Wrong observed digest with attempt+aggregate both PRODUCED must violate
    (Pro 2026-10-22 admitted scaffold hole).
    """
    selection = _selection_for_revision_a()
    wrong = _digest(b"<tampered/>")
    silent = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis=_PINNED_UNIVERSE_BASIS,
        selection=selection,
        read_attempts=(
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=selection.expected_content_digest,
                observed_digest=wrong,
                outcome=ReadOutcome.PRODUCED,
            ),
        ),
        read_outcome=ReadOutcome.PRODUCED,
        compilation_outcome=CompilationOutcome.CONSUMED,
    )
    assert (
        NofallbackViolation.DIGEST_MISMATCH_AS_PRODUCED
        in check_nofallback_invariants(silent)
    )


def test_nf_missing_unavailable_no_substitute_revision() -> None:
    """NF-MISSING: absent bytes → Unavailable on selected revision only."""
    selection = _selection_for_revision_a()
    scenario = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis=_PINNED_UNIVERSE_BASIS,
        selection=selection,
        read_attempts=(
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=selection.expected_content_digest,
                observed_digest=None,
                outcome=ReadOutcome.UNAVAILABLE,
            ),
        ),
        read_outcome=ReadOutcome.UNAVAILABLE,
        compilation_outcome=CompilationOutcome.READ_UNAVAILABLE,
        id_keyed_substitute_read=False,
    )
    assert check_nofallback_invariants(scenario) == ()
    assert (
        NofallbackViolation.ID_KEYED_SEMANTIC_READ
        in check_nofallback_invariants(
            W3aWitnessScenario(
                profile_amendment=scenario.profile_amendment,
                affected_work=scenario.affected_work,
                universe_basis=scenario.universe_basis,
                selection=scenario.selection,
                read_attempts=scenario.read_attempts,
                read_outcome=scenario.read_outcome,
                compilation_outcome=scenario.compilation_outcome,
                id_keyed_substitute_read=True,
            )
        )
    )


def test_nf_parse_compilation_frontier_selection_unchanged() -> None:
    """NF-PARSE: parse fail after exact read — compilation terminal; selection frozen."""
    selection = _selection_for_revision_a()
    scenario = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis=_PINNED_UNIVERSE_BASIS,
        selection=selection,
        read_attempts=(
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=selection.expected_content_digest,
                observed_digest=selection.expected_content_digest,
                outcome=ReadOutcome.PRODUCED,
            ),
        ),
        read_outcome=ReadOutcome.PRODUCED,
        compilation_outcome=CompilationOutcome.COMPILATION_UNAVAILABLE,
        selector_rerun_after_read_failure=False,
    )
    assert check_nofallback_invariants(scenario) == ()
    assert (
        NofallbackViolation.SELECTOR_RERUN_AFTER_FAILURE
        in check_nofallback_invariants(
            W3aWitnessScenario(
                profile_amendment=scenario.profile_amendment,
                affected_work=scenario.affected_work,
                universe_basis=scenario.universe_basis,
                selection=scenario.selection,
                read_attempts=scenario.read_attempts,
                read_outcome=ReadOutcome.PRODUCED,
                compilation_outcome=scenario.compilation_outcome,
                selector_rerun_after_read_failure=True,
            )
        )
    )


def test_nf_revision_b_never_attempted() -> None:
    """NF-REVISION-B: revision B readable in store must not be tried when A is selected."""
    selection = _selection_for_revision_a()
    revision_b = RevisionRef("rev-b", _W3A_PRIMARY_AMENDMENT)
    scenario = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis=_PINNED_UNIVERSE_BASIS,
        selection=selection,
        read_attempts=(
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=selection.expected_content_digest,
                observed_digest=None,
                outcome=ReadOutcome.UNAVAILABLE,
            ),
        ),
        read_outcome=ReadOutcome.UNAVAILABLE,
        compilation_outcome=CompilationOutcome.READ_UNAVAILABLE,
    )
    assert check_nofallback_invariants(scenario) == ()

    fallback_attempt = ReadAttempt(
        revision=revision_b,
        expected_digest=selection.expected_content_digest,
        observed_digest=selection.expected_content_digest,
        outcome=ReadOutcome.PRODUCED,
    )
    assert NofallbackViolation.REVISION_SUBSTITUTION in check_nofallback_invariants(
        W3aWitnessScenario(
            profile_amendment=scenario.profile_amendment,
            affected_work=scenario.affected_work,
            universe_basis=scenario.universe_basis,
            selection=scenario.selection,
            read_attempts=(scenario.read_attempts[0], fallback_attempt),
            read_outcome=ReadOutcome.UNAVAILABLE,
            compilation_outcome=scenario.compilation_outcome,
        )
    )


def test_nf_tempt_latest_implicit_universe_rejected() -> None:
    """NF-TEMPT-LATEST: ambient latest editorial universe is not W3A-closed."""
    selection = _selection_for_revision_a()
    scenario = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis="latest_cached_editorial()",
        selection=selection,
        read_attempts=(),
        read_outcome=ReadOutcome.UNAVAILABLE,
        compilation_outcome=None,
    )
    assert check_nofallback_invariants(scenario) == (
        NofallbackViolation.IMPLICIT_LATEST_UNIVERSE,
    )


def test_n7_replica_failover_same_revision_allowed() -> None:
    """N7: transport replica failover — same revision and digest only."""
    selection = _selection_for_revision_a()
    digest = selection.expected_content_digest
    scenario = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis=_PINNED_UNIVERSE_BASIS,
        selection=selection,
        read_attempts=(
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=digest,
                observed_digest=None,
                outcome=ReadOutcome.UNAVAILABLE,
            ),
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=digest,
                observed_digest=digest,
                outcome=ReadOutcome.PRODUCED,
            ),
        ),
        read_outcome=ReadOutcome.PRODUCED,
        compilation_outcome=CompilationOutcome.CONSUMED,
    )
    assert check_nofallback_invariants(scenario) == ()


@pytest.mark.parametrize(
    "forbidden_flag",
    (
        "selector_rerun_after_read_failure",
        "id_keyed_substitute_read",
    ),
)
def test_forbidden_fallback_flags_are_detected(forbidden_flag: str) -> None:
    """Cross-cutting: outline §3.3 forbidden recovery paths must surface as violations."""
    selection = _selection_for_revision_a()
    base = W3aWitnessScenario(
        profile_amendment=_W3A_PRIMARY_AMENDMENT,
        affected_work=_W3A_AFFECTED_WORK,
        universe_basis=_PINNED_UNIVERSE_BASIS,
        selection=selection,
        read_attempts=(
            ReadAttempt(
                revision=selection.selected_revision,
                expected_digest=selection.expected_content_digest,
                observed_digest=None,
                outcome=ReadOutcome.UNAVAILABLE,
            ),
        ),
        read_outcome=ReadOutcome.UNAVAILABLE,
        compilation_outcome=CompilationOutcome.READ_UNAVAILABLE,
    )
    hostile = W3aWitnessScenario(
        profile_amendment=base.profile_amendment,
        affected_work=base.affected_work,
        universe_basis=base.universe_basis,
        selection=base.selection,
        read_attempts=base.read_attempts,
        read_outcome=base.read_outcome,
        compilation_outcome=base.compilation_outcome,
        selector_rerun_after_read_failure=forbidden_flag == "selector_rerun_after_read_failure",
        id_keyed_substitute_read=forbidden_flag == "id_keyed_substitute_read",
    )
    violations = check_nofallback_invariants(hostile)
    assert violations != ()
