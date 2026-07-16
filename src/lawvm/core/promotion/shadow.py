"""Shadow promotion accounting — the production projection that makes every op
visibly permit-incomplete before the promotion chain is wired into apply.

This is the observation-only side of ``notes/PROMOTION_CHAIN_AUTHORIZATION_SUBJECT.md``
§8 step 1:
*every operation is visibly permit-incomplete before any strict write.* It does NOT
gate anything and it mints NO authority — it emits a typed ``ShadowPromotionAccount``
that names exactly which promotion-chain links a given operation is missing.

At D0 a live FI operation carries at most transitional ``op_id``-level
``ExecutionAuthorization`` (see ``core/execution_authorization.py`` +
``finland/apply_resolved_op.py``): none of the promotion-chain carriers exist for
it, so every link is missing and no ``PromotionDossier`` can even be built. This
projection states that honestly rather than letting ``op_id`` authorization look
like promotion. It emits no ``FINDING_REGISTRY`` code — the account is a typed
residual object, not a blocking finding (blocking findings arrive with strict
enforcement in T2).
"""

from __future__ import annotations

from dataclasses import dataclass

from lawvm.core.promotion.hashing import content_hash

# The ordered promotion-chain links a complete permit requires.
REQUIRED_LINKS: tuple[str, ...] = (
    "source_witness_set",
    "candidate_set",
    "candidate_claim",
    "authorization_assessment",
    "dry_run_transition_proof",
    "adjudication_decision",
    "promotion_dossier",
    "execution_permit",
)

_D_SHADOW = "promotion.shadow_account.v1"


@dataclass(frozen=True, slots=True)
class ShadowPromotionAccount:
    """A non-authority projection of how far an operation is from a mintable permit.

    ``permit_complete`` is always ``False`` at D0: no operation has a real permit
    until the chain (carriers -> verifier -> dry-run -> minter) is wired into apply.
    The point is that this is stated per-op, typed, and visible — not silently
    assumed away.
    """

    op_id: str
    authorization_rule_id: str
    present_links: tuple[str, ...]
    missing_links: tuple[str, ...]
    permit_incomplete_reason: str
    account_root: str = ""

    def __post_init__(self) -> None:
        if not self.op_id:
            raise ValueError("ShadowPromotionAccount.op_id must be non-empty")
        # present/missing must partition REQUIRED_LINKS exactly (total accounting).
        both = set(self.present_links) | set(self.missing_links)
        if both != set(REQUIRED_LINKS) or (set(self.present_links) & set(self.missing_links)):
            raise ValueError(
                "ShadowPromotionAccount present/missing links must partition REQUIRED_LINKS"
            )
        object.__setattr__(
            self,
            "account_root",
            content_hash(
                _D_SHADOW,
                {
                    "op_id": self.op_id,
                    "authorization_rule_id": self.authorization_rule_id,
                    "present_links": sorted(self.present_links),
                    "missing_links": sorted(self.missing_links),
                    "permit_incomplete_reason": self.permit_incomplete_reason,
                },
            ),
        )

    @property
    def permit_complete(self) -> bool:
        return not self.missing_links


def shadow_account_for_authorization(
    *, op_id: str, authorization_rule_id: str = ""
) -> ShadowPromotionAccount:
    """Project the promotion-completeness of an op that carries (at most) op_id-level authorization.

    At D0 this is the honest floor: transitional ``op_id`` authorization binds NONE
    of the promotion-chain links, so every link is missing and no dossier exists.
    Returns a typed account, never raises on a "normal" incomplete op — incompleteness
    is the expected, accounted state, not an error.
    """
    if not op_id:
        raise ValueError("shadow_account_for_authorization requires a non-empty op_id")
    return ShadowPromotionAccount(
        op_id=op_id,
        authorization_rule_id=authorization_rule_id,
        present_links=(),
        missing_links=REQUIRED_LINKS,
        permit_incomplete_reason=(
            "no_promotion_dossier: operation carries at most transitional op_id-level "
            "ExecutionAuthorization; no promotion-chain carrier is bound, so no permit is mintable"
        ),
    )
