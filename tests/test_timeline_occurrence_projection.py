"""Focused contracts for typed timeline applicability projection."""

from collections.abc import Sequence
from typing import cast

import pytest

from lawvm.core.ir import ScopePredicate
from lawvm.core.timeline_occurrence import _applicability_projection


def test_applicability_projection_preserves_typed_scope_values() -> None:
    predicates = (
        ScopePredicate(
            dimension="territory",
            includes=frozenset({"FI", "SE"}),
        ),
    )

    assert _applicability_projection(predicates) == (
        ("territory", ("FI", "SE")),
    )


def test_applicability_projection_rejects_malformed_predicate() -> None:
    with pytest.raises(TypeError, match="ScopePredicate"):
        _applicability_projection(
            cast(Sequence[ScopePredicate], (object(),))
        )
