"""The shared parse-rule registry and its closure checks (``lawvm.core.rule_registry``)."""

from pathlib import Path
from typing import cast

import pytest

from lawvm.core.frozen_values import FrozenDict
from lawvm.core.rule_registry import (
    ParseRule,
    RuleExample,
    RuleRegistry,
    literal_rule_ids,
    unregistered_rule_ids,
)


def _rule(rule_id: str, *examples: RuleExample) -> ParseRule:
    return ParseRule(rule_id=rule_id, description="d", node_kind="K", examples=examples, category="c")


def _registry(*rule_ids: str) -> RuleRegistry:
    reg = RuleRegistry()
    for rule_id in rule_ids:
        reg.register(_rule(rule_id))
    return reg


def test_duplicate_rule_id_is_rejected() -> None:
    reg = _registry("x.a")
    with pytest.raises(ValueError, match="Duplicate"):
        reg.register(_rule("x.a"))


def test_assign_registers_sets_every_tier() -> None:
    reg = _registry("x.a", "x.b")
    reg.assign_registers({"x.a": "canonical", "x.b": "archaic"})
    assert [r.register for r in reg.all_rules()] == ["canonical", "archaic"]


def test_assign_registers_rejects_missing_and_stale_tiers() -> None:
    with pytest.raises(ValueError, match="no register tier"):
        _registry("x.a", "x.b").assign_registers({"x.a": "canonical"})
    with pytest.raises(ValueError, match="unregistered"):
        _registry("x.a").assign_registers({"x.a": "canonical", "x.gone": "accepted"})


def test_example_fields_are_read_only_copies() -> None:
    original = {"kind": "SECTION"}
    ex = RuleExample.from_fields(input_text="t", expected_node_kind="K", expected_fields=original)
    original["kind"] = "PARAGRAPH"
    fields = ex.expected_fields
    fields["kind"] = "CHAPTER"
    assert ex.expected_fields == {"kind": "SECTION"}
    reg = RuleRegistry()
    reg.register(_rule("x.a", ex))
    assert reg.example_corpus() == [(reg.get("x.a"), ex)]


def test_private_example_storage_rejects_a_mutable_mapping() -> None:
    with pytest.raises(TypeError, match="frozen expected fields"):
        RuleExample(
            input_text="t", expected_node_kind="K",
            _expected_fields=cast(FrozenDict[str], {"kind": "SECTION"}),
        )


def test_unregistered_rule_ids_names_only_the_missing() -> None:
    reg = _registry("x.a", "x.b")
    assert unregistered_rule_ids(reg, ["x.b", "x.zz", "x.a", "x.zz", "x.c"]) == ("x.c", "x.zz")
    assert unregistered_rule_ids(reg, []) == ()


def test_literal_rule_ids_collects_kernel_and_keyword_emission_sites(tmp_path: Path) -> None:
    src = tmp_path / "grammar.py"
    src.write_text(
        "from lawvm.core import recognizer as k\n"
        "A = k.rule('x.attr_rule', P)\n"
        "B = rule(\"x.rule\", P)\n"
        "C = ordered('x.precedence', A, B)\n"
        "D = ParseWitness(rule_id='x.keyword')\n"
        "G = Finding(rule_id='x.finding_not_a_rule')\n"
        "E = rule(rule_id_var, P)\n"
        "F = other('x.not_an_emitter')\n",
        encoding="utf-8",
    )
    assert literal_rule_ids([src]) == {"x.attr_rule", "x.rule", "x.precedence", "x.keyword"}
