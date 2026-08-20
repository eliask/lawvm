from dataclasses import dataclass

import pytest

from lawvm.finland.fi_validation_traversal import (
    deduplicate_nested_validation,
    validation_traversal_boundary,
)

@dataclass(slots=True)
class _Probe:
    value: int
    child: _Probe | None = None
    calls: int = 0

    @deduplicate_nested_validation
    def recompute_validation(self) -> int:
        self.calls += 1
        if self.value < 0:
            raise ValueError("negative probe value")
        if self.child is not None:
            return self.value + self.child.recompute_validation()
        return self.value


def test_nested_validation_reuses_one_exact_object_only_within_call() -> None:
    shared = _Probe(2)
    left = _Probe(3, child=shared)
    right = _Probe(5, child=shared)

    @deduplicate_nested_validation
    def validate_pair(_carrier: object) -> int:
        return left.recompute_validation() + right.recompute_validation()

    assert validate_pair(object()) == 12
    assert shared.calls == 1
    assert validate_pair(object()) == 12
    assert shared.calls == 2


def test_failed_or_prior_validation_is_never_reused_by_later_call() -> None:
    probe = _Probe(-1)
    with pytest.raises(ValueError, match="negative probe value"):
        probe.recompute_validation()
    probe.value = 4
    assert probe.recompute_validation() == 4
    assert probe.calls == 2
    probe.value = -2
    with pytest.raises(ValueError, match="negative probe value"):
        probe.recompute_validation()
    assert probe.calls == 3


def test_distinct_validators_for_same_object_both_execute() -> None:
    calls: list[str] = []

    @deduplicate_nested_validation
    def first(carrier: object) -> str:
        calls.append("first")
        return type(carrier).__name__

    @deduplicate_nested_validation
    def second(carrier: object) -> str:
        calls.append("second")
        return type(carrier).__name__

    @deduplicate_nested_validation
    def both(carrier: object) -> tuple[str, str]:
        return first(carrier), second(carrier)

    shared = object()
    assert both(shared) == ("object", "object")
    assert calls == ["first", "second"]


def test_pure_boundary_shares_nested_validation_then_discards_it() -> None:
    probe = _Probe(3)

    @validation_traversal_boundary
    def validate_twice() -> tuple[int, int]:
        return probe.recompute_validation(), probe.recompute_validation()

    assert validate_twice() == (3, 3)
    assert probe.calls == 1
    probe.value = 4
    assert validate_twice() == (4, 4)
    assert probe.calls == 2


def test_failed_nested_validation_can_retry_in_same_traversal() -> None:
    probe = _Probe(-1)

    @deduplicate_nested_validation
    def retry(_carrier: object) -> int:
        with pytest.raises(ValueError, match="negative probe value"):
            probe.recompute_validation()
        probe.value = 7
        return probe.recompute_validation()

    assert retry(object()) == 7
    assert probe.calls == 2


def test_validation_cycle_fails_loudly() -> None:
    probe = _Probe(1)
    probe.child = probe
    with pytest.raises(ValueError, match="cyclic Finland pilot validation graph"):
        probe.recompute_validation()
