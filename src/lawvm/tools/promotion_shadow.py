"""``lawvm promotion-shadow`` — operator projection of promotion-chain completeness.

Shows, for a given operation, exactly which promotion-chain links it is missing
(``core/promotion/shadow.py``). This is an OBSERVATION-ONLY projection: it mints
no authority, gates nothing, and asserts no legal state. Its whole job is to make
the north-star milestone visible — *every operation is permit-incomplete before
the promotion chain is wired into apply* — instead of letting transitional
``op_id`` authorization masquerade as promotion.

This module is the production consumer that keeps ``lawvm.core.promotion`` live.
"""

from __future__ import annotations

import argparse
import json

from lawvm.core.promotion.shadow import (
    ShadowPromotionAccount,
    shadow_account_for_authorization,
)


def _account_to_jsonable(account: ShadowPromotionAccount) -> dict[str, object]:
    return {
        "schema": "lawvm.promotion_shadow_account.v1",
        "authority": "projection_only__not_replay_authority",
        "op_id": account.op_id,
        "authorization_rule_id": account.authorization_rule_id,
        "permit_complete": account.permit_complete,
        "present_links": list(account.present_links),
        "missing_links": list(account.missing_links),
        "permit_incomplete_reason": account.permit_incomplete_reason,
        "account_root": account.account_root,
    }


def main(args: argparse.Namespace) -> int:
    account = shadow_account_for_authorization(
        op_id=args.op_id,
        authorization_rule_id=getattr(args, "authorization_rule_id", "") or "",
    )
    if getattr(args, "json", False):
        print(json.dumps(_account_to_jsonable(account), indent=2, ensure_ascii=True))
        return 0
    print(f"op_id:               {account.op_id}")
    print(f"authorization_rule:  {account.authorization_rule_id or '(none)'}")
    print(f"permit_complete:     {account.permit_complete}")
    print(f"present_links:       {', '.join(account.present_links) or '(none)'}")
    print(f"missing_links:       {', '.join(account.missing_links)}")
    print(f"reason:              {account.permit_incomplete_reason}")
    print(f"account_root:        {account.account_root}")
    print("NOTE: projection only — not replay authority, no legal state asserted.")
    return 0
