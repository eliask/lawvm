"""Tests for ``core.coverage_totality`` (``COVERAGE.UNIT_UNCLASSIFIED``).

Stream D — coverage totality. Every source unit the frontend extracted must be
owned-or-classified: claimed by an op (covered), classified as a typed gap by the
injected disposition, or recorded as a rejected claim. The audit surfaces a unit
that is NEITHER covered nor classified (a silent drop).

Synthetic regression covers:

* a fully-covered unit set → no finding;
* an unclassified source unit (classifier returns ``None``, no claim) → exactly
  one ``COVERAGE.UNIT_UNCLASSIFIED`` carrying the audited fields;
* a classified gap for each disposition → no finding (owned);
* a rejected claim → carried through verbatim into the report;
* an untouched target asserted-untouched → no finding;
* deterministic ordering over multiple unclassified units;
* empty input → empty output;
* the partition is total: ``covered ∪ classified ∪ unclassified == input``.

Audit-plane-only contract: the function emits observations, never raises on
shape-valid input, never mutates carriers, never fabricates a claim or
disposition. ``Observation.kind`` is the registered FindingSpec code (registry
anti-drift checks in ``tests/test_finding_registry.py`` cover the wire binding).
"""

from typing import Any, Optional, cast

import pytest

from lawvm.core.coverage import (
    COVERAGE_STRING_SEQUENCE_RULE_ID,
    CoverageClaim,
    CoverageDisposition,
    CoverageGap,
    CoverageIgnoredUnit,
    CoverageRejectedClaim,
    CoverageReport,
    CoverageUnit,
)
from lawvm.core.coverage_totality import (
    COVERAGE_CLAIM_UNMATCHED,
    COVERAGE_UNIT_UNCLASSIFIED,
    assert_coverage_totality,
    default_gap_classifier,
    target_touch_partition,
)
from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.semantic_types import StructuralAction

_ADDR = LegalAddress(path=(("section", "1"),))

def _unit(unit_id: str, *, kind: str = "section", label: str = "1", tags=frozenset()) -> CoverageUnit:
    return CoverageUnit(
        unit_id=unit_id,
        kind=kind,
        observed_label=label,
        parent_label=None,
        payload_ref=None,
        tags=tags,
    )


def _claim(*unit_ids: str) -> CoverageClaim:
    return CoverageClaim(
        claim_kind="explicit",
        target=_ADDR,
        covered_unit_ids=frozenset(unit_ids),
        evidence=(),
    )


def _op(op_id: str = "o1") -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_ADDR,
    )


def _reject_none(_unit: CoverageUnit) -> Optional[CoverageDisposition]:
    """A strict classifier that refuses to place any unit (always unclassified)."""
    return None


def test_coverage_unit_rejects_untyped_identity_labels_and_tags() -> None:
    with pytest.raises(TypeError, match="unit_id"):
        CoverageUnit(
            unit_id=cast(Any, 42),
            kind="section",
            observed_label="1",
            parent_label=None,
            payload_ref=None,
        )
    with pytest.raises(TypeError, match="observed_label"):
        CoverageUnit(
            unit_id="section_1",
            kind="section",
            observed_label=cast(Any, 1),
            parent_label=None,
            payload_ref=None,
        )
    with pytest.raises(TypeError, match="tags"):
        CoverageUnit(
            unit_id="section_1",
            kind="section",
            observed_label="1",
            parent_label=None,
            payload_ref=None,
            tags=cast(Any, "nonoperative"),
        )
    with pytest.raises(ValueError, match="kind"):
        CoverageUnit(
            unit_id="section_1",
            kind=" ",
            observed_label="1",
            parent_label=None,
            payload_ref=None,
        )


def test_coverage_claim_rejects_string_as_id_or_evidence_sequence() -> None:
    """A scalar string must not be reinterpreted as character-level evidence."""
    with pytest.raises(TypeError, match="covered_unit_ids.*not a string"):
        CoverageClaim(
            claim_kind="explicit",
            target=_ADDR,
            covered_unit_ids=cast(Any, "section_1"),
        )

    with pytest.raises(TypeError, match="CoverageClaim.evidence.*not a string"):
        CoverageClaim(
            claim_kind="explicit",
            target=_ADDR,
            covered_unit_ids=frozenset({"section_1"}),
            evidence=cast(Any, "manual"),
        )


def test_coverage_carriers_reject_blank_witness_values() -> None:
    with pytest.raises(ValueError, match=COVERAGE_STRING_SEQUENCE_RULE_ID):
        CoverageClaim(
            claim_kind="explicit",
            target=_ADDR,
            covered_unit_ids=frozenset({"section_1"}),
            evidence=(" \t",),
        )

    with pytest.raises(ValueError, match=COVERAGE_STRING_SEQUENCE_RULE_ID):
        CoverageClaim(
            claim_kind="explicit",
            target=_ADDR,
            covered_unit_ids=frozenset({" \n"}),
        )

    unit = _unit("section_1")
    with pytest.raises(ValueError, match=COVERAGE_STRING_SEQUENCE_RULE_ID):
        CoverageGap(
            unit=unit,
            disposition="ambiguous_uncovered",
            suggested_target=None,
            evidence=("  ",),
        )
    with pytest.raises(ValueError, match=COVERAGE_STRING_SEQUENCE_RULE_ID):
        CoverageIgnoredUnit(unit_kind=" 	", reason="source shape")
    with pytest.raises(ValueError, match=COVERAGE_STRING_SEQUENCE_RULE_ID):
        CoverageIgnoredUnit(unit_kind="section", reason=" \n")
    with pytest.raises(ValueError, match=COVERAGE_STRING_SEQUENCE_RULE_ID):
        CoverageRejectedClaim(reason=" \t", target=_ADDR)


def test_coverage_carriers_reject_positional_semantics() -> None:
    unit = _unit("section_1")
    claim = _claim("section_1")
    gap = CoverageGap(
        unit=unit,
        disposition="ambiguous_uncovered",
        suggested_target=None,
    )
    ignored = CoverageIgnoredUnit(unit_kind="section", reason="context")
    rejected = CoverageRejectedClaim(reason="unsupported", target=cast(Any, _op()))
    report = CoverageReport(
        units=(unit,),
        claims=(claim,),
        gaps=(gap,),
        ignored_units=(ignored,),
        rejected_claims=(rejected,),
    )

    for carrier in (
        CoverageUnit,
        CoverageClaim,
        CoverageGap,
        CoverageIgnoredUnit,
        CoverageRejectedClaim,
        CoverageReport,
    ):
        assert not hasattr(carrier, "__match_args__")
    for value in (unit, claim, gap, ignored, rejected, report):
        assert not hasattr(value, "__dict__")

    with pytest.raises(TypeError):
        cast(Any, CoverageUnit)("section_1", "section", "1", None, None)


def test_coverage_gap_and_rejected_claim_reject_string_evidence() -> None:
    """All coverage evidence carriers share the same sequence contract."""
    unit = _unit("section_1")
    with pytest.raises(TypeError, match="CoverageGap.evidence.*not a string"):
        CoverageGap(
            unit=unit,
            disposition="ambiguous_uncovered",
            suggested_target=None,
            evidence=cast(Any, "manual"),
        )

    with pytest.raises(TypeError, match="CoverageRejectedClaim.evidence.*not a string"):
        CoverageRejectedClaim(
            reason="unsupported",
            target=_ADDR,
            evidence=cast(Any, "manual"),
        )


def test_coverage_report_rejects_dangling_or_mismatched_gap_units() -> None:
    observed = _unit("section_1", label="1")
    dangling = _unit("section_2", label="2")
    with pytest.raises(ValueError, match="present in report.units"):
        CoverageReport(
            units=(observed,),
            claims=(),
            gaps=(
                CoverageGap(
                    unit=dangling,
                    disposition="ambiguous_uncovered",
                    suggested_target=None,
                ),
            ),
        )

    mismatched = _unit("section_1", label="different")
    with pytest.raises(ValueError, match="match the observed unit record"):
        CoverageReport(
            units=(observed,),
            claims=(),
            gaps=(
                CoverageGap(
                    unit=mismatched,
                    disposition="ambiguous_uncovered",
                    suggested_target=None,
                ),
            ),
        )


def test_coverage_report_rejects_duplicate_unit_ids() -> None:
    """Duplicate source identities must not be collapsed by the gap index."""
    first = _unit("section_1", label="1")
    duplicate = _unit("section_1", label="different")

    with pytest.raises(ValueError, match="unique unit_id values"):
        CoverageReport(
            units=(first, duplicate),
            claims=(),
            gaps=(),
        )


def test_coverage_report_rejects_identical_duplicate_gap_rows() -> None:
    """One residual row must not be emitted twice verbatim."""
    unit = _unit("section_1")
    gap = CoverageGap(
        unit=unit,
        disposition="ambiguous_uncovered",
        suggested_target=None,
    )

    with pytest.raises(ValueError, match="identical duplicate rows"):
        CoverageReport(units=(unit,), claims=(), gaps=(gap, gap))


# --- covered -----------------------------------------------------------------


def test_fully_covered_unit_set_emits_no_finding() -> None:
    unit = _unit("section_6", kind="section", label="6")
    claim = _claim("section_6")
    observations, report = assert_coverage_totality(
        [unit], [_op()], [], [claim], source_statute="fi/1"
    )
    assert observations == ()
    assert report.gaps == ()
    assert report.units == (unit,)
    assert report.claims == (claim,)


def test_leaf_id_does_not_cover_a_different_occurrence() -> None:
    # A 2-part id is one exact unit id. It does not cover another chapter's
    # section merely because the leaf label matches.
    unit = _unit("section_2_17", kind="section", label="17")
    claim = _claim("section_17")
    observations, report = assert_coverage_totality(
        [unit], [], [], [claim], classify=_reject_none
    )
    assert [item.kind for item in observations] == [
        "COVERAGE.CLAIM_UNMATCHED",
        "COVERAGE.UNIT_UNCLASSIFIED",
    ]
    assert report.gaps[0].unit is unit


def test_unmatched_claim_reference_is_a_typed_residual() -> None:
    """A claim must resolve to a source/target unit; its string alone is not ownership."""
    claim = _claim("section_999")
    observations, report = assert_coverage_totality(
        [], [], [], [claim], source_statute="fi/coverage"
    )

    assert len(observations) == 1
    observation = observations[0]
    assert observation.kind == COVERAGE_CLAIM_UNMATCHED
    assert observation.source_statute == "fi/coverage"
    assert observation.detail["covered_unit_id"] == "section_999"
    assert observation.detail["reason"] == (
        "claim_reference_matches_neither_source_nor_target_unit"
    )
    # The original claim is retained; the observation owns the residual rather
    # than silently deleting or rewriting the accepted ledger entry.
    assert report.claims == (claim,)


def test_empty_claim_is_a_typed_residual() -> None:
    claim = _claim()
    observations, report = assert_coverage_totality([], [], [], [claim])

    assert len(observations) == 1
    assert observations[0].kind == COVERAGE_CLAIM_UNMATCHED
    assert observations[0].detail["covered_unit_id"] is None
    assert observations[0].detail["reason"] == "claim_has_no_covered_unit_references"
    assert report.claims == (claim,)


def test_claim_reference_matching_either_universe_is_not_residualized() -> None:
    source = _unit("section_1", label="1")
    target = _unit("section_2", label="2")
    observations, _ = assert_coverage_totality(
        [source], [], [target], [_claim("section_1", "section_2")]
    )

    assert observations == ()


# --- unclassified ------------------------------------------------------------


def test_unclassified_source_unit_emits_one_finding_with_audited_fields() -> None:
    unit = _unit("section_9", kind="section", label="9", tags=frozenset({"weird"}))
    observations, report = assert_coverage_totality(
        [unit], [], [], [], classify=_reject_none, source_statute="fi/2"
    )
    assert len(observations) == 1
    finding = observations[0]
    assert finding.kind == COVERAGE_UNIT_UNCLASSIFIED
    assert finding.source_statute == "fi/2"
    assert finding.detail["unit_id"] == "section_9"
    assert finding.detail["kind"] == "section"
    assert finding.detail["observed_label"] == "9"
    assert finding.detail["parent_label"] is None
    assert finding.detail["tags"] == ("weird",)
    assert finding.detail["reason"] == "source_unit_neither_covered_nor_classified"
    # Still recorded in the report so the partition stays total.
    assert len(report.gaps) == 1
    assert report.gaps[0].disposition == "ambiguous_uncovered"
    assert report.gaps[0].unit is unit


# --- classified gap (each disposition) → owned, no finding -------------------


def test_classified_gap_each_disposition_is_owned_no_finding() -> None:
    dispositions: tuple[CoverageDisposition, ...] = (
        "supplemental_candidate",
        "ignore_nonoperative",
        "covered_by_broad_scope",
        "ambiguous_uncovered",
        "container_overbundle_pathology",
        "duplicate_standalone_and_bundled",
    )
    for disp in dispositions:
        unit = _unit("section_3", label="3")
        observations, report = assert_coverage_totality(
            [unit], [], [], [], classify=lambda _u, d=disp: d
        )
        assert observations == (), f"{disp} should be owned (no finding)"
        assert len(report.gaps) == 1
        assert report.gaps[0].disposition == disp


def test_default_classifier_models_fi_tag_logic() -> None:
    # container-only chapter → covered_by_broad_scope
    chapter = _unit("chapter_2", kind="chapter", label="2", tags=frozenset({"container"}))
    assert default_gap_classifier(chapter) == "covered_by_broad_scope"
    # nonoperative / provenance tag → ignore_nonoperative
    nonop = _unit("section_x", tags=frozenset({"nonoperative"}))
    assert default_gap_classifier(nonop) == "ignore_nonoperative"
    prov = _unit("section_y", tags=frozenset({"provenance"}))
    assert default_gap_classifier(prov) == "ignore_nonoperative"
    # plain operative uncovered → supplemental_candidate
    plain = _unit("section_z")
    assert default_gap_classifier(plain) == "supplemental_candidate"


def test_default_classifier_never_yields_unclassified() -> None:
    # Under the default classifier every uncovered unit is owned (no finding).
    unit = _unit("section_5", label="5")
    observations, _ = assert_coverage_totality([unit], [], [], [])
    assert observations == ()


# --- rejected claims ---------------------------------------------------------


def test_rejected_claim_carried_through_verbatim() -> None:
    rejected = CoverageRejectedClaim(
        reason="missing_target_section",
        target=cast(Any, _op()),
        evidence=("op_id=o1",),
    )
    unit = _unit("section_6", label="6")
    claim = _claim("section_6")
    _, report = assert_coverage_totality(
        [unit], [_op()], [], [claim], rejected_claims=[rejected]
    )
    assert report.rejected_claims == (rejected,)


# --- target symmetry ---------------------------------------------------------


def test_untouched_target_asserted_untouched_no_finding() -> None:
    touched_unit = _unit("section_6", label="6")
    untouched_unit = _unit("section_99", label="99")
    claim = _claim("section_6")
    observations, _ = assert_coverage_totality(
        [touched_unit],
        [],
        [touched_unit, untouched_unit],
        [claim],
    )
    # The untouched target produces NO finding (a base unit no op addresses is a
    # legitimate no-op).
    assert observations == ()
    touched, untouched = target_touch_partition([touched_unit, untouched_unit], [claim])
    assert touched == (touched_unit,)
    assert untouched == (untouched_unit,)


# --- determinism + empty -----------------------------------------------------


def test_deterministic_ordering_over_multiple_unclassified() -> None:
    units = [
        _unit("section_a", label="a"),
        _unit("section_b", label="b"),
        _unit("section_c", label="c"),
    ]
    # 'b' is covered; 'a' and 'c' are unclassified (strict classifier).
    claim = _claim("section_b")
    observations, _ = assert_coverage_totality(
        units, [], [], [claim], classify=_reject_none, source_statute="fi/1"
    )
    assert [o.detail["unit_id"] for o in observations] == ["section_a", "section_c"]
    again, _ = assert_coverage_totality(
        units, [], [], [claim], classify=_reject_none, source_statute="fi/1"
    )
    assert [o.detail for o in observations] == [o.detail for o in again]


def test_empty_input_yields_empty_output() -> None:
    observations, report = assert_coverage_totality([], [], [], [])
    assert observations == ()
    assert report.units == ()
    assert report.claims == ()
    assert report.gaps == ()


# --- partition totality ------------------------------------------------------


def test_partition_is_total_covered_union_classified_union_unclassified() -> None:
    covered = _unit("section_1", label="1")
    classified = _unit("section_2", label="2", tags=frozenset({"nonoperative"}))
    unclassified = _unit("section_3", label="3")
    claim = _claim("section_1")

    def classify(u: CoverageUnit) -> Optional[CoverageDisposition]:
        if "nonoperative" in u.tags:
            return "ignore_nonoperative"
        return None  # section_3 stays unclassified

    units = [covered, classified, unclassified]
    observations, report = assert_coverage_totality(
        units, [], [], [claim], classify=classify
    )
    # Exactly one unclassified finding (section_3).
    assert [o.detail["unit_id"] for o in observations] == ["section_3"]
    # Partition: covered (1) + every gap (classified + unclassified) == input.
    covered_count = len(report.units) - len(report.gaps)
    assert covered_count == 1
    assert covered_count + len(report.gaps) == len(units)
    # The gap set is exactly {classified, unclassified}, in input order.
    assert [g.unit.unit_id for g in report.gaps] == ["section_2", "section_3"]
    assert report.gaps[0].disposition == "ignore_nonoperative"
    assert report.gaps[1].disposition == "ambiguous_uncovered"
