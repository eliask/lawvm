"""Frame-stack reservation: transparent to callers, removes chunk thrash.

The fault-count comparison runs in fresh interpreters. The test process itself
runs under the reservation (``tests/conftest.py``), so it cannot host the
unreserved control.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from lawvm.runtime_frame_reserve import run_with_reserved_frame_stack

# Recursion that oscillates across the 16 KiB data-stack chunk boundary: each
# call of f(DEPTH) pushes and pops enough frames to map and unmap a chunk.
_OSCILLATION_PROBE = """
import resource, sys
from lawvm.runtime_frame_reserve import run_with_reserved_frame_stack

def f(n):
    return f(n - 1) if n else 0

def work():
    for _ in range(5000):
        f(200)

reserved = sys.argv[1] == "reserved"
before = resource.getrusage(resource.RUSAGE_SELF).ru_minflt
if reserved:
    run_with_reserved_frame_stack(work)
else:
    work()
print(resource.getrusage(resource.RUSAGE_SELF).ru_minflt - before)
"""


def _minor_faults(mode: str) -> int:
    done = subprocess.run(
        [sys.executable, "-c", _OSCILLATION_PROBE, mode],
        capture_output=True,
        text=True,
        check=True,
    )
    return int(done.stdout)


def test_reservation_removes_chunk_thrash_faults() -> None:
    control = _minor_faults("plain")
    reserved = _minor_faults("reserved")
    # Measured: control ~10,000 (two faults per oscillation), reserved < 50.
    assert control > 2_000, "control no longer thrashes; the premise of the reservation changed"
    assert reserved < control // 10


def test_passes_arguments_and_return_value_through() -> None:
    def fn(a: int, b: int, *, scale: int) -> tuple[int, int]:
        return (a + b) * scale, scale

    assert run_with_reserved_frame_stack(fn, 1, 2, scale=10) == (30, 10)
    assert run_with_reserved_frame_stack(lambda: None) is None


def test_propagates_the_original_exception_object() -> None:
    boom = ValueError("original")

    def fn() -> None:
        raise boom

    with pytest.raises(ValueError) as info:
        run_with_reserved_frame_stack(fn)
    assert info.value is boom


def test_recursion_limit_is_unchanged() -> None:
    limit = sys.getrecursionlimit()

    def depth_reached() -> int:
        reached = 0

        def probe(n: int) -> None:
            nonlocal reached
            reached = n
            probe(n + 1)

        with pytest.raises(RecursionError):
            probe(0)
        return reached

    plain = depth_reached()
    reserved = run_with_reserved_frame_stack(depth_reached)
    assert sys.getrecursionlimit() == limit
    # The wrapper adds two Python frames; the limit still bites at the same depth.
    assert abs(plain - reserved) <= 4
