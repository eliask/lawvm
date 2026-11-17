"""Complexity-class guard: exact source-topology region derivation is linear.

The producer and the independent checker each derive the innermost enclosing
carrier region for every unit. A per-unit ancestor search over all carriers is
quadratic in the number of units on documents with many carriers (the original
enactment of 2009/1599 has ~13.7k units). These tests count iterator starts
over a synthetic many-carrier tree, so the budget is a visit count,
not wall-clock time.
"""

import dis
import sys
from dataclasses import replace
from unittest.mock import patch

import pytest

from lawvm.finland.exact_source_topology import (
    SourcePopulationChannel,
    SourceRegionKind,
    SourceTopologyOutcome,
    admit_finland_frozen_source_syntax,
    check_finland_exact_source_topology,
)
from lawvm.finland.exact_source_topology.check import _checker_partition
from lawvm.finland.exact_source_topology import check as checker
from lawvm.finland.exact_source_topology.compute import _partition_revision
from lawvm.finland.exact_source_topology.population import SourcePopulationPartition
from lawvm.finland.exact_source_topology.syntax import (
    FinlandFrozenSourceSyntax,
)
from tests.test_fi_exact_source_topology import _AKN, _bss_and_topology

_BODIES = 40
_SECTIONS_PER_REGION = 40


def _many_carrier_payload() -> bytes:
    """Sibling bodies, each holding sections plus a nested attachments carrier."""
    bodies = []
    for body in range(_BODIES):
        direct = "".join(
            f'<section eId="b{body}s{index}"><num/></section>'
            for index in range(_SECTIONS_PER_REGION)
        )
        nested = "".join(
            f'<section eId="a{body}s{index}"><num/></section>'
            for index in range(_SECTIONS_PER_REGION)
        )
        # A section after the nested carrier, inside the same body: it is BODY
        # again, so the walk must not leak the nested carrier's region.
        tail = f'<section eId="bTail{body}"><num/></section>'
        bodies.append(f"<body>{direct}<attachments>{nested}</attachments>{tail}</body>")
    # A non-carrier element after the bodies, directly under the act.
    return (
        f'<akomaNtoso xmlns="{_AKN}"><act>{"".join(bodies)}'
        '<preface eId="actTail"/></act></akomaNtoso>'
    ).encode()


def _counting_syntax(payload: bytes) -> tuple[FinlandFrozenSourceSyntax, int]:
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.syntax is not None
    syntax = admission.syntax
    assert syntax.document_element is not None
    return syntax, syntax.unit_count


def _iterations_for(partition_fn) -> tuple[int, SourcePopulationPartition, int]:  # type: ignore[no-untyped-def]
    syntax, unit_count = _counting_syntax(_many_carrier_payload())
    # Constructor admission requires exact tuples. Observe iterator starts in
    # the real partition code, including re-iteration of cached child tuples.
    iterations = 0
    iteration_offsets = {}

    def trace(frame, event, arg):
        nonlocal iterations
        code = frame.f_code
        if code.co_filename != partition_fn.__code__.co_filename:
            return None
        if event == "call":
            if code not in iteration_offsets:
                iteration_offsets[code] = {
                    instruction.offset for instruction in dis.get_instructions(code)
                    if instruction.opname == "GET_ITER"
                }
            frame.f_trace_opcodes = True
            frame.f_trace_lines = False
        elif event == "opcode" and frame.f_lasti in iteration_offsets[code]:
            iterations += 1
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        partition = partition_fn(revision_id="rev:lab", syntax=syntax)
    finally:
        sys.settrace(previous)
    return iterations, partition, unit_count


def test_producer_region_derivation_is_linear_in_units() -> None:
    iterations, partition, unit_count = _iterations_for(_partition_revision)
    assert unit_count > 3000
    assert iterations >= _BODIES * (2 * _SECTIONS_PER_REGION + 1)
    # One walk visits each unit's child tuple once; a per-unit ancestor search
    # over the carriers costs on the order of unit_count * carriers.
    assert iterations <= 2 * unit_count
    assert partition.partition_complete


def test_checker_region_derivation_is_linear_in_units() -> None:
    iterations, partition, unit_count = _iterations_for(_checker_partition)
    assert unit_count > 3000
    assert iterations >= _BODIES * (2 * _SECTIONS_PER_REGION + 1)
    assert iterations <= 2 * unit_count
    assert partition.partition_complete


def _assert_region_expectations(occurrences) -> None:  # type: ignore[no-untyped-def]
    sections = [row for row in occurrences if row.local_name == "section"]
    assert len(sections) == _BODIES * (2 * _SECTIONS_PER_REGION + 1)
    for row in sections:
        assert row.channel is SourcePopulationChannel.IN_POPULATION
        assert row.source_eid is not None
        expected = (
            SourceRegionKind.BODY
            if row.source_eid.startswith("b")
            else SourceRegionKind.ATTACHMENTS
        )
        assert row.region is expected, row.source_eid
    assert sum(row.source_eid.startswith("bTail") for row in sections) == _BODIES
    (act_tail,) = [row for row in occurrences if row.source_eid == "actTail"]
    assert act_tail.region is SourceRegionKind.OUTSIDE_DECLARED_SCOPE
    assert act_tail.channel is SourcePopulationChannel.OUT_OF_POPULATION
    by_id = {row.occurrence_id: row for row in occurrences}
    for row in occurrences:
        if row.local_name == "num":
            parent = by_id[row.parent_occurrence_id]
            assert row.region is parent.region


def test_many_carrier_regions_are_innermost_and_checked() -> None:
    payload = _many_carrier_payload()
    request, computation = _bss_and_topology(payload)
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    assert check_finland_exact_source_topology(request, computation).violations == ()
    (attempt,) = computation.account.attempts
    _assert_region_expectations(attempt.occurrences)


def test_checker_partition_regions_after_nested_carrier() -> None:
    syntax, _ = _counting_syntax(_many_carrier_payload())
    partition = _checker_partition(revision_id="rev:lab", syntax=syntax)
    _assert_region_expectations(partition.occurrences)


def test_checker_freezes_each_revision_once_with_no_cross_check_reuse() -> None:
    request, computation = _bss_and_topology(_many_carrier_payload())
    with patch.object(
        checker,
        "admit_finland_frozen_source_syntax",
        wraps=checker.admit_finland_frozen_source_syntax,
    ) as freeze:
        assert checker.check_finland_exact_source_topology(request, computation).violations == ()
        assert freeze.call_count == 1
        assert checker.check_finland_exact_source_topology(request, computation).violations == ()
        assert freeze.call_count == 2


def test_checker_rejects_corrupt_root_on_the_same_freshly_frozen_syntax(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request, computation = _bss_and_topology(_many_carrier_payload())
    actual_freeze = checker.admit_finland_frozen_source_syntax

    def freeze_with_corrupt_root(owned_bytes: bytes, *, parser_freeze_policy_id: str):
        admission = actual_freeze(
            owned_bytes, parser_freeze_policy_id=parser_freeze_policy_id
        )
        assert admission.syntax is not None
        return replace(
            admission,
            syntax=replace(admission.syntax, syntax_root="sha256:" + "0" * 64),
        )

    monkeypatch.setattr(checker, "admit_finland_frozen_source_syntax", freeze_with_corrupt_root)
    violations = checker.check_finland_exact_source_topology(request, computation).violations
    assert checker.ExactSourceTopologyCheckViolation.SYNTAX_ROOT_MISMATCH in violations
    assert checker.ExactSourceTopologyCheckViolation.REFREEZE_MISMATCH in violations
