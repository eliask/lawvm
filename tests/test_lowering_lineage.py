"""Contract tests for the typed lineage-disjointness independence predicate (Sol §4.2).

:mod:`lawvm.core.lowering_lineage` is the jurisdiction-general PROOF that two lowering paths are
independent — a typed refusal when their declared engine-lineage component-class sets intersect,
replacing the old ``lowering_id`` string inequality. These tests pin the predicate, the fail-closed
refusal naming the shared class, and the serialization round-trip (the type is exported over the
wire in task #21, so it must round-trip stably and NEVER launder a dependent record into a passing
verdict).
"""
import pytest

from lawvm.core.lowering_lineage import (
    IndependenceFailureReason,
    LineageComponent,
    LineageComponentKind,
    LineageDependent,
    LineageIndependent,
    LoweringLineage,
    lineage_independent,
)

def _lineage(label: str, acquisition: str, lowering: str) -> LoweringLineage:
    return LoweringLineage(
        path_label=label,
        components=frozenset(
            {
                LineageComponent(LineageComponentKind.ACQUISITION_ENGINE, acquisition),
                LineageComponent(LineageComponentKind.LOWERING_ENGINE, lowering),
            }
        ),
    )


class TestPredicate:
    def test_disjoint_lineages_are_independent(self) -> None:
        src = _lineage("src", "engine:a", "lowerer:x")
        ref = _lineage("ref", "engine:b", "lowerer:y")
        verdict = lineage_independent(src, ref)
        assert isinstance(verdict, LineageIndependent)
        assert verdict.source_component_tokens == src.component_tokens()
        assert verdict.reference_component_tokens == ref.component_tokens()

    def test_shared_lowering_component_is_dependent_naming_the_class(self) -> None:
        src = _lineage("src", "engine:a", "lowerer:shared")
        ref = _lineage("ref", "engine:b", "lowerer:shared")
        verdict = lineage_independent(src, ref)
        assert isinstance(verdict, LineageDependent)
        assert verdict.reason is IndependenceFailureReason.SHARED_LINEAGE_COMPONENT
        assert verdict.shared_components == ("lowering_engine=lowerer:shared",)

    def test_shared_acquisition_component_is_dependent(self) -> None:
        src = _lineage("src", "engine:shared", "lowerer:x")
        ref = _lineage("ref", "engine:shared", "lowerer:y")
        verdict = lineage_independent(src, ref)
        assert isinstance(verdict, LineageDependent)
        assert verdict.shared_components == ("acquisition_engine=engine:shared",)

    def test_string_difference_alone_does_not_confer_independence(self) -> None:
        # THE bug being fixed: two lineages with DIFFERENT labels (the analogue of two different
        # lowering_id strings) but the SAME single shared component are NOT independent.
        src = _lineage("path_alpha", "engine:same", "lowerer:same")
        ref = _lineage("path_beta", "engine:same", "lowerer:same")
        assert src.path_label != ref.path_label
        assert isinstance(lineage_independent(src, ref), LineageDependent)

    def test_predicate_is_symmetric(self) -> None:
        src = _lineage("src", "engine:a", "lowerer:shared")
        ref = _lineage("ref", "engine:b", "lowerer:shared")
        a = lineage_independent(src, ref)
        b = lineage_independent(ref, src)
        assert isinstance(a, LineageDependent) and isinstance(b, LineageDependent)
        assert a.shared_components == b.shared_components


class TestConstruction:
    def test_empty_class_id_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            LineageComponent(LineageComponentKind.LOWERING_ENGINE, "")

    def test_empty_lineage_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            LoweringLineage(path_label="x", components=frozenset())

    def test_empty_label_is_rejected(self) -> None:
        with pytest.raises(ValueError):
            LoweringLineage(
                path_label="",
                components=frozenset(
                    {LineageComponent(LineageComponentKind.LOWERING_ENGINE, "lowerer:x")}
                ),
            )

    def test_lineage_id_is_stable_and_order_independent(self) -> None:
        a = _lineage("src", "engine:a", "lowerer:x")
        # Same components, constructed in a different set order → identical content address.
        b = LoweringLineage(
            path_label="src",
            components=frozenset(
                {
                    LineageComponent(LineageComponentKind.LOWERING_ENGINE, "lowerer:x"),
                    LineageComponent(LineageComponentKind.ACQUISITION_ENGINE, "engine:a"),
                }
            ),
        )
        assert a.lineage_id() == b.lineage_id()


class TestSerializationRoundTrip:
    def test_lineage_round_trips_through_its_record(self) -> None:
        src = _lineage("src", "engine:a", "lowerer:x")
        restored = LoweringLineage.from_record(src.to_record())
        assert restored.component_tokens() == src.component_tokens()
        assert restored.path_label == src.path_label
        assert restored.lineage_id() == src.lineage_id()

    def test_independent_verdict_round_trips(self) -> None:
        src = _lineage("src", "engine:a", "lowerer:x")
        ref = _lineage("ref", "engine:b", "lowerer:y")
        verdict = lineage_independent(src, ref)
        assert isinstance(verdict, LineageIndependent)
        restored = LineageIndependent.from_record(verdict.to_record())
        assert restored == verdict

    def test_dependent_record_can_never_round_trip_into_a_passing_verdict(self) -> None:
        src = _lineage("src", "engine:a", "lowerer:shared")
        ref = _lineage("ref", "engine:b", "lowerer:shared")
        dependent = lineage_independent(src, ref)
        assert isinstance(dependent, LineageDependent)
        # A dependent record must be REFUSED by the passing-verdict reconstructor.
        with pytest.raises(ValueError):
            LineageIndependent.from_record(dependent.to_record())

    def test_overlapping_or_empty_independent_records_are_refused(self) -> None:
        source = LoweringLineage(
            path_label="source",
            components=frozenset(
                {LineageComponent(LineageComponentKind.LOWERING_ENGINE, "engine:a")}
            ),
        )
        other = LoweringLineage(
            path_label="reference",
            components=frozenset(
                {LineageComponent(LineageComponentKind.LOWERING_ENGINE, "engine:b")}
            ),
        )
        overlap = {
            "verdict": "independent",
            "source_components": ["lowering_engine=engine:a"],
            "reference_components": ["lowering_engine=engine:a"],
        }
        empty = {
            "verdict": "independent",
            "source_components": [],
            "reference_components": [],
        }

        assert isinstance(lineage_independent(source, source), LineageDependent)
        with pytest.raises(ValueError, match="would not certify"):
            LineageIndependent.from_record(overlap)
        with pytest.raises(ValueError, match="empty component set"):
            LineageIndependent.from_record(empty)
        disjoint = lineage_independent(source, other)
        assert isinstance(disjoint, LineageIndependent)
        assert LineageIndependent.from_record(disjoint.to_record()) == disjoint

    def test_malformed_record_is_refused(self) -> None:
        with pytest.raises(ValueError, match="malformed lineage component token"):
            LoweringLineage.from_record({"path_label": "x", "components": ["no-equals-sign"]})
        with pytest.raises(ValueError, match="malformed lineage component token"):
            LoweringLineage.from_record({"path_label": "x", "components": ["not-a-component"]})

    def test_independent_record_rejects_unparsed_component_tokens(self) -> None:
        with pytest.raises(ValueError, match="malformed lineage component token"):
            LineageIndependent.from_record(
                {
                    "verdict": "independent",
                    "source_components": [1],
                    "reference_components": [2],
                }
            )
        with pytest.raises(ValueError, match="malformed lineage component token"):
            LineageIndependent.from_record(
                {
                    "verdict": "independent",
                    "source_components": ["not-a-component"],
                    "reference_components": ["also-not-a-component"],
                }
            )
        with pytest.raises(ValueError):
            LineageIndependent.from_record(
                {
                    "verdict": "independent",
                    "source_components": ["not-a-kind=engine:a"],
                    "reference_components": ["lowering_engine=lowerer:y"],
                }
            )
        with pytest.raises(ValueError):
            LoweringLineage.from_record(
                {"path_label": "x", "components": ["not-a-kind=engine:a"]}
            )
