"""Canonical promotion-chain carrier and containment cases.

The former transitional boolean-chain and FI apply-gate fixtures were retired:
they had no production caller and tested only their own scaffold.  These imports
keep collecting the independently useful tests against the canonical
``promotion_chain_carriers`` package. The former ``promotion_chain`` re-export
facade was retired; callers import carriers directly.
"""

from tests.promotion_chain_carrier_cases_core import *  # noqa: F401,F403
from tests.promotion_chain_carrier_cases_negative import *  # noqa: F401,F403
