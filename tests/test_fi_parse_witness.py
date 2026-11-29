"""Tests for parse witness coverage and rule catalog (rule_registry)."""
from typing import Any, cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.parse_witness import (
    ParseWitness,
    ResolutionWitness,
    parse_witness_from_dict,
    parse_witness_to_dict,
)
from lawvm.finland.johtolause.rule_registry import FINLAND_RULE_REGISTRY

class TestParseWitnessCoverage:
    """Verify that all parsed ops get witnesses across the curated corpus."""

    def test_100_percent_witness_coverage(self):
        from lawvm.finland.johtolause.api import parse_to_ops as parse
        from lawvm.finland.johtolause.lexer import tokenize
        from lawvm.finland.johtolause.scan import apply_annotations
        from tests.fixtures.fi_curated_cases import CURATED_CASES

        missing = []
        total = 0
        for case in CURATED_CASES:
            tokens = tokenize(cast(str, case["text"]))
            filtered = apply_annotations(tokens)
            ops = parse(filtered)
            for i, op in enumerate(ops):
                total += 1
                if op.witness is None:
                    missing.append(f"[{case['name']}] op {i}: {op.code()}")

        assert not missing, (
            f"{len(missing)}/{total} ops missing witness:\n" + "\n".join(missing[:20])
        )

    def test_witnesses_have_valid_source_spans(self):
        from lawvm.finland.johtolause.api import parse_to_ops as parse
        from lawvm.finland.johtolause.lexer import tokenize
        from lawvm.finland.johtolause.scan import apply_annotations
        from tests.fixtures.fi_curated_cases import CURATED_CASES

        invalid = []
        for case in CURATED_CASES:
            tokens = tokenize(cast(str, case["text"]))
            filtered = apply_annotations(tokens)
            ops = parse(filtered)
            for i, op in enumerate(ops):
                witness = op.witness
                if witness is not None:
                    span = cast(Any, witness).source_span
                    if span:
                        start, end = span
                        if start < 0 or end < start:
                            invalid.append(f"[{case['name']}] op {i}: span=({start},{end})")

        assert not invalid, "Invalid spans:\n" + "\n".join(invalid)

    def test_witnesses_reference_known_rule_ids(self):
        """Every witness rule_id should be in the rule catalog."""
        from lawvm.finland.johtolause.api import parse_to_ops as parse
        from lawvm.finland.johtolause.lexer import tokenize
        from lawvm.finland.johtolause.scan import apply_annotations
        from tests.fixtures.fi_curated_cases import CURATED_CASES

        unknown = set()
        for case in CURATED_CASES:
            tokens = tokenize(cast(str, case["text"]))
            filtered = apply_annotations(tokens)
            for op in parse(filtered):
                witness = op.witness
                if witness is not None:
                    rid = cast(Any, witness).rule_id
                    if rid not in FINLAND_RULE_REGISTRY:
                        unknown.add(rid)

        assert not unknown, f"Unknown rule IDs: {unknown}"


def test_parse_witness_rejects_empty_rule_id() -> None:
    with pytest.raises(ValueError, match="rule_id must be non-empty"):
        ParseWitness(rule_id="")


def test_parse_witness_rejects_invalid_source_span() -> None:
    with pytest.raises(ValueError, match="source_span must be a non-empty half-open token span"):
        ParseWitness(rule_id="fi.section_ref", source_span=(2, 2))


def test_parse_witness_normalizes_span_and_validates_resolution() -> None:
    span = [1, 3]
    witness = ParseWitness(rule_id="fi.section_ref", source_span=cast(Any, span))
    span[1] = 9

    assert witness.source_span == (1, 3)
    with pytest.raises(ValueError, match="resolution must be a ResolutionWitness"):
        ParseWitness(rule_id="fi.section_ref", resolution=cast(Any, object()))


def test_resolution_witness_rejects_empty_rule_id() -> None:
    with pytest.raises(ValueError, match="resolver_rule_id must be non-empty"):
        ResolutionWitness(resolver_rule_id="")


def test_resolution_witness_rejects_invalid_antecedent_span() -> None:
    with pytest.raises(ValueError, match="antecedent_span must be a non-empty half-open token span"):
        ResolutionWitness(resolver_rule_id="resolution.backref", antecedent_span=(-1, 3))


def test_resolution_witness_freezes_context_and_normalizes_span() -> None:
    context = {"is_singular": True}
    span = [2, 5]

    witness = ResolutionWitness(
        resolver_rule_id="resolution.backref",
        antecedent_span=cast(Any, span),
        context=context,
    )
    context["is_singular"] = False
    span[1] = 9

    assert witness.antecedent_span == (2, 5)
    assert isinstance(witness.context, FrozenDict)
    assert witness.context["is_singular"] is True


def test_parse_witness_serialization_round_trip_preserves_resolution() -> None:
    witness = ParseWitness(
        rule_id="fi.section_ref",
        source_span=(3, 8),
        resolution=ResolutionWitness(
            resolver_rule_id="resolution.backref",
            antecedent_span=(1, 3),
            context={"is_singular": True},
        ),
    )

    restored = parse_witness_from_dict(parse_witness_to_dict(witness))

    assert restored == witness


def test_parse_witness_serialization_rejects_dynamic_resolution_shape() -> None:
    with pytest.raises(ValueError, match="resolution must be a mapping"):
        parse_witness_from_dict(
            cast(
                Any,
                {"rule_id": "fi.section_ref", "resolution": "untyped-fallback"},
            )
        )


@pytest.mark.parametrize(
    ("payload", "message"),
    (
        (
            {"rule_id": 17},
            "ParseWitness.rule_id must be a string",
        ),
        (
            {
                "rule_id": "fi.section_ref",
                "resolution": {"resolver_rule_id": 17},
            },
            "ResolutionWitness.resolver_rule_id must be a string",
        ),
    ),
)
def test_parse_witness_serialization_rejects_untyped_rule_ids(
    payload: dict[str, object], message: str
) -> None:
    with pytest.raises(TypeError, match=message):
        parse_witness_from_dict(cast(Any, payload))
