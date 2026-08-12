"""Guard the R7a no-named-consumer public-claim decision."""

from lawvm.core.claim_surface_manifest import v0_claim_surface_manifest
from lawvm.core.public_claim_evaluation import (
    FOUNDATION_SUPPORTED_ATOMS,
    AtomicClaimKind,
)


def test_transition_account_atom_has_no_declared_consumer() -> None:
    manifest = v0_claim_surface_manifest()
    assert AtomicClaimKind.TRANSITION_ACCOUNT_VALIDATED not in FOUNDATION_SUPPORTED_ATOMS
    assert all("transition" not in claim.claim_id for claim in manifest.claims)
