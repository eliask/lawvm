"""Contract tests for the jurisdiction-agnostic ``Disposition`` substrate.

The three-state fidelity-claim contract (:mod:`lawvm.core.source_document.disposition`): the
closed union, the ``meet`` settledness lattice (totality + ordering), the census key, and the
declared ``equivalence_id`` constructor vocabulary. Substrate-pure — imports stdlib only.
"""
from __future__ import annotations

import pytest

from lawvm.core.source_document.disposition import (
    Corroborated,
    ReferenceExact,
    Unresolved,
    UnresolvedReason,
    census_key,
    compose_equivalence,
    meet,
    prose_inert_equivalence,
    reference_equivalent_under_parser,
)


def _exact() -> ReferenceExact:
    return ReferenceExact(reference_id="fi/2020/1/§3", equivalence_id="eq:x")


def _corrob() -> Corroborated:
    return Corroborated(
        evidence_pattern="independent_pixel_pair",
        equivalence_id="eq:x",
        risk_upper_bound=0.02,
        calibration_stratum="stratum:a",
    )


def _unres(reason: UnresolvedReason = UnresolvedReason.CONTENT_DIFFERENCE) -> Unresolved:
    return Unresolved(reason=reason)


# --------------------------------------------------------------------------- #
# Frozen value semantics.                                                      #
# --------------------------------------------------------------------------- #


class TestValueTypes:
    def test_dispositions_are_frozen(self) -> None:
        from dataclasses import FrozenInstanceError

        field_name = "reference_id"  # dynamic → not a static write to a frozen field
        with pytest.raises(FrozenInstanceError):
            setattr(_exact(), field_name, "mutated")

    def test_equality_is_by_value(self) -> None:
        assert _exact() == _exact()
        assert _corrob() == _corrob()
        assert _unres() == _unres()
        assert _unres(UnresolvedReason.WITNESS_DISAGREEMENT) != _unres(
            UnresolvedReason.CONTENT_DIFFERENCE
        )

    def test_unresolved_defaults(self) -> None:
        u = Unresolved(reason=UnresolvedReason.HUMAN_REQUIRED)
        assert u.alternatives == ()
        assert u.required_action is None

    def test_unresolved_reason_is_closed(self) -> None:
        assert {r.value for r in UnresolvedReason} == {
            "witness_disagreement",
            "source_ambiguous",
            "source_semantic_split",
            "content_difference",
            "census_incomplete",
            "out_of_calibration_domain",
            "calibration_insufficient",
            "independent_path_unavailable",
            "independent_apply_disagreement",
            "equivalence_masking_risk",
            "position_unverified",
            "empty_no_claim",
            "ownership_conflict",
            "within_source_contradiction",
            "human_required",
        }


class TestCorroboratedRequiresCalibration:
    """The mission forbids an uncalibrated ``Corroborated`` — the type enforces it."""

    def test_risk_none_is_a_type_error(self) -> None:
        with pytest.raises(TypeError):
            Corroborated(evidence_pattern="p", equivalence_id="eq:x")  # ty: ignore[missing-argument]

    def test_risk_must_be_a_probability(self) -> None:
        for bad in (-0.1, 1.1, float("nan")):
            with pytest.raises(ValueError):
                Corroborated(
                    evidence_pattern="p",
                    equivalence_id="eq:x",
                    risk_upper_bound=bad,
                    calibration_stratum="s",
                )

    def test_stratum_must_be_non_empty(self) -> None:
        with pytest.raises(ValueError):
            Corroborated(
                evidence_pattern="p",
                equivalence_id="eq:x",
                risk_upper_bound=0.01,
                calibration_stratum="",
            )

    def test_calibrated_is_accepted(self) -> None:
        c = Corroborated(
            evidence_pattern="p",
            equivalence_id="eq:x",
            risk_upper_bound=0.0,
            calibration_stratum="s",
        )
        assert c.risk_upper_bound == 0.0


# --------------------------------------------------------------------------- #
# meet — the settledness lattice (Unresolved < Corroborated < ReferenceExact). #
# --------------------------------------------------------------------------- #


class TestMeet:
    def test_singleton_is_identity(self) -> None:
        assert meet([_exact()]) == _exact()
        assert meet([_corrob()]) == _corrob()
        assert meet([_unres()]) == _unres()

    def test_returns_the_weakest(self) -> None:
        # ReferenceExact is strongest; Unresolved is weakest.
        assert meet([_exact(), _exact()]) == _exact()
        assert meet([_corrob(), _exact()]) == _corrob()
        assert meet([_exact(), _corrob()]) == _corrob()
        assert meet([_unres(), _corrob(), _exact()]) == _unres()

    def test_ordering_is_total_across_all_pairs(self) -> None:
        strongest_to_weakest = [_exact(), _corrob(), _unres()]
        for i, strong in enumerate(strongest_to_weakest):
            for weak in strongest_to_weakest[i:]:
                # meet(strong, weak) is the weaker (later-in-list) of the two.
                assert meet([strong, weak]) == weak
                assert meet([weak, strong]) == weak

    def test_order_independent_across_ranks(self) -> None:
        import itertools

        items = [_exact(), _corrob(), _unres()]
        results = {meet(list(p)) for p in itertools.permutations(items)}
        assert results == {_unres()}  # the weakest, regardless of order

    def test_tie_is_deterministic_first_wins(self) -> None:
        a = _unres(UnresolvedReason.CONTENT_DIFFERENCE)
        b = _unres(UnresolvedReason.WITNESS_DISAGREEMENT)
        assert meet([a, b]) == a
        assert meet([b, a]) == b

    def test_empty_raises(self) -> None:
        with pytest.raises(ValueError):
            meet([])

    def test_is_total_over_generators(self) -> None:
        assert meet(d for d in (_exact(), _unres())) == _unres()


# --------------------------------------------------------------------------- #
# census_key — grouping equivalent dispositions.                               #
# --------------------------------------------------------------------------- #


class TestCensusKey:
    def test_keys(self) -> None:
        assert census_key(_exact()) == "reference_exact"
        assert census_key(_corrob()) == "corroborated"
        assert census_key(_unres(UnresolvedReason.CONTENT_DIFFERENCE)) == (
            "unresolved:content_difference"
        )
        assert census_key(_unres(UnresolvedReason.SOURCE_SEMANTIC_SPLIT)) == (
            "unresolved:source_semantic_split"
        )

    def test_key_is_independent_of_payload_fields(self) -> None:
        a = ReferenceExact(reference_id="a", equivalence_id="eq:1")
        b = ReferenceExact(reference_id="b", equivalence_id="eq:2")
        assert census_key(a) == census_key(b) == "reference_exact"


# --------------------------------------------------------------------------- #
# equivalence_id constructors — the declared vocabulary.                       #
# --------------------------------------------------------------------------- #


class TestEquivalenceIds:
    def test_prose_inert(self) -> None:
        assert prose_inert_equivalence("abc123") == "prose_inert:abc123"

    def test_reference_equivalent_under_parser(self) -> None:
        assert reference_equivalent_under_parser("p.q._parse") == (
            "reference_equivalent_under_parser:p.q._parse"
        )

    def test_compose_preserves_order(self) -> None:
        composed = compose_equivalence(
            reference_equivalent_under_parser("PID"),
            prose_inert_equivalence("FP"),
        )
        assert composed == "reference_equivalent_under_parser:PID+prose_inert:FP"

    def test_compose_single(self) -> None:
        assert compose_equivalence("only") == "only"

    def test_independent_operation_equality(self) -> None:
        # Review B1a: the two-independent-paths equivalence is named by the OPERATION-TUPLE
        # equality basis, NOT by a sentinel dual-apply "state proof".
        from lawvm.core.source_document.disposition import (
            independent_operation_equality_equivalence,
        )

        assert (
            independent_operation_equality_equivalence("fp16")
            == "independent_operation_equality:fp16"
        )
        # It is a DISTINCT relation from the shared-parser caveat (not the same prefix).
        assert not independent_operation_equality_equivalence("fp16").startswith(
            "reference_equivalent_under_parser"
        )
        # It does NOT claim to be a sentinel-state proof (the demoted, vacuous framing).
        assert "dual_apply" not in independent_operation_equality_equivalence("fp16")
