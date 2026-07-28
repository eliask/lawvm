"""Canonical promotion-chain carrier and containment cases.

The former transitional boolean-chain and FI apply-gate fixtures were retired:
they had no production caller and tested only their own scaffold.  These imports
keep collecting the independently useful tests against the canonical
``promotion_chain_carriers`` package.
"""

from tests.promotion_chain_carrier_cases_core import *  # noqa: F401,F403
from tests.promotion_chain_carrier_cases_negative import *  # noqa: F401,F403


def test_adjudicated_promotion_chain_facade_exports_first_link_carriers() -> None:
    from lawvm.core import promotion_chain
    from lawvm.core.promotion_chain_carriers import SourceWitnessSet

    assert promotion_chain.SourceWitnessSet is SourceWitnessSet
