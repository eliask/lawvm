"""Tests for the canonical core stage-result types (Wave 0 FOUNDATION).

Covers: construction, empty/identity defaults (total-accounting), the authority
firewall default (``effect_execution_authorization=False``), the coverage partition account,
and the PartitionResult-vs-FilterResult relationship. See
.
"""

from dataclasses import replace
from typing import Any, cast

import pytest

from lawvm.core.execution_authorization import AssessmentVerdict, ExecutionAuthorization
from lawvm.core.filter_result import FilterResult, RejectedItem
from lawvm.core.phase_result import Finding
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import (
    EMPTY_EVIDENCE,
    NEUTRAL_AUTHORITY,
    NOT_ASSERTED_COVERAGE,
    AuthoritySurface,
    CoverageAssertionState,
    CoverageCertificate,
    EvidenceBundle,
    PartitionResult,
    Residual,
    StageResult,
    asserted_complete_coverage,
    blocked_coverage,
    not_asserted_coverage,
)
from lawvm.core.universe_accounting import (
    EnumerationPolicy,
    EnumerationTermination,
    declare_universe,
    enumerate_universe,
)
from lawvm.substrate.roots import leaf_hash

# ---------------------------------------------------------------------------
# Identity / empty defaults — total-accounting "nothing to report".
# ---------------------------------------------------------------------------


def test_stage_result_empty_defaults_construct_trivially() -> None:
    result: StageResult[int] = StageResult(value=7)
    assert result.value == 7
    assert result.evidence is EMPTY_EVIDENCE
    assert result.residuals == ()
    assert result.findings == ()
    assert result.coverage is NOT_ASSERTED_COVERAGE
    assert result.authority is NEUTRAL_AUTHORITY
    assert result.coverage.assertion_state is CoverageAssertionState.NOT_ASSERTED
    assert result.coverage.is_clean() is False
    # empty residuals == no residual rows emitted (not a universe-complete claim)
    assert result.has_blocking_residual() is False


def test_empty_evidence_is_empty() -> None:
    assert EMPTY_EVIDENCE.is_empty() is True
    assert EvidenceBundle().is_empty() is True


def test_not_asserted_coverage_is_not_clean() -> None:
    assert NOT_ASSERTED_COVERAGE.is_partition() is False
    assert NOT_ASSERTED_COVERAGE.is_clean() is False
    assert NOT_ASSERTED_COVERAGE.partition_total() == 0
    assert NOT_ASSERTED_COVERAGE.assertion_state is CoverageAssertionState.NOT_ASSERTED
    assert CoverageCertificate().is_clean() is False


def test_asserted_complete_requires_universe_identity() -> None:
    with pytest.raises(ValueError, match="universe_identity"):
        CoverageCertificate(
            assertion_state=CoverageAssertionState.ASSERTED_COMPLETE,
            totality_claimed=True,
            universe_identity="",
            universe_enumeration_root="sha256:dead",
        )
    declaration = declare_universe(
        subject_id="test.empty_pop",
        input_root=leaf_hash("lawvm.test.input", {"k": "empty"}),
        population_kind="source_units",
        enumeration_policy=EnumerationPolicy.INDEPENDENT_SCAN,
        enumerator_implementation="tests.test_stage_result",
        item_id_root="lawvm.test.source_unit.v1",
    )
    empty_receipt = enumerate_universe(declaration, discovered_members=())
    empty_pop = asserted_complete_coverage(
        receipt=empty_receipt,
        unit="source_units",
        total=0,
        owned=0,
    )
    assert empty_pop.is_clean() is True
    assert empty_pop.universe_identity
    assert empty_pop.universe_enumeration_root


def test_deleting_source_unit_changes_universe_identity_or_blocks() -> None:
    """Strongest falsifier: omit one enumerated member before claiming complete."""
    declaration = declare_universe(
        subject_id="test.source_units",
        input_root=leaf_hash("lawvm.test.input", {"bundle": "demo"}),
        population_kind="source_units",
        enumeration_policy=EnumerationPolicy.INDEPENDENT_SCAN,
        enumerator_implementation="tests.test_stage_result",
        item_id_root="lawvm.test.source_unit.v1",
    )
    members = ("unit-a", "unit-b", "unit-c")
    full_receipt = enumerate_universe(declaration, discovered_members=members)
    omitted_receipt = enumerate_universe(declaration, discovered_members=members[:-1])
    complete = asserted_complete_coverage(
        receipt=full_receipt,
        unit="source_units",
        total=3,
        owned=3,
    )
    omitted = asserted_complete_coverage(
        receipt=omitted_receipt,
        unit="source_units",
        total=2,
        owned=2,
    )
    assert complete.universe_identity != omitted.universe_identity
    assert complete.universe_enumeration_root != omitted.universe_enumeration_root
    blocked = blocked_coverage(
        unit="source_units",
        total=3,
        owned=2,
        residual=0,
        violation=0,
        receipt=full_receipt,
        totality_claimed=False,
    )
    assert blocked.assertion_state is CoverageAssertionState.BLOCKED
    assert blocked.is_clean() is False
    assert not_asserted_coverage(unit="source_units", total=3, owned=3).is_clean() is False


# ---------------------------------------------------------------------------
# Authority firewall — neutral surface is non-authoritative by construction.
# ---------------------------------------------------------------------------


def test_neutral_authority_is_not_effect_execution_authorization() -> None:
    assert NEUTRAL_AUTHORITY.is_neutral() is True
    assert NEUTRAL_AUTHORITY.effect_execution_authorization is False
    assert AuthoritySurface().effect_execution_authorization is False


def test_stage_result_default_authority_is_not_effect_execution_authorization() -> None:
    # The firewall in the DEFAULTS: a stage that attaches no authority is
    # non-authoritative without the author having to set anything.
    assert StageResult(value=object()).authority.effect_execution_authorization is False


def test_authority_surface_replay_authority_requires_explicit_grant() -> None:
    granting = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.SATISFIED,
        authorization_status="granted",
        authorization_rule_id="rule.x",
        owner_phase="apply",
        strict_disposition="record",
        required_proofs=(),
        safe_default="record",
    )
    surface = AuthoritySurface(authorization=granting)
    assert surface.assessment_satisfied() is True
    assert surface.is_neutral() is False

    non_granting = ExecutionAuthorization(
        assessment_verdict=AssessmentVerdict.UNSATISFIED,
        authorization_status="blocked",
        authorization_rule_id="rule.y",
        owner_phase="apply",
        strict_disposition="block",
        required_proofs=("proof.a",),
        safe_default="block",
    )
    assert AuthoritySurface(authorization=non_granting).assessment_satisfied() is False


def test_authority_surface_rejects_wrong_types() -> None:
    with pytest.raises(ValueError):
        AuthoritySurface(authorization="nope")  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        AuthoritySurface(source_admission="nope")  # ty: ignore[invalid-argument-type]


# ---------------------------------------------------------------------------
# Residual.
# ---------------------------------------------------------------------------


def test_residual_requires_kind_and_reason() -> None:
    with pytest.raises(ValueError):
        Residual(kind="", reason="x")
    with pytest.raises(ValueError):
        Residual(kind="x", reason="  ")


def test_residual_defaults_blocking() -> None:
    residual = Residual(kind="out_of_scope", reason="not in this lens")
    assert residual.blocking is True
    assert residual.char_start is None
    benign = Residual(kind="benign_uninterpreted", reason="prose", blocking=False)
    assert benign.blocking is False


def test_residual_rejects_untyped_direct_metadata() -> None:
    residual = Residual(
        kind="typed_residual",
        reason="explicit residue",
        scope="source-unit",
        source_unit_id="unit-1",
        char_start=1,
        char_end=4,
        text="residue",
    )

    with pytest.raises(TypeError, match="kind.*string"):
        replace(residual, kind=cast(Any, 1))
    with pytest.raises(TypeError, match="scope.*string"):
        replace(residual, scope=cast(Any, 1))
    with pytest.raises(TypeError, match="source_unit_id.*string"):
        replace(residual, source_unit_id=cast(Any, 1))
    with pytest.raises(TypeError, match="char_start.*integer"):
        replace(residual, char_start=cast(Any, "1"))
    with pytest.raises(TypeError, match="char_end.*integer"):
        replace(residual, char_end=cast(Any, True))
    with pytest.raises(ValueError, match="char_start must be non-negative"):
        replace(residual, char_start=-1)
    with pytest.raises(ValueError, match="char_end must be >= Residual.char_start"):
        replace(residual, char_end=0)
    with pytest.raises(TypeError, match="text.*string"):
        replace(residual, text=cast(Any, 1))
    with pytest.raises(TypeError, match="blocking.*boolean"):
        replace(residual, blocking=cast(Any, 1))


# ---------------------------------------------------------------------------
# CoverageCertificate — the partition account.
# ---------------------------------------------------------------------------


def test_coverage_certificate_partition_and_clean() -> None:
    cert = CoverageCertificate(
        unit="tokens",
        total=10,
        owned=8,
        benign=1,
        residual=1,
        violation=0,
        totality_claimed=True,
    )
    assert cert.partition_total() == 10
    assert cert.is_partition() is True
    assert cert.assertion_state is CoverageAssertionState.ASSERTED_COMPLETE
    assert cert.universe_identity  # receipt-backed, not the bare unit label
    assert cert.universe_enumeration_root
    assert cert.universe_identity != "tokens"
    # Residual-bearing producer-declared accounts are accounting-complete for
    # violations only — never residual-free or reliance-grade.
    assert cert.is_no_violation_partition() is True
    assert cert.is_clean() is False
    assert cert.is_producer_declared_enumeration() is True
    assert cert.is_reliance_grade_coverage() is False


def test_coverage_certificate_residual_free_producer_declared_not_reliance() -> None:
    cert = CoverageCertificate(
        unit="tokens",
        total=10,
        owned=9,
        benign=1,
        residual=0,
        violation=0,
        totality_claimed=True,
    )
    assert cert.is_clean() is True
    assert cert.is_producer_declared_enumeration() is True
    assert cert.is_reliance_grade_coverage() is False


def test_coverage_certificate_violation_is_not_clean() -> None:
    cert = CoverageCertificate(
        unit="tokens",
        total=10,
        owned=7,
        benign=1,
        residual=1,
        violation=1,
        totality_claimed=True,
    )
    assert cert.is_clean() is False
    assert cert.is_partition() is True


def test_coverage_certificate_non_total_when_classes_do_not_sum() -> None:
    cert = CoverageCertificate(
        unit="tokens", total=10, owned=3, totality_claimed=True
    )
    assert cert.is_partition() is False
    # Zero known violations does not turn an incomplete denominator into a
    # clean claim.  ``is_clean`` must carry the totality guard as well.
    assert cert.is_clean() is False


def test_coverage_certificate_open_account_not_a_partition() -> None:
    # totality not claimed -> not a partition even if balanced
    cert = CoverageCertificate(unit="tokens", total=5, owned=5, totality_claimed=False)
    assert cert.is_partition() is False
    assert cert.is_clean() is False
    assert cert.assertion_state is CoverageAssertionState.NOT_ASSERTED


def test_anonymous_totality_claim_is_demoted_not_clean() -> None:
    """Anonymous zeros with totality_claimed=True cannot stay a clean claim."""
    cert = CoverageCertificate(total=0, owned=0, totality_claimed=True,
    )
    assert cert.assertion_state is CoverageAssertionState.NOT_ASSERTED
    assert cert.totality_claimed is False
    assert cert.is_clean() is False
    assert cert.is_partition() is False


def test_asserted_complete_rejects_empty_universe_identity() -> None:
    with pytest.raises(ValueError, match="universe_identity"):
        CoverageCertificate(
            assertion_state=CoverageAssertionState.ASSERTED_COMPLETE,
            totality_claimed=True,
            universe_identity="",
            universe_enumeration_root="sha256:dead",
        )


def test_asserted_complete_rejects_missing_enumeration_root() -> None:
    with pytest.raises(ValueError, match="universe_enumeration_root"):
        CoverageCertificate(
            assertion_state=CoverageAssertionState.ASSERTED_COMPLETE,
            totality_claimed=True,
            universe_identity="sha256:identity",
            universe_enumeration_root="",
        )


def test_asserted_complete_rejects_non_complete_receipt() -> None:
    declaration = declare_universe(
        subject_id="test.blocked",
        input_root=leaf_hash("lawvm.test.input", {"k": "blocked"}),
        population_kind="source_units",
        enumeration_policy=EnumerationPolicy.INDEPENDENT_SCAN,
        enumerator_implementation="tests.test_stage_result",
        item_id_root="lawvm.test.source_unit.v1",
    )
    blocked_receipt = enumerate_universe(
        declaration,
        discovered_members=("unit-a",),
        termination_status=EnumerationTermination.BLOCKED,
    )
    with pytest.raises(ValueError, match="COMPLETE"):
        asserted_complete_coverage(
            receipt=blocked_receipt,
            unit="source_units",
            total=1,
            owned=1,
        )


def test_coverage_certificate_rejects_negative() -> None:
    with pytest.raises(ValueError):
        CoverageCertificate(total=-1)


def test_coverage_certificate_rejects_untyped_unit() -> None:
    with pytest.raises(TypeError, match="unit.*string"):
        CoverageCertificate(unit=cast(Any, 1), totality_claimed=True,
    )


# ---------------------------------------------------------------------------
# EvidenceBundle — composes typed witnesses.
# ---------------------------------------------------------------------------


def test_evidence_bundle_accepts_witness_types() -> None:
    witness = SourceWitness(source_role="oracle")
    digest = DigestWitness(digest_algorithm="sha256", digest="abc")
    bundle = EvidenceBundle(witnesses=(witness, digest))
    assert bundle.is_empty() is False
    assert len(bundle.witnesses) == 2


def test_evidence_bundle_rejects_non_witness() -> None:
    with pytest.raises(ValueError):
        EvidenceBundle(witnesses=("not a witness",))  # ty: ignore[invalid-argument-type]


# ---------------------------------------------------------------------------
# StageResult — full construction + validation.
# ---------------------------------------------------------------------------


def _finding() -> Finding:
    return Finding(
        kind="ELAB.SOURCE_PATHOLOGY",
        role="observation",
        stage="test",
        detail={"k": 1},
        blocking=False,
    )


def test_stage_result_full_construction() -> None:
    residual = Residual(kind="typed_residual", reason="explicit residue", blocking=False)
    cert = CoverageCertificate(unit="spans", total=3, owned=2, residual=1, totality_claimed=True,
    )
    result = StageResult(
        value=("a", "b"),
        evidence=EvidenceBundle(witnesses=(SourceWitness(source_role="oracle"),)),
        residuals=(residual,),
        findings=(_finding(),),
        coverage=cert,
    )
    assert result.value == ("a", "b")
    assert result.residuals == (residual,)
    assert result.has_blocking_residual() is False  # the only residual is non-blocking
    assert result.coverage.is_partition() is True


def test_stage_result_blocking_residual_flag() -> None:
    blocking = Residual(kind="unowned_violation", reason="unaccounted signal")
    result = StageResult(value=None, residuals=(blocking,))
    assert result.has_blocking_residual() is True


def test_stage_result_rejects_wrong_member_types() -> None:
    with pytest.raises(ValueError):
        StageResult(value=1, residuals=("nope",))  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        StageResult(value=1, findings=("nope",))  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        StageResult(value=1, evidence="nope")  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        StageResult(value=1, coverage="nope")  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        StageResult(value=1, authority="nope")  # ty: ignore[invalid-argument-type]


# ---------------------------------------------------------------------------
# PartitionResult — composes FilterResult, adds residuals/findings/coverage.
# ---------------------------------------------------------------------------


def test_partition_result_relationship_to_filter_result() -> None:
    fr: FilterResult[int] = FilterResult(
        accepted_items=(1, 2),
        rejected_items=(RejectedItem(item=3, reason="out of scope"),),
    )
    part = PartitionResult(filter_result=fr)
    # the accepted/rejected accessors delegate to the wrapped FilterResult
    assert part.accepted() == (1, 2)
    assert len(part.rejected()) == 1
    assert part.rejected()[0].item == 3
    # composition, not aliasing
    assert isinstance(part.filter_result, FilterResult)
    assert not isinstance(part, FilterResult)


def test_partition_result_empty_defaults() -> None:
    part: PartitionResult[int] = PartitionResult()
    assert part.accepted() == ()
    assert part.rejected() == ()
    assert part.residuals == ()
    assert part.findings == ()
    assert part.coverage is NOT_ASSERTED_COVERAGE
    assert part.coverage.is_clean() is False
    assert part.has_blocking_residual() is False


def test_partition_result_carries_residuals_and_coverage() -> None:
    residual = Residual(kind="out_of_scope", reason="filtered candidate")
    cert = CoverageCertificate(unit="candidates", total=5, owned=4, residual=1, totality_claimed=True,
    )
    part = PartitionResult(
        filter_result=FilterResult(accepted_items=(1,)),
        residuals=(residual,),
        findings=(_finding(),),
        coverage=cert,
    )
    assert part.has_blocking_residual() is True
    assert part.coverage.is_partition() is True
    assert len(part.findings) == 1


def test_partition_result_rejects_wrong_member_types() -> None:
    with pytest.raises(ValueError):
        PartitionResult(filter_result="nope")  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        PartitionResult(residuals=("nope",))  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        PartitionResult(findings=("nope",))  # ty: ignore[invalid-argument-type]
    with pytest.raises(ValueError):
        PartitionResult(coverage="nope")  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ("carrier", "method"),
    [
        (StageResult(value=0), "has_blocking_residual"),
        (PartitionResult(), "accepted"),
        (PartitionResult(), "has_blocking_residual"),
    ],
)
def test_stage_carrier_methods_cannot_be_shadowed_per_instance(
    carrier: object, method: str
) -> None:
    # A slotted frozen carrier has no instance __dict__, so object.__setattr__
    # cannot plant a per-instance override of a derived-value method.
    with pytest.raises(AttributeError):
        object.__setattr__(carrier, method, lambda: True)
