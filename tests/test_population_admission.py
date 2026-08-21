"""Tests for ``lawvm.core.population_admission.require_unique_element``."""

from __future__ import annotations

import pytest

from lawvm.core.population_admission import (
    UNIQUE_ELEMENT_RULE_ID,
    require_unique_element,
)


def test_require_unique_element_returns_sole_member() -> None:
    assert require_unique_element(("only",), subject="fixture") == "only"


def test_require_unique_element_rejects_empty() -> None:
    with pytest.raises(ValueError, match="exactly one element; got 0"):
        require_unique_element((), subject="fixture")


def test_require_unique_element_rejects_multi_valued() -> None:
    with pytest.raises(ValueError, match="exactly one element; got 2"):
        require_unique_element(("a", "b"), subject="fixture")


def test_require_unique_element_embeds_rule_id() -> None:
    with pytest.raises(ValueError, match=UNIQUE_ELEMENT_RULE_ID):
        require_unique_element([], subject="fixture")
