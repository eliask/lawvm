"""PrecedenceRegistry — typed loader for claim precedence config.

DEPRECATED: claim_precedence.yaml is superseded by EvidencePolicyRegistry
(v3 design §4, data/fi/v1/evidence_policy/*.json).  This module is retained
for one transition release.  New code should use evidence_policy.py directly.

Per §5 of UNIFIED_MANUAL_CLAIMS_DESIGN.md v2.2:
  Precedence is by claim layer + validator status + source-witness type.
  NOT by "human is more authoritative than source law".

When multiple competing claims target the same projection slot:
  - Apply precedence rule per layer.
  - Single winner → emit it.
  - Still ambiguous → emit AmbiguousClaimSet finding; strict-mode REJECTS the row.

Design: fail loud on missing or malformed file (AGENTS.md §1.10: no broad try/except).
"""
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Sequence

import yaml  # operator-authored config boundary

# ---------------------------------------------------------------------------
# Typed registry model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class LayerPrecedenceRule:
    """One layer's precedence rule from claim_precedence.yaml."""
    layer: str
    rule: str
    rationale: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PrecedenceRegistry:
    """Loaded operator-authored precedence rules for claim composition."""
    rules: tuple[LayerPrecedenceRule, ...]
    source_path: str
    """Path to the YAML file this registry was loaded from."""


# ---------------------------------------------------------------------------
# Precedence ordering tables (derived from the YAML rules at load time)
# ---------------------------------------------------------------------------


# Extraction-layer precedence: validator_status ordering (lower index = higher precedence)
_EXTRACTION_VALIDATOR_ORDER: tuple[str, ...] = (
    "entailment_verified",
    "span_verified",
    "migration_revalidated",
    "unvalidated",
)

# Substrate-layer precedence: source_witness_type ordering
_SUBSTRATE_WITNESS_ORDER: tuple[str, ...] = (
    "finlex_corrigendum",
    "finlex_akn",
    "external_archival",
    "operator_filing",
    "llm_proposal",
)


# ---------------------------------------------------------------------------
# AmbiguousClaimSet finding
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AmbiguousClaimSet:
    """Emitted when multiple competing claims cannot be resolved by precedence.

    Per §5: strict-mode profiles REJECT the affected projection row when this
    fires. The row is NOT emitted; this finding is instead.
    """
    target_key: str
    """The projection slot (e.g. 'target_statute_id_str') that is ambiguous."""
    competing_claim_ids: tuple[str, ...]
    competing_values: tuple[str, ...]
    layer: str
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClaimPrecedenceInput:
    """One competing claim value considered by precedence resolution."""

    claim_id: str
    value: str
    validator_status: str
    source_witness_type: str


ClaimPrecedenceInputLike = ClaimPrecedenceInput | tuple[str, str, str, str]


def _claim_precedence_input(item: ClaimPrecedenceInputLike) -> ClaimPrecedenceInput:
    if isinstance(item, ClaimPrecedenceInput):
        return item
    claim_id, value, validator_status, source_witness_type = item
    return ClaimPrecedenceInput(
        claim_id=claim_id,
        value=value,
        validator_status=validator_status,
        source_witness_type=source_witness_type,
    )


# ---------------------------------------------------------------------------
# Precedence resolution
# ---------------------------------------------------------------------------


def resolve_precedence(
    claims_with_values: Sequence[ClaimPrecedenceInputLike],
    layer: str,
    registry: PrecedenceRegistry,
) -> tuple[str | None, AmbiguousClaimSet | None]:
    """Resolve competing claims for a single projection slot by precedence rules.

    Args:
        claims_with_values: Competing claim values. Tuple inputs are accepted for
            the transition API, but new callers should pass ClaimPrecedenceInput.
        layer: "extraction | substrate" | "correction | adjudication".
        registry: Loaded PrecedenceRegistry.

    Returns:
        (winning_claim_id, None) if a single winner is resolved.
        (None, AmbiguousClaimSet) if still ambiguous after applying rules.
        (None, None) if claims_with_values is empty.
    """
    if not claims_with_values:
        return None, None

    claims = tuple(_claim_precedence_input(item) for item in claims_with_values)

    if len(claims) == 1:
        return claims[0].claim_id, None

    # Collect unique values; if all claims agree, pick first (no real ambiguity)
    values = {claim.value for claim in claims}
    if len(values) == 1:
        return claims[0].claim_id, None

    # Apply layer-specific precedence ordering
    if layer == "extraction":
        def _rank(item: ClaimPrecedenceInput) -> int:
            validator_status = item.validator_status
            try:
                return _EXTRACTION_VALIDATOR_ORDER.index(validator_status)
            except ValueError:
                return len(_EXTRACTION_VALIDATOR_ORDER)

        ranked = sorted(claims, key=_rank)
        best_rank = _rank(ranked[0])
        top_tier = [c for c in ranked if _rank(c) == best_rank]
        if len(top_tier) == 1:
            return top_tier[0].claim_id, None
        # Still ambiguous at same validator rank
        claim_ids = tuple(claim.claim_id for claim in top_tier)
        competing_vals = tuple(claim.value for claim in top_tier)
        return None, AmbiguousClaimSet(
            target_key="",
            competing_claim_ids=claim_ids,
            competing_values=competing_vals,
            layer=layer,
            reason=f"Multiple claims with equal validator_status={ranked[0].validator_status!r}",
        )

    elif layer == "substrate":
        def _swrank(item: ClaimPrecedenceInput) -> int:
            source_witness_type = item.source_witness_type
            try:
                return _SUBSTRATE_WITNESS_ORDER.index(source_witness_type)
            except ValueError:
                return len(_SUBSTRATE_WITNESS_ORDER)

        ranked = sorted(claims, key=_swrank)
        best_rank = _swrank(ranked[0])
        top_tier = [c for c in ranked if _swrank(c) == best_rank]
        if len(top_tier) == 1:
            return top_tier[0].claim_id, None
        claim_ids = tuple(claim.claim_id for claim in top_tier)
        competing_vals = tuple(claim.value for claim in top_tier)
        return None, AmbiguousClaimSet(
            target_key="",
            competing_claim_ids=claim_ids,
            competing_values=competing_vals,
            layer=layer,
            reason=f"Multiple claims with equal source_witness_type={ranked[0].source_witness_type!r}",
        )

    # Correction and adjudication: no auto-resolution (bulk forbidden per §5)
    claim_ids = tuple(claim.claim_id for claim in claims)
    competing_vals = tuple(claim.value for claim in claims)
    return None, AmbiguousClaimSet(
        target_key="",
        competing_claim_ids=claim_ids,
        competing_values=competing_vals,
        layer=layer,
        reason=f"layer={layer!r} does not allow auto-resolution",
    )


# ---------------------------------------------------------------------------
# YAML loader
# ---------------------------------------------------------------------------


def load_precedence_registry(yaml_path: Path) -> PrecedenceRegistry:
    """Load and parse claim_precedence.yaml into a typed PrecedenceRegistry.

    Raises FileNotFoundError if the file does not exist.
    Raises ValueError if the file is malformed or missing required fields.
    """
    if not yaml_path.exists():
        raise FileNotFoundError(
            f"claim_precedence.yaml not found at {yaml_path}. "
            "This file is required for claim composition. "
            "Create it under data/fi/v1/claim_precedence.yaml."
        )

    raw = yaml_path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw)

    if not isinstance(parsed, list):
        raise ValueError(
            f"claim_precedence.yaml must be a YAML list of rule objects, got {type(parsed).__name__!r}"
        )

    rules: list[LayerPrecedenceRule] = []
    for i, item in enumerate(parsed):
        if not isinstance(item, dict):
            raise ValueError(f"Rule at index {i} must be a YAML dict, got {type(item).__name__!r}")
        rule_item: dict[str, str] = {
            str(key): str(value) for key, value in item.items()
        }
        required = ("layer", "rule", "rationale")
        missing = [k for k in required if k not in rule_item]
        if missing:
            raise ValueError(f"Rule at index {i} missing required keys: {missing!r}")
        rules.append(LayerPrecedenceRule(
            layer=rule_item["layer"],
            rule=rule_item["rule"],
            rationale=rule_item["rationale"],
        ))

    return PrecedenceRegistry(
        rules=tuple(rules),
        source_path=str(yaml_path),
    )
