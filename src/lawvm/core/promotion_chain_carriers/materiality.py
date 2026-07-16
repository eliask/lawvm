"""Shared operation-materiality canonicalizer.

Both :class:`CandidateRecord` (in a pre-claim :class:`CandidateSet`) and
:class:`CandidateClaim` commit to the *same* operation materiality. This module
owns the single canonical body so the two carriers cannot drift: a selected
candidate's materiality commitment is byte-identical to the claim later minted
from it (sol permit design 2026-07-16 §4.2 — "extract the current
operation-materiality canonicalizer ... and make both call it").

The body is a pure function of already-normalized primitives. Callers normalize
their fields with the shared :mod:`hashing` helpers *before* calling in, so equal
normalized inputs always yield equal bytes.
"""

from __future__ import annotations

from .hashing import JsonValue
from .types import EffectiveTimeScope, PayloadMaterialityKind


def operation_materiality_body(
    *,
    candidate_id: str,
    action_family: str,
    target_address: tuple[tuple[str, str], ...],
    target_region_commitment: str,
    payload_materiality_kind: PayloadMaterialityKind,
    payload_materiality_commitment: str,
    effective_time_scope: EffectiveTimeScope,
    extent_commitment: str,
    branch_id: str,
    authority_regime: str,
    jurisdiction: str,
    expected_migration_paths: tuple[str, ...],
    expected_recovery_paths: tuple[str, ...],
    expected_editorial_projection_paths: tuple[str, ...],
) -> dict[str, JsonValue]:
    """Return the canonical operation-materiality body for content addressing.

    The field set and shapes are frozen: any change here changes both the
    candidate-record and candidate-claim materiality commitments in lock-step,
    which is exactly the property that lets a verifier prove the selected claim
    did not silently change materiality after the candidate set was closed.
    """

    return {
        "candidate_id": candidate_id,
        "action_family": action_family,
        "target_address": [list(pair) for pair in target_address],
        "target_region_commitment": target_region_commitment,
        "payload_materiality_kind": payload_materiality_kind.value,
        "payload_materiality_commitment": payload_materiality_commitment,
        "effective_time_scope": effective_time_scope.to_canonical_dict(),
        "extent_commitment": extent_commitment,
        "branch_id": branch_id,
        "authority_regime": authority_regime,
        "jurisdiction": jurisdiction,
        "expected_migration_paths": list(expected_migration_paths),
        "expected_recovery_paths": list(expected_recovery_paths),
        "expected_editorial_projection_paths": list(
            expected_editorial_projection_paths
        ),
    }
