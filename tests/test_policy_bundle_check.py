"""CI witnesses for finite policy-bundle model checking (evidence/claim-precedence).

Injects known-bad bundles and asserts exact counterexample fields (rule ids +
input vector).  Seeds prove coherent claim-tier and evidence-predicate families.
"""

from lawvm.core.evidence_policy import (
    EvidenceGraphPredicate,
    EvidencePolicyRegistry,
    exists,
)
from lawvm.core.policy_bundle_check import (
    POLICY_BUNDLE_CHECK_SCHEMA_ID,
    PolicyCounterexampleKind,
    PolicyDisposition,
    PolicyInputAtom,
    PolicyInputVector,
    PolicyRule,
    StrictnessProfile,
    build_policy_bundle,
    check_policy_bundle,
    claim_tier_precedence_seed_bundle,
    evidence_predicate_presence_seed_bundle,
)


def _both_profiles() -> frozenset[StrictnessProfile]:
    return frozenset({StrictnessProfile.PERMISSIVE, StrictnessProfile.STRICT})


def test_claim_tier_precedence_seed_is_coherent() -> None:
    bundle = claim_tier_precedence_seed_bundle()
    assert bundle.schema_id == POLICY_BUNDLE_CHECK_SCHEMA_ID
    result = check_policy_bundle(bundle)
    assert result.coherent is True
    assert result.counterexamples == ()
    assert result.checked_vector_count == 25  # 5 × 5 tiers


def test_evidence_predicate_presence_seed_is_coherent() -> None:
    predicate = EvidenceGraphPredicate(
        predicate_id="lawvm.test.manual_frontier.span_verified",
        claim_kind="manual_frontier",
        required=(exists("span_verified"),),
        forbidden=(),
    )
    registry = EvidencePolicyRegistry.build(
        "lawvm.test.evidence_policy",
        "v0",
        (predicate,),
    )
    bundle = evidence_predicate_presence_seed_bundle(registry)
    result = check_policy_bundle(bundle)
    assert result.coherent is True
    assert result.counterexamples == ()


def test_evidence_policy_presence_seed_coherence_wire() -> None:
    """Production-reachable evidence_policy wire stays evidence-only."""

    from lawvm.core.evidence_policy import check_presence_seed_bundle_coherence

    predicate = EvidenceGraphPredicate(
        predicate_id="lawvm.test.manual_frontier.span_verified",
        claim_kind="manual_frontier",
        required=(exists("span_verified"),),
        forbidden=(),
    )
    registry = EvidencePolicyRegistry.build(
        "lawvm.test.evidence_policy",
        "v0",
        (predicate,),
    )
    assert check_presence_seed_bundle_coherence(registry) is True


def test_equal_priority_conflict_counterexample_fields() -> None:
    atoms = (PolicyInputAtom(name="signal", values=("alpha", "beta")),)
    rules = (
        PolicyRule(
            rule_id="bundle.accept_alpha",
            priority=1,
            when={"signal": frozenset({"alpha"})},
            disposition=PolicyDisposition.ACCEPT,
            applies_to=_both_profiles(),
        ),
        PolicyRule(
            rule_id="bundle.reject_alpha",
            priority=1,
            when={"signal": frozenset({"alpha"})},
            disposition=PolicyDisposition.REJECT,
            applies_to=_both_profiles(),
        ),
        PolicyRule(
            rule_id="bundle.residual_beta",
            priority=2,
            when={"signal": frozenset({"beta"})},
            disposition=PolicyDisposition.RESIDUAL,
            applies_to=_both_profiles(),
        ),
    )
    bundle = build_policy_bundle("lawvm.test.equal_priority_conflict", atoms, rules)
    result = check_policy_bundle(bundle)
    assert result.coherent is False
    conflicts = [
        ce
        for ce in result.counterexamples
        if ce.kind is PolicyCounterexampleKind.EQUAL_PRIORITY_CONFLICT
    ]
    assert conflicts
    ce = conflicts[0]
    assert ce.rule_ids == ("bundle.accept_alpha", "bundle.reject_alpha")
    assert ce.input_vector is not None
    assert ce.input_vector.assignments == {"signal": "alpha"}
    assert "priority=1" in ce.detail


def test_strictness_monotonicity_break_counterexample_fields() -> None:
    atoms = (PolicyInputAtom(name="clause", values=("open",)),)
    rules = (
        PolicyRule(
            rule_id="bundle.permissive_reject",
            priority=0,
            when={"clause": frozenset({"open"})},
            disposition=PolicyDisposition.REJECT,
            applies_to=frozenset({StrictnessProfile.PERMISSIVE}),
        ),
        PolicyRule(
            rule_id="bundle.strict_accept",
            priority=0,
            when={"clause": frozenset({"open"})},
            disposition=PolicyDisposition.ACCEPT,
            applies_to=frozenset({StrictnessProfile.STRICT}),
        ),
    )
    bundle = build_policy_bundle("lawvm.test.strictness_mono_break", atoms, rules)
    result = check_policy_bundle(bundle)
    assert result.coherent is False
    breaks = [
        ce
        for ce in result.counterexamples
        if ce.kind is PolicyCounterexampleKind.STRICTNESS_MONOTONICITY_BREAK
    ]
    assert len(breaks) == 1
    ce = breaks[0]
    assert ce.rule_ids == ("bundle.permissive_reject", "bundle.strict_accept")
    assert ce.input_vector == PolicyInputVector(assignments={"clause": "open"})
    assert "strict accepted" in ce.detail


def test_dead_rule_counterexample_fields() -> None:
    atoms = (PolicyInputAtom(name="lane", values=("left", "right")),)
    rules = (
        PolicyRule(
            rule_id="bundle.live_left",
            priority=0,
            when={"lane": frozenset({"left"})},
            disposition=PolicyDisposition.ACCEPT,
            applies_to=_both_profiles(),
        ),
        PolicyRule(
            rule_id="bundle.live_right",
            priority=0,
            when={"lane": frozenset({"right"})},
            disposition=PolicyDisposition.REJECT,
            applies_to=_both_profiles(),
        ),
        PolicyRule(
            rule_id="bundle.dead_never",
            priority=0,
            when={"lane": frozenset({"__no_such_value__"})},
            disposition=PolicyDisposition.RESIDUAL,
            applies_to=_both_profiles(),
        ),
    )
    bundle = build_policy_bundle(
        "lawvm.test.dead_rule",
        atoms,
        rules,
        allow_unsatisfiable_when=True,
    )
    result = check_policy_bundle(bundle)
    assert result.coherent is False
    dead = [
        ce
        for ce in result.counterexamples
        if ce.kind is PolicyCounterexampleKind.DEAD_RULE
    ]
    assert len(dead) == 1
    assert dead[0].rule_ids == ("bundle.dead_never",)
    assert dead[0].input_vector is None


def test_shadowed_rule_counterexample_fields() -> None:
    atoms = (PolicyInputAtom(name="signal", values=("x",)),)
    rules = (
        PolicyRule(
            rule_id="bundle.high_priority",
            priority=0,
            when={"signal": frozenset({"x"})},
            disposition=PolicyDisposition.ACCEPT,
            applies_to=_both_profiles(),
        ),
        PolicyRule(
            rule_id="bundle.shadowed_low",
            priority=10,
            when={"signal": frozenset({"x"})},
            disposition=PolicyDisposition.REJECT,
            applies_to=_both_profiles(),
        ),
    )
    bundle = build_policy_bundle("lawvm.test.shadowed_rule", atoms, rules)
    result = check_policy_bundle(bundle)
    assert result.coherent is False
    shadowed = [
        ce
        for ce in result.counterexamples
        if ce.kind is PolicyCounterexampleKind.SHADOWED_RULE
    ]
    assert len(shadowed) == 1
    ce = shadowed[0]
    assert ce.rule_ids[0] == "bundle.shadowed_low"
    assert "bundle.high_priority" in ce.rule_ids
    assert ce.input_vector is not None
    assert ce.input_vector.assignments == {"signal": "x"}
