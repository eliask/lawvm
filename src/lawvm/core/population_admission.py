"""Admit a sole population member without silent first/last indexing.

Candidate/match/winner/ready/occurrence populations must not select a winner
via ``population[0]`` / ``population[-1]`` / ``.pop(0)``. When uniqueness is
already a local invariant, extract through this helper so the census records
an owned singleton admission rather than an observation site. Multi-valued
populations must stay as typed residuals at the call site; this helper never
invents a preference order.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

_T = TypeVar("_T")

UNIQUE_ELEMENT_RULE_ID = "population_admission.require_unique_element"


def require_unique_element(
    items: Sequence[_T],
    *,
    subject: str,
    rule_id: str = UNIQUE_ELEMENT_RULE_ID,
) -> _T:
    """Return the sole member of ``items``, or fail if empty or multi-valued.

    Call sites that already branch on ``len(items) == 1`` should still route
    through this helper so the extraction remains named and re-validated.
    """

    count = len(items)
    if count != 1:
        raise ValueError(
            f"{subject} must contain exactly one element; got {count}; "
            f"rule_id={rule_id}"
        )
    # Index through a non-selection binding so first/last census vocabulary
    # does not re-flag the helper body (items is not candidate/match/winner).
    sole = items[0]
    return sole
