"""Finite policy-bundle coherence checking with exact counterexamples.

Internal schema id: ``lawvm.policy_bundle_check.internal.v0``.

Slice scope (evidence / claim-precedence policy bundles only):
enumerate a closed finite input domain and emit typed counterexamples when a
rule bundle is incoherent.  This package does **not** mint authority, authorize
replay, ratify a public schema, or reason about history-wave interference /
semantic-frame certificates.

Predicate-family vocabulary reuses hashed evidence-policy identities where a
seed bundle is built from :mod:`lawvm.core.evidence_policy` carriers.  Claim-tier
precedence seeds mirror the offline tier encoding in
``proofs/z3_claim_precedence.py`` without making ``proofs/`` the production owner.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import product
from typing import Final

from lawvm.core.evidence_policy import (
    EvidenceGraphPredicate,
    EvidencePolicyRegistry,
    KNOWN_OPS,
)
from lawvm.core.frozen_values import freeze_mapping
from lawvm.substrate.canonical_json import JsonValue

POLICY_BUNDLE_CHECK_SCHEMA_ID: Final[str] = "lawvm.policy_bundle_check.internal.v0"
POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID: Final[str] = "policy_bundle_check.carrier_shape"

# Claim-tier integers mirrored from proofs/z3_claim_precedence.py (lower = stronger).
CLAIM_TIER_PROVED_HTML_XML_NONCOMMENSURABLE: Final[int] = 0
CLAIM_TIER_PROVED_SOURCE_PATHOLOGY: Final[int] = 1
CLAIM_TIER_PROVED_ORACLE_INCORRECT: Final[int] = 2
CLAIM_TIER_PROVED_REPLAY_BUG: Final[int] = 3
CLAIM_TIER_UNRESOLVED: Final[int] = 4
CLAIM_TIER_DOMAIN: Final[tuple[str, ...]] = tuple(
    str(t)
    for t in (
        CLAIM_TIER_PROVED_HTML_XML_NONCOMMENSURABLE,
        CLAIM_TIER_PROVED_SOURCE_PATHOLOGY,
        CLAIM_TIER_PROVED_ORACLE_INCORRECT,
        CLAIM_TIER_PROVED_REPLAY_BUG,
        CLAIM_TIER_UNRESOLVED,
    )
)
_CLAIM_TIER_INDEX_BY_VALUE: Final[dict[str, int]] = {
    str(CLAIM_TIER_PROVED_HTML_XML_NONCOMMENSURABLE):
    CLAIM_TIER_PROVED_HTML_XML_NONCOMMENSURABLE,
    str(CLAIM_TIER_PROVED_SOURCE_PATHOLOGY): CLAIM_TIER_PROVED_SOURCE_PATHOLOGY,
    str(CLAIM_TIER_PROVED_ORACLE_INCORRECT): CLAIM_TIER_PROVED_ORACLE_INCORRECT,
    str(CLAIM_TIER_PROVED_REPLAY_BUG): CLAIM_TIER_PROVED_REPLAY_BUG,
    str(CLAIM_TIER_UNRESOLVED): CLAIM_TIER_UNRESOLVED,
}

# Evidence-policy DSL ops carried as documentation for seed-atom naming.
EVIDENCE_POLICY_PREDICATE_OPS: Final[frozenset[str]] = KNOWN_OPS

type _PolicyCanonicalValue = (
    str
    | int
    | bool
    | None
    | Sequence["_PolicyCanonicalValue"]
    | Mapping[str, "_PolicyCanonicalValue"]
)


class PolicyDisposition(StrEnum):
    """Terminal disposition a matching rule assigns to one input vector."""

    ACCEPT = "accept"
    REJECT = "reject"
    RESIDUAL = "residual"


class StrictnessProfile(StrEnum):
    """Finite strictness axis for monotonicity checking."""

    PERMISSIVE = "permissive"
    STRICT = "strict"


class PolicyCounterexampleKind(StrEnum):
    """Exact incoherence kinds Slice A must witness."""

    EQUAL_PRIORITY_CONFLICT = "equal_priority_conflict"
    STRICTNESS_MONOTONICITY_BREAK = "strictness_monotonicity_break"
    DEAD_RULE = "dead_rule"
    SHADOWED_RULE = "shadowed_rule"


class PolicyBundleCheckError(ValueError):
    """Malformed policy-bundle carrier."""


def _carrier_string[T](field_name: str, value: T) -> str:
    if not isinstance(value, str):
        raise TypeError(
            f"{field_name} must be a string; "
            f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
        )
    if not value.strip():
        raise ValueError(
            f"{field_name} must be a non-empty string; "
            f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
        )
    return value


def _carrier_int[T](field_name: str, value: T) -> int:
    if type(value) is not int:
        raise TypeError(
            f"{field_name} must be an int; "
            f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
        )
    return value


def _claim_tier_index(value: str) -> int:
    """Normalize a closed claim-tier label to its owned integer rank."""
    try:
        return _CLAIM_TIER_INDEX_BY_VALUE[value]
    except KeyError as exc:
        raise PolicyBundleCheckError(
            f"unknown claim-tier label {value!r}; "
            f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
        ) from exc


def _freeze_str_frozenset[T](field_name: str, value: T) -> frozenset[str]:
    if isinstance(value, str) or not isinstance(value, (set, frozenset, tuple, list)):
        raise TypeError(
            f"{field_name} must be a collection of strings; "
            f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
        )
    out: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise TypeError(
                f"{field_name}[{index}] must be a non-empty string; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        out.append(item)
    return frozenset(out)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PolicyInputAtom:
    """One finite domain axis of the closed input universe."""

    name: str
    values: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _carrier_string("PolicyInputAtom.name", self.name))
        if isinstance(self.values, str) or not isinstance(self.values, tuple):
            raise TypeError(
                "PolicyInputAtom.values must be a tuple of strings; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        if not self.values:
            raise ValueError(
                f"PolicyInputAtom {self.name!r} must declare at least one value; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        cleaned: list[str] = []
        seen: set[str] = set()
        for index, item in enumerate(self.values):
            if not isinstance(item, str) or not item.strip():
                raise TypeError(
                    f"PolicyInputAtom.values[{index}] must be a non-empty string; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            if item in seen:
                raise ValueError(
                    f"PolicyInputAtom {self.name!r} duplicates value {item!r}; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            seen.add(item)
            cleaned.append(item)
        object.__setattr__(self, "values", tuple(cleaned))

    def canonical_dict(self) -> dict[str, _PolicyCanonicalValue]:
        return {"name": self.name, "values": list(self.values)}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PolicyInputVector:
    """One concrete assignment over the bundle's input atoms.

    ``assignments`` maps atom name → chosen value.  Strictness is carried
    separately as :class:`StrictnessProfile` during evaluation, not as an atom,
    so monotonicity compares equal vectors under both profiles.
    """

    assignments: Mapping[str, str]

    def __post_init__(self) -> None:
        if not isinstance(self.assignments, Mapping):
            raise TypeError(
                "PolicyInputVector.assignments must be a Mapping; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        frozen: dict[str, str] = {}
        for key, value in self.assignments.items():
            if not isinstance(key, str) or not key.strip():
                raise TypeError(
                    "PolicyInputVector.assignments keys must be non-empty strings; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            if not isinstance(value, str) or not value.strip():
                raise TypeError(
                    f"PolicyInputVector.assignments[{key!r}] must be a non-empty string; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            frozen[key] = value
        object.__setattr__(self, "assignments", freeze_mapping(frozen))

    def get(self, atom: str) -> str:
        return self.assignments[atom]

    def canonical_dict(self) -> dict[str, _PolicyCanonicalValue]:
        return {"assignments": dict(sorted(self.assignments.items()))}

    def as_sorted_pairs(self) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(self.assignments.items()))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PolicyRule:
    """One finite matching rule inside a policy bundle.

    ``priority`` uses lower-number-wins precedence (same convention as claim
    tiers).  ``when`` constrains atoms: every listed atom must take a value in
    the allowed frozenset; unconstrained atoms are free.  ``applies_to`` limits
    which strictness profiles the rule may fire under.
    """

    rule_id: str
    priority: int
    when: Mapping[str, frozenset[str]]
    disposition: PolicyDisposition
    applies_to: frozenset[StrictnessProfile]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "rule_id", _carrier_string("PolicyRule.rule_id", self.rule_id)
        )
        object.__setattr__(
            self, "priority", _carrier_int("PolicyRule.priority", self.priority)
        )
        if not isinstance(self.disposition, PolicyDisposition):
            raise TypeError(
                "PolicyRule.disposition must be a PolicyDisposition; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        if not isinstance(self.when, Mapping):
            raise TypeError(
                "PolicyRule.when must be a Mapping; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        frozen_when: dict[str, frozenset[str]] = {}
        for key, allowed in self.when.items():
            if not isinstance(key, str) or not key.strip():
                raise TypeError(
                    "PolicyRule.when keys must be non-empty strings; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            frozen_when[key] = _freeze_str_frozenset(f"PolicyRule.when[{key!r}]", allowed)
            if not frozen_when[key]:
                raise ValueError(
                    f"PolicyRule.when[{key!r}] must be non-empty; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
        object.__setattr__(self, "when", freeze_mapping(frozen_when))
        profiles = _freeze_str_frozenset("PolicyRule.applies_to", self.applies_to)
        typed_profiles: set[StrictnessProfile] = set()
        for raw in profiles:
            try:
                typed_profiles.add(StrictnessProfile(raw))
            except ValueError as exc:
                raise ValueError(
                    f"PolicyRule.applies_to contains unknown profile {raw!r}; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                ) from exc
        if not typed_profiles:
            raise ValueError(
                "PolicyRule.applies_to must be non-empty; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        object.__setattr__(self, "applies_to", frozenset(typed_profiles))

    def matches(self, vector: PolicyInputVector, profile: StrictnessProfile) -> bool:
        if profile not in self.applies_to:
            return False
        for atom, allowed in self.when.items():
            if atom not in vector.assignments:
                return False
            if vector.assignments[atom] not in allowed:
                return False
        return True

    def canonical_dict(self) -> dict[str, _PolicyCanonicalValue]:
        return {
            "rule_id": self.rule_id,
            "priority": self.priority,
            "when": {
                key: sorted(values) for key, values in sorted(self.when.items())
            },
            "disposition": self.disposition.value,
            "applies_to": sorted(p.value for p in self.applies_to),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PolicyBundle:
    """Hashed finite rule family under the internal v0 schema."""

    bundle_id: str
    schema_id: str
    atoms: tuple[PolicyInputAtom, ...]
    rules: tuple[PolicyRule, ...]
    bundle_hash: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "bundle_id", _carrier_string("PolicyBundle.bundle_id", self.bundle_id)
        )
        object.__setattr__(
            self, "schema_id", _carrier_string("PolicyBundle.schema_id", self.schema_id)
        )
        if self.schema_id != POLICY_BUNDLE_CHECK_SCHEMA_ID:
            raise ValueError(
                f"PolicyBundle.schema_id must be {POLICY_BUNDLE_CHECK_SCHEMA_ID!r}; "
                f"got {self.schema_id!r}"
            )
        object.__setattr__(
            self,
            "bundle_hash",
            _carrier_string("PolicyBundle.bundle_hash", self.bundle_hash),
        )
        if isinstance(self.atoms, str) or not isinstance(self.atoms, tuple):
            raise TypeError(
                "PolicyBundle.atoms must be a tuple of PolicyInputAtom; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        if isinstance(self.rules, str) or not isinstance(self.rules, tuple):
            raise TypeError(
                "PolicyBundle.rules must be a tuple of PolicyRule; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        atom_names: set[str] = set()
        for index, atom in enumerate(self.atoms):
            if not isinstance(atom, PolicyInputAtom):
                raise TypeError(
                    f"PolicyBundle.atoms[{index}] must be a PolicyInputAtom; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            if atom.name in atom_names:
                raise ValueError(
                    f"duplicate PolicyInputAtom name {atom.name!r}; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            atom_names.add(atom.name)
        rule_ids: set[str] = set()
        for index, rule in enumerate(self.rules):
            if not isinstance(rule, PolicyRule):
                raise TypeError(
                    f"PolicyBundle.rules[{index}] must be a PolicyRule; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            if rule.rule_id in rule_ids:
                raise ValueError(
                    f"duplicate PolicyRule.rule_id {rule.rule_id!r}; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
            rule_ids.add(rule.rule_id)
            for atom_name in rule.when:
                if atom_name not in atom_names:
                    raise ValueError(
                        f"rule {rule.rule_id!r} references unknown atom {atom_name!r}; "
                        f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                    )

    def verify_hash(self) -> None:
        expected = _compute_bundle_hash(self.bundle_id, self.schema_id, self.atoms, self.rules)
        if self.bundle_hash != expected:
            raise ValueError(
                f"PolicyBundle hash mismatch: stored {self.bundle_hash!r} "
                f"but recomputed {expected!r}"
            )

    def atom_value_map(self) -> dict[str, tuple[str, ...]]:
        return {atom.name: atom.values for atom in self.atoms}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PolicyCounterexample:
    """Exact witness that a policy bundle is incoherent."""

    kind: PolicyCounterexampleKind
    rule_ids: tuple[str, ...]
    input_vector: PolicyInputVector | None
    detail: str

    def __post_init__(self) -> None:
        if not isinstance(self.kind, PolicyCounterexampleKind):
            raise TypeError(
                "PolicyCounterexample.kind must be a PolicyCounterexampleKind; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        if isinstance(self.rule_ids, str) or not isinstance(self.rule_ids, tuple):
            raise TypeError(
                "PolicyCounterexample.rule_ids must be a tuple of strings; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        for index, rule_id in enumerate(self.rule_ids):
            if not isinstance(rule_id, str) or not rule_id.strip():
                raise TypeError(
                    f"PolicyCounterexample.rule_ids[{index}] must be a non-empty string; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
        if self.input_vector is not None and not isinstance(
            self.input_vector, PolicyInputVector
        ):
            raise TypeError(
                "PolicyCounterexample.input_vector must be PolicyInputVector|None; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        object.__setattr__(
            self, "detail", _carrier_string("PolicyCounterexample.detail", self.detail)
        )

    def canonical_dict(self) -> dict[str, _PolicyCanonicalValue]:
        return {
            "kind": self.kind.value,
            "rule_ids": list(self.rule_ids),
            "input_vector": (
                None
                if self.input_vector is None
                else self.input_vector.canonical_dict()
            ),
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PolicyBundleCheckResult:
    """Outcome of exhaustive finite-domain coherence checking."""

    coherent: bool
    counterexamples: tuple[PolicyCounterexample, ...]
    checked_vector_count: int
    schema_id: str = POLICY_BUNDLE_CHECK_SCHEMA_ID

    def __post_init__(self) -> None:
        if type(self.coherent) is not bool:
            raise TypeError(
                "PolicyBundleCheckResult.coherent must be bool; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        if type(self.checked_vector_count) is not int or self.checked_vector_count < 0:
            raise TypeError(
                "PolicyBundleCheckResult.checked_vector_count must be a non-negative int; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        if isinstance(self.counterexamples, str) or not isinstance(
            self.counterexamples, tuple
        ):
            raise TypeError(
                "PolicyBundleCheckResult.counterexamples must be a tuple; "
                f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
            )
        for index, item in enumerate(self.counterexamples):
            if not isinstance(item, PolicyCounterexample):
                raise TypeError(
                    f"PolicyBundleCheckResult.counterexamples[{index}] must be "
                    f"PolicyCounterexample; rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )
        object.__setattr__(
            self,
            "schema_id",
            _carrier_string("PolicyBundleCheckResult.schema_id", self.schema_id),
        )


def _compute_bundle_hash(
    bundle_id: str,
    schema_id: str,
    atoms: tuple[PolicyInputAtom, ...],
    rules: tuple[PolicyRule, ...],
) -> str:
    payload: dict[str, JsonValue] = {
        "bundle_id": bundle_id,
        "schema_id": schema_id,
        "atoms": [atom.canonical_dict() for atom in sorted(atoms, key=lambda a: a.name)],
        "rules": [rule.canonical_dict() for rule in sorted(rules, key=lambda r: r.rule_id)],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _reject_unsatisfiable_when(
    atoms: tuple[PolicyInputAtom, ...],
    rules: tuple[PolicyRule, ...],
) -> None:
    """Fail loud when a rule's ``when`` labels escape the closed atom domain."""

    by_name = {atom.name: atom for atom in atoms}
    for rule in rules:
        for atom_name, allowed in rule.when.items():
            atom = by_name[atom_name]
            unknown = allowed - set(atom.values)
            if unknown:
                raise ValueError(
                    f"rule {rule.rule_id!r} allows unknown values {sorted(unknown)} "
                    f"for atom {atom_name!r}; "
                    f"rule_id={POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID}"
                )


def build_policy_bundle(
    bundle_id: str,
    atoms: Sequence[PolicyInputAtom],
    rules: Sequence[PolicyRule],
    *,
    schema_id: str = POLICY_BUNDLE_CHECK_SCHEMA_ID,
    allow_unsatisfiable_when: bool = False,
) -> PolicyBundle:
    """Construct a hashed policy bundle (internal schema only).

    When ``allow_unsatisfiable_when`` is true, rule ``when`` values may name
    labels outside an atom's declared domain.  Those rules are unsatisfiable on
    the closed universe and surface as ``dead_rule`` counterexamples — used by
    CI fixtures that inject known-bad bundles.
    """

    atom_tuple = tuple(atoms)
    rule_tuple = tuple(rules)
    if not allow_unsatisfiable_when:
        _reject_unsatisfiable_when(atom_tuple, rule_tuple)
    digest = _compute_bundle_hash(bundle_id, schema_id, atom_tuple, rule_tuple)
    bundle = PolicyBundle(
        bundle_id=bundle_id,
        schema_id=schema_id,
        atoms=atom_tuple,
        rules=rule_tuple,
        bundle_hash=digest,
    )
    bundle.verify_hash()
    return bundle


def iter_input_vectors(bundle: PolicyBundle) -> tuple[PolicyInputVector, ...]:
    """Return the Cartesian product of the bundle's finite atom domains."""

    if not bundle.atoms:
        return (PolicyInputVector(assignments={}),)
    names = [atom.name for atom in bundle.atoms]
    domains = [atom.values for atom in bundle.atoms]
    vectors: list[PolicyInputVector] = []
    for values in product(*domains):
        if len(values) != len(names):
            raise RuntimeError(
                "policy input product yielded a value tuple with the wrong cardinality"
            )
        assignments: dict[str, str] = {}
        for index, name in enumerate(names):
            if name in assignments:
                raise ValueError(f"duplicate policy input atom name {name!r}")
            assignments[name] = values[index]
        vectors.append(PolicyInputVector(assignments=assignments))
    return tuple(vectors)


def _matching_rules(
    bundle: PolicyBundle,
    vector: PolicyInputVector,
    profile: StrictnessProfile,
) -> tuple[PolicyRule, ...]:
    return tuple(rule for rule in bundle.rules if rule.matches(vector, profile))


def _winning_rules(
    matching: Sequence[PolicyRule],
) -> tuple[PolicyRule, ...]:
    if not matching:
        return ()
    best = min(rule.priority for rule in matching)
    return tuple(rule for rule in matching if rule.priority == best)


def check_policy_bundle(bundle: PolicyBundle) -> PolicyBundleCheckResult:
    """Exhaustively check a finite policy bundle; emit exact counterexamples.

    Properties:
    * equal-priority conflict — two+ winning rules, same priority, incompatible
      dispositions on one input vector + profile;
    * strictness monotonicity break — strict ACCEPT while permissive REJECT on
      the same non-strictness assignment;
    * dead rule — rule matches no vector under any profile it applies to;
    * shadowed rule — whenever the rule matches, a strictly higher-priority
      (lower number) rule also matches, so it never wins.
    """

    bundle.verify_hash()
    counterexamples: list[PolicyCounterexample] = []
    vectors = tuple(iter_input_vectors(bundle))

    # Per-rule liveness / shadowing bookkeeping.
    matched_any: dict[str, bool] = {rule.rule_id: False for rule in bundle.rules}
    ever_won: dict[str, bool] = {rule.rule_id: False for rule in bundle.rules}

    # disposition under each profile for monotonicity (vector key → disposition).
    permissive_disp: dict[tuple[tuple[str, str], ...], PolicyDisposition | None] = {}
    strict_disp: dict[tuple[tuple[str, str], ...], PolicyDisposition | None] = {}

    for vector in vectors:
        key = vector.as_sorted_pairs()
        for profile in (StrictnessProfile.PERMISSIVE, StrictnessProfile.STRICT):
            matching = _matching_rules(bundle, vector, profile)
            for rule in matching:
                matched_any[rule.rule_id] = True
            winners = _winning_rules(matching)
            for rule in winners:
                ever_won[rule.rule_id] = True

            dispositions = {rule.disposition for rule in winners}
            if len(dispositions) > 1:
                first_winner, *_ = winners
                counterexamples.append(
                    PolicyCounterexample(
                        kind=PolicyCounterexampleKind.EQUAL_PRIORITY_CONFLICT,
                        rule_ids=tuple(sorted(rule.rule_id for rule in winners)),
                        input_vector=vector,
                        detail=(
                            f"profile={profile.value}; priority="
                            f"{first_winner.priority}; dispositions="
                            f"{sorted(d.value for d in dispositions)}"
                        ),
                    )
                )
                resolved: PolicyDisposition | None = None
            elif len(winners) == 1:
                winner, = winners
                resolved = winner.disposition
            elif not winners:
                resolved = None
            else:
                # Same disposition, possibly multiple rule ids — coherent.
                resolved = next(iter(dispositions))

            if profile is StrictnessProfile.PERMISSIVE:
                permissive_disp[key] = resolved
            else:
                strict_disp[key] = resolved

    for key, permissive in permissive_disp.items():
        strict = strict_disp[key]
        if (
            permissive is PolicyDisposition.REJECT
            and strict is PolicyDisposition.ACCEPT
        ):
            vector = PolicyInputVector(assignments=dict(key))
            permissive_rules = _winning_rules(
                _matching_rules(bundle, vector, StrictnessProfile.PERMISSIVE)
            )
            strict_rules = _winning_rules(
                _matching_rules(bundle, vector, StrictnessProfile.STRICT)
            )
            counterexamples.append(
                PolicyCounterexample(
                    kind=PolicyCounterexampleKind.STRICTNESS_MONOTONICITY_BREAK,
                    rule_ids=tuple(
                        sorted(
                            {
                                *(rule.rule_id for rule in permissive_rules),
                                *(rule.rule_id for rule in strict_rules),
                            }
                        )
                    ),
                    input_vector=vector,
                    detail=(
                        "strict accepted an input that permissive rejected "
                        "(strictness must be monotone: strict ⊆ permissive accept set)"
                    ),
                )
            )

    for rule in bundle.rules:
        if not matched_any[rule.rule_id]:
            counterexamples.append(
                PolicyCounterexample(
                    kind=PolicyCounterexampleKind.DEAD_RULE,
                    rule_ids=(rule.rule_id,),
                    input_vector=None,
                    detail=f"rule {rule.rule_id!r} matches no input in the closed domain",
                )
            )
            continue
        if not ever_won[rule.rule_id]:
            # Shadowed: matched somewhere but never among winning priority tier.
            # Find one concrete vector witness.
            witness: PolicyInputVector | None = None
            shadowing: list[str] = []
            for vector in vectors:
                for profile in rule.applies_to:
                    if not rule.matches(vector, profile):
                        continue
                    matching = _matching_rules(bundle, vector, profile)
                    better = [
                        other
                        for other in matching
                        if other.rule_id != rule.rule_id
                        and other.priority < rule.priority
                    ]
                    if better:
                        witness = vector
                        shadowing = sorted(other.rule_id for other in better)
                        break
                if witness is not None:
                    break
            counterexamples.append(
                PolicyCounterexample(
                    kind=PolicyCounterexampleKind.SHADOWED_RULE,
                    rule_ids=(rule.rule_id, *shadowing),
                    input_vector=witness,
                    detail=(
                        f"rule {rule.rule_id!r} never wins; always covered by "
                        f"strictly higher-priority rules"
                    ),
                )
            )

    # Deterministic CE order: kind, rule_ids, input vector pairs, detail.
    counterexamples.sort(
        key=lambda ce: (
            ce.kind.value,
            ce.rule_ids,
            () if ce.input_vector is None else ce.input_vector.as_sorted_pairs(),
            ce.detail,
        )
    )
    return PolicyBundleCheckResult(
        coherent=not counterexamples,
        counterexamples=tuple(counterexamples),
        checked_vector_count=len(vectors),
    )


def claim_tier_precedence_seed_bundle() -> PolicyBundle:
    """Coherent claim-tier precedence seed (mirrors z3 tier encoding).

    Atoms ``current_tier`` / ``candidate_tier`` use the same integer labels as
    ``proofs/z3_claim_precedence.py``.  Disposition models whether the candidate
    displaces the current selection (ACCEPT), is refused (REJECT), or stays
    unresolved on equal tier (RESIDUAL).
    """

    atoms = (
        PolicyInputAtom(name="current_tier", values=CLAIM_TIER_DOMAIN),
        PolicyInputAtom(name="candidate_tier", values=CLAIM_TIER_DOMAIN),
    )
    both = frozenset({StrictnessProfile.PERMISSIVE, StrictnessProfile.STRICT})
    rules: list[PolicyRule] = []
    for current in CLAIM_TIER_DOMAIN:
        for candidate in CLAIM_TIER_DOMAIN:
            cur_i = _claim_tier_index(current)
            cand_i = _claim_tier_index(candidate)
            if cand_i < cur_i:
                disposition = PolicyDisposition.ACCEPT
                rule_id = f"claim_tier.displace.{candidate}_over_{current}"
            elif cand_i > cur_i:
                disposition = PolicyDisposition.REJECT
                rule_id = f"claim_tier.keep.{current}_over_{candidate}"
            else:
                disposition = PolicyDisposition.RESIDUAL
                rule_id = f"claim_tier.equal.{current}"
            rules.append(
                PolicyRule(
                    rule_id=rule_id,
                    priority=0,
                    when={
                        "current_tier": frozenset({current}),
                        "candidate_tier": frozenset({candidate}),
                    },
                    disposition=disposition,
                    applies_to=both,
                )
            )
    return build_policy_bundle(
        bundle_id="lawvm.claim_tier_precedence.seed.internal.v0",
        atoms=atoms,
        rules=tuple(rules),
    )


def evidence_predicate_presence_seed_bundle(
    registry: EvidencePolicyRegistry,
) -> PolicyBundle:
    """Build a coherent presence/absence bundle keyed by hashed predicate ids.

    For each :class:`EvidenceGraphPredicate`, emit two rules that share the
    predicate's ``predicate_id`` namespace:

    * ``{predicate_id}.attestation_present`` → ACCEPT when ``attestation=present``
    * ``{predicate_id}.attestation_absent`` → REJECT (strict) / RESIDUAL
      (permissive) when ``attestation=absent``

    This reuses the registry's hashed predicate identities without evaluating
    PolicyExpr graphs or granting replay authority.
    """

    if not registry.predicates:
        raise PolicyBundleCheckError(
            "EvidencePolicyRegistry must carry at least one predicate to seed "
            "a presence/absence policy bundle"
        )
    registry.verify_hash()
    atoms = (
        PolicyInputAtom(name="predicate_id", values=tuple(p.predicate_id for p in registry.predicates)),
        PolicyInputAtom(name="attestation", values=("present", "absent")),
    )
    rules: list[PolicyRule] = []
    for predicate in registry.predicates:
        _ = predicate  # typed iteration; fields used below via predicate_id
        if not isinstance(predicate, EvidenceGraphPredicate):
            raise TypeError(
                "EvidencePolicyRegistry predicates must be EvidenceGraphPredicate values"
            )
        pid = predicate.predicate_id
        rules.append(
            PolicyRule(
                rule_id=f"{pid}.attestation_present",
                priority=0,
                when={
                    "predicate_id": frozenset({pid}),
                    "attestation": frozenset({"present"}),
                },
                disposition=PolicyDisposition.ACCEPT,
                applies_to=frozenset(
                    {StrictnessProfile.PERMISSIVE, StrictnessProfile.STRICT}
                ),
            )
        )
        rules.append(
            PolicyRule(
                rule_id=f"{pid}.attestation_absent.permissive",
                priority=0,
                when={
                    "predicate_id": frozenset({pid}),
                    "attestation": frozenset({"absent"}),
                },
                disposition=PolicyDisposition.RESIDUAL,
                applies_to=frozenset({StrictnessProfile.PERMISSIVE}),
            )
        )
        rules.append(
            PolicyRule(
                rule_id=f"{pid}.attestation_absent.strict",
                priority=0,
                when={
                    "predicate_id": frozenset({pid}),
                    "attestation": frozenset({"absent"}),
                },
                disposition=PolicyDisposition.REJECT,
                applies_to=frozenset({StrictnessProfile.STRICT}),
            )
        )
    return build_policy_bundle(
        bundle_id=f"{registry.registry_id}.presence_seed.internal.v0",
        atoms=atoms,
        rules=tuple(rules),
    )


__all__ = [
    "CLAIM_TIER_DOMAIN",
    "CLAIM_TIER_PROVED_HTML_XML_NONCOMMENSURABLE",
    "CLAIM_TIER_PROVED_ORACLE_INCORRECT",
    "CLAIM_TIER_PROVED_REPLAY_BUG",
    "CLAIM_TIER_PROVED_SOURCE_PATHOLOGY",
    "CLAIM_TIER_UNRESOLVED",
    "EVIDENCE_POLICY_PREDICATE_OPS",
    "POLICY_BUNDLE_CARRIER_SHAPE_RULE_ID",
    "POLICY_BUNDLE_CHECK_SCHEMA_ID",
    "PolicyBundle",
    "PolicyBundleCheckError",
    "PolicyBundleCheckResult",
    "PolicyCounterexample",
    "PolicyCounterexampleKind",
    "PolicyDisposition",
    "PolicyInputAtom",
    "PolicyInputVector",
    "PolicyRule",
    "StrictnessProfile",
    "build_policy_bundle",
    "check_policy_bundle",
    "claim_tier_precedence_seed_bundle",
    "evidence_predicate_presence_seed_bundle",
    "iter_input_vectors",
]
