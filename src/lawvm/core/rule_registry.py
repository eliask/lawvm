"""rule_registry — the parse-rule catalog every frontend grammar registers into.

One ``RuleRegistry`` instance per frontend. Each ``ParseRule`` has a stable id,
a description, the output kind it produces, a category, an optional token-shape
notation, a drafting-register tier, and concrete examples. A reader can inspect
a rule family without reading parser control flow.

Closure checks a frontend runs over its own registry:

* emitted ids are registered: ``unregistered_rule_ids(registry, ids)`` over the
  ids the frontend's productions emit, e.g. the literal ids that
  ``literal_rule_ids(paths)`` collects from ``rule()``/``ordered()`` calls and
  ``rule_id=`` keywords of witness constructors;
* every example executes: parametrize over ``registry.example_corpus()`` and run
  each ``input_text`` through the frontend's real parse entry.
"""

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, override
from lawvm.core.frozen_values import FrozenDict

# A static drafting-register tier per rule: metadata only, it does NOT affect
# parsing. A grammar keeps parsing every form (old laws are immutable); the tier
# only recommends the modern canonical subset for new drafting. A form sits
# below ``canonical`` if it is archaic in register, ambiguous or needs a
# precedence rule or discourse resolution, or is a needless variant of a
# canonical form. Frequency is evidence, not the criterion.
#
#   canonical   — the dominant clean forms; recommend these for new drafting.
#   accepted    — rare-but-modern-clear; legitimate, no reason to discourage.
#   discouraged — needlessly-variant / ambiguous / parser-hack / catch-all.
#   archaic     — archaic register; parse forever, never recommend.
Register = Literal["canonical", "accepted", "discouraged", "archaic"]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class RuleExample:
    """One concrete example for a parse rule.

    Attributes:
        input_text:          Source text fragment the rule handles.
        expected_node_kind:  Output kind this produces.
        expected_fields:     Key/value pairs to spot-check on the result (a copy
                             is returned; the stored mapping is read-only).
        description:         Optional human note on what this example tests.
    """

    input_text: str
    expected_node_kind: str
    _expected_fields: FrozenDict[str] = field(default_factory=FrozenDict)
    description: str = ""

    def __post_init__(self) -> None:
        if type(self._expected_fields) is not FrozenDict:
            raise TypeError("RuleExample requires frozen expected fields")

    @classmethod
    def from_fields(
        cls,
        *,
        input_text: str,
        expected_node_kind: str,
        expected_fields: Mapping[str, str],
        description: str = "",
    ) -> RuleExample:
        return cls(
            input_text=input_text,
            expected_node_kind=expected_node_kind,
            _expected_fields=FrozenDict(expected_fields),
            description=description,
        )

    @property
    def expected_fields(self) -> dict[str, str]:
        return dict(self._expected_fields)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParseRule:
    """A parse rule with stable identity and examples.

    Attributes:
        rule_id:     Stable dot-namespaced identifier, e.g. ``"fi.section_ref"``.
        description: Human-readable one-liner on what the rule matches.
        node_kind:   Primary output kind, e.g. ``"SurfaceTargetRef"``.
        examples:    Concrete example inputs with expected outputs.
        category:    Rule family within the frontend.
        shape:       Compact token-pattern notation (optional).
        register:    Drafting-register tier (see ``Register``); metadata only.
    """

    rule_id: str
    description: str
    node_kind: str
    examples: tuple[RuleExample, ...]
    category: str = ""
    shape: str = ""
    register: Register = "accepted"


class RuleRegistry:
    """The parse rules of one frontend, indexed by rule_id in registration order."""

    def __init__(self) -> None:
        self._rules: dict[str, ParseRule] = {}

    def register(self, rule: ParseRule) -> None:
        """Register a rule. Raises if the rule_id is already registered."""
        if rule.rule_id in self._rules:
            raise ValueError(f"Duplicate rule_id: {rule.rule_id!r}")
        self._rules[rule.rule_id] = rule

    def assign_registers(self, tiers: Mapping[str, Register]) -> None:
        """Set every rule's register tier; every rule needs exactly one, and no tier is stale."""
        missing = self._rules.keys() - tiers.keys()
        if missing:
            raise ValueError(f"Rules with no register tier: {sorted(missing)}")
        stale = tiers.keys() - self._rules.keys()
        if stale:
            raise ValueError(f"Register tiers name unregistered rules: {sorted(stale)}")
        for rule_id, rule in self._rules.items():
            self._rules[rule_id] = ParseRule(
                rule_id=rule.rule_id, description=rule.description, node_kind=rule.node_kind,
                examples=rule.examples, category=rule.category, shape=rule.shape,
                register=tiers[rule_id],
            )

    def get(self, rule_id: str) -> ParseRule | None:
        """Return the rule with this ID, or None."""
        return self._rules.get(rule_id)

    def all_rules(self) -> list[ParseRule]:
        """Return all registered rules in insertion order."""
        return list(self._rules.values())

    def rules_by_category(self, category: str) -> list[ParseRule]:
        """Return all rules in the given category."""
        return [r for r in self._rules.values() if r.category == category]

    def rules_by_node_kind(self, kind: str) -> list[ParseRule]:
        """Return all rules that produce the given node kind."""
        return [r for r in self._rules.values() if r.node_kind == kind]

    def example_corpus(self) -> list[tuple[ParseRule, RuleExample]]:
        """Return all (rule, example) pairs from all registered rules."""
        return [(rule, ex) for rule in self._rules.values() for ex in rule.examples]

    def __contains__(self, rule_id: str) -> bool:
        return rule_id in self._rules

    def __len__(self) -> int:
        return len(self._rules)

    @override
    def __repr__(self) -> str:
        return f"RuleRegistry({len(self._rules)} rules)"


def unregistered_rule_ids(registry: RuleRegistry, emitted: Iterable[str]) -> tuple[str, ...]:
    """The emitted rule ids the registry does not hold, sorted."""
    return tuple(sorted({rule_id for rule_id in emitted if rule_id not in registry}))


_KERNEL_RULE_CALLEES = frozenset({"rule", "ordered"})


def literal_rule_ids(paths: Iterable[Path], *, witness_types: frozenset[str] = frozenset({"ParseWitness"})) -> frozenset[str]:
    """Rule ids written as string literals at emission sites in the given source files.

    An emission site is a kernel ``rule(...)`` or ``ordered(...)`` call (the id
    is the first positional argument) or a ``rule_id=`` keyword on a call to one
    of ``witness_types`` (by bare or attribute name). Ids computed at runtime
    are not literals and are not collected; the frontend accounts for those.
    """
    found: set[str] = set()
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            callee = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            candidates: list[ast.expr] = []
            if callee in _KERNEL_RULE_CALLEES and node.args:
                candidates.append(node.args[0])
            if callee in witness_types:
                candidates.extend(kw.value for kw in node.keywords if kw.arg == "rule_id")
            for candidate in candidates:
                if isinstance(candidate, ast.Constant) and isinstance(candidate.value, str):
                    found.add(candidate.value)
    return frozenset(found)


__all__ = [
    "ParseRule",
    "Register",
    "RuleExample",
    "RuleRegistry",
    "literal_rule_ids",
    "unregistered_rule_ids",
]
