"""Neutral sibling-placement carrier for structural INSERT operations.

The canonical-intent algebra has long carried insertion order, but the
shared ``LegalOperation`` waist did not.  Keeping the enum in this leaf module
lets both layers use the same closed type without importing one semantic layer
through the other (``canonical_intent`` imports ``ir``).  A value here is a
placement instruction, not a source-language claim; frontends still have to
prove the relation before minting an operation.
"""

from enum import StrEnum


class InsertOrder(StrEnum):
    """Where an inserted node is placed relative to its typed anchor."""

    SORTED_FAMILY = "sorted_family"
    BEFORE_ANCHOR = "before_anchor"
    AFTER_ANCHOR = "after_anchor"
