"""One topology check per family-assembly computation; receivers stay closed.

``evaluate_transparent_direct_section_family_assembly`` owns one immutable
exact-source topology. It checks that object once and hands the checker-minted
result to the scoped and genesis steps, which accept it only when it checked
exactly that object. The public scoped and genesis checkers take no result and
recompute the topology check for any caller.
"""

import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import replace

import pytest

from lawvm.finland import transparent_direct_section_family_assembly as assembly
from lawvm.finland.base_source_set import (
    BaseSourceRole,
    FinlandBaseSourceReadBinding,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.corpus import get_corpus
from lawvm.finland.enactment_genesis import (
    compute_finland_enactment_genesis,
    make_enactment_genesis_request,
)
from lawvm.finland.enactment_genesis.check import (
    EnactmentGenesisCheckViolation,
    _check_base_elaboration_given_topology_check,
    _check_enactment_genesis_given_topology_check,
    check_finland_enactment_genesis,
)
from lawvm.finland.exact_source_topology import (
    ExactSourceTopologyCheckResult,
    ExactSourceTopologyCheckViolation,
    SourceTopologyOutcome,
    check_finland_exact_source_topology,
    compute_finland_exact_source_topology,
    exact_source_topology_check_violations_for,
    make_exact_source_topology_request,
)
from lawvm.finland.exact_source_topology import check as topology_check_module
from lawvm.finland.scoped_source_legal_topology import (
    ScopedSourceLegalTopologyCheckViolation,
    check_finland_scoped_source_legal_topology,
    compute_finland_scoped_source_legal_topology,
    make_scoped_source_legal_topology_request,
)
from lawvm.finland.scoped_source_legal_topology.check import (
    _check_scoped_source_legal_topology_given_topology_check,
)
from lawvm.finland.source_model import content_digest_witness
from lawvm.finland.transparent_direct_section_family_assembly import (
    TransparentFamilyAdmissionDisposition,
    TransparentFamilyRouteMembership,
    evaluate_transparent_direct_section_family_assembly,
)

_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_TIP = "synthetic_exact_source_topology_check_reuse_v0"
_FORGED_ROOT = "sha256:" + "0" * 64


def _act(*section_numbers: int) -> bytes:
    sections = "".join(
        f'<section eId="s{n}"><num>{n} §</num><content><p>Teksti {n}.</p></content></section>'
        for n in section_numbers
    )
    return (
        f'<akomaNtoso xmlns="{_AKN}"><act><body>'
        f'<hcontainer name="statuteProvisionsWrapper" eId="wrap">{sections}</hcontainer>'
        f"</body></act></akomaNtoso>"
    ).encode()


def _bss(payload: bytes, *, work_id: str, revision_id: str):
    digest = content_digest_witness(payload).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    return compute_finland_base_source_set(
        make_base_source_set_request(
            work_id=work_id,
            tip_pin=_TIP,
            selected_uses=tuple(
                make_selected_base_source_use(
                    role=role,
                    work_id=work_id,
                    revision_id=revision_id,
                    content_digest=digest,
                )
                for role in roles
            ),
            read_bindings=tuple(
                FinlandBaseSourceReadBinding(
                    role=role,
                    expected_digest=digest,
                    observed_digest=digest,
                    abridged_gap_marker_present=False,
                    pairing_group="consolidated_akn",
                )
                for role in roles
            ),
        )
    )


def _topology(payload: bytes, *, work_id: str = "lab/1", revision_id: str = "rev:lab"):
    bss = _bss(payload, work_id=work_id, revision_id=revision_id)
    topology = compute_finland_exact_source_topology(
        make_exact_source_topology_request(
            tip_pin=_TIP,
            bss_computation=bss,
            owned_bytes_by_revision={revision_id: payload},
        )
    )
    assert topology.outcome is SourceTopologyOutcome.PRODUCED
    return bss, topology


def _subject(payload: bytes):
    bss, topology = _topology(payload)
    scoped_request = make_scoped_source_legal_topology_request(
        tip_pin=_TIP, exact_source_topology=topology
    )
    scoped = compute_finland_scoped_source_legal_topology(scoped_request)
    genesis_request = make_enactment_genesis_request(
        tip_pin=_TIP, base_source_set=bss, exact_source_topology=topology
    )
    genesis = compute_finland_enactment_genesis(genesis_request)
    return topology, scoped_request, scoped, genesis_request, genesis


def _count_topology_checks(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """Count every call of the topology checker, whatever binding a caller uses."""
    original = topology_check_module.check_finland_exact_source_topology
    counts: Counter[str] = Counter()

    def counting(*args, **kwargs):
        counts["topology_check"] += 1
        return original(*args, **kwargs)

    for module in tuple(sys.modules.values()):
        if getattr(module, "check_finland_exact_source_topology", None) is original:
            monkeypatch.setattr(module, "check_finland_exact_source_topology", counting)
    return counts


def _steps(scoped_request, scoped, genesis_request, genesis) -> dict[str, Callable]:
    return {
        "scoped": lambda result: _check_scoped_source_legal_topology_given_topology_check(
            scoped_request, scoped, result
        ),
        "base_elaboration": lambda result: _check_base_elaboration_given_topology_check(
            genesis_request, genesis.elaboration, result
        ),
        "genesis": lambda result: _check_enactment_genesis_given_topology_check(
            genesis_request, genesis, result
        ),
    }


def test_result_is_minted_only_by_the_checker_and_has_no_truth_value() -> None:
    _bss_value, topology = _topology(_act(1, 2))
    result = check_finland_exact_source_topology(topology.request, topology)
    assert result.violations == ()
    assert result.computation is topology and result.request is topology.request

    with pytest.raises(TypeError, match="minted only by"):
        ExactSourceTopologyCheckResult(
            request=topology.request,
            computation=topology,
            request_root=topology.request.request_root,
            computation_root=topology.computation_root,
            topology_root=topology.topology_root,
            violations=(),
            _seal=object(),
        )
    # ``replace`` cannot re-mint a result with other violations.
    with pytest.raises(ValueError):
        replace(result, violations=(ExactSourceTopologyCheckViolation.ORDER_MISMATCH,))
    # A result is not a cached boolean.
    with pytest.raises(TypeError, match="no truth value"):
        bool(result)


def test_each_step_refuses_a_result_that_checked_another_subject() -> None:
    topology, scoped_request, scoped, genesis_request, genesis = _subject(_act(1, 2))
    honest = check_finland_exact_source_topology(topology.request, topology)

    # Equal content is not custody: a recomputation of the same request is
    # another object, so its check does not bind to this subject.
    twin = compute_finland_exact_source_topology(topology.request)
    assert twin == topology and twin is not topology
    _other_bss, other = _topology(_act(1, 2, 3), work_id="lab/2", revision_id="rev:lab2")
    foreign_results = {
        "equal_content_twin": check_finland_exact_source_topology(twin.request, twin),
        "other_topology": check_finland_exact_source_topology(other.request, other),
        "checked_against_other_request": check_finland_exact_source_topology(
            other.request, topology
        ),
    }
    assert foreign_results["checked_against_other_request"].violations

    steps = _steps(scoped_request, scoped, genesis_request, genesis)
    for step_name, step in steps.items():
        for foreign in foreign_results.values():
            with pytest.raises(ValueError, match="not bound to this computation"):
                step(foreign)
        # Same-shaped non-result values are refused, including an empty tuple.
        for forged in ((), None):
            with pytest.raises(ValueError, match="not bound to this computation"):
                step(forged)
        assert step(honest) is not None, step_name

    assert exact_source_topology_check_violations_for(honest, topology) == ()
    # The honest steps equal the public recomputing checkers.
    assert steps["scoped"](honest) == check_finland_scoped_source_legal_topology(
        scoped_request, scoped
    )
    assert steps["genesis"](honest) == check_finland_enactment_genesis(
        genesis_request, genesis
    )


def test_public_checkers_recompute_on_a_tampered_topology(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Standalone receivers recompute; the tamper is visible to them."""
    bss, topology = _topology(_act(1, 2))
    tampered = replace(topology, computation_root=_FORGED_ROOT)
    scoped_request = make_scoped_source_legal_topology_request(
        tip_pin=_TIP, exact_source_topology=tampered
    )
    scoped = compute_finland_scoped_source_legal_topology(scoped_request)
    genesis_request = make_enactment_genesis_request(
        tip_pin=_TIP, base_source_set=bss, exact_source_topology=tampered
    )
    genesis = compute_finland_enactment_genesis(genesis_request)
    counts = _count_topology_checks(monkeypatch)

    scoped_check = check_finland_scoped_source_legal_topology(scoped_request, scoped)
    assert counts["topology_check"] == 1
    assert (
        ScopedSourceLegalTopologyCheckViolation.TOPOLOGY_CONTENT_MISMATCH
        in scoped_check.violations
    )

    genesis_violations = check_finland_enactment_genesis(genesis_request, genesis)
    assert counts["topology_check"] == 2
    assert EnactmentGenesisCheckViolation.TOPOLOGY_CHECK_VIOLATION in genesis_violations
    assert (
        ExactSourceTopologyCheckViolation.COMPUTATION_ROOT_MISMATCH in genesis_violations
    )

    # An honest result for the untampered object never stands in for it.
    honest = check_finland_exact_source_topology(topology.request, topology)
    for step in _steps(scoped_request, scoped, genesis_request, genesis).values():
        with pytest.raises(ValueError, match="not bound to this computation"):
            step(honest)


def test_family_assembly_early_return_refuses_on_topology_violations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A topology the checker rejects stops the evaluation before any step."""
    real_compute = assembly.compute_finland_exact_source_topology

    def tampering_compute(request):
        return replace(real_compute(request), computation_root=_FORGED_ROOT)

    def unreachable(*_args, **_kwargs):
        raise AssertionError("a step ran after the topology check refused")

    monkeypatch.setattr(assembly, "compute_finland_exact_source_topology", tampering_compute)
    monkeypatch.setattr(
        assembly, "_check_scoped_source_legal_topology_given_topology_check", unreachable
    )
    monkeypatch.setattr(
        assembly, "_check_enactment_genesis_given_topology_check", unreachable
    )
    counts = _count_topology_checks(monkeypatch)

    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="lab/early", owned_bytes=_act(1, 2)
    )
    assert counts["topology_check"] == 1
    assert evaluation.reason_code == "source_topology_not_produced"
    assert evaluation.route is TransparentFamilyRouteMembership.UNKNOWN
    assert evaluation.admission is TransparentFamilyAdmissionDisposition.UNAVAILABLE
    assert evaluation.selected_legal_state_present is False
    assert (
        ExactSourceTopologyCheckViolation.COMPUTATION_ROOT_MISMATCH
        in evaluation.topology_check_violations
    )
    assert evaluation.scoped_source_legal_topology_outcome is None


def _corpus_bytes(work_id: str) -> bytes:
    owned = get_corpus().read_source(work_id)
    if owned is None:
        pytest.skip(f"corpus source {work_id} unavailable")
    return owned


def test_outside_family_route_checks_topology_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owned = _corpus_bytes("2009/1599")
    counts = _count_topology_checks(monkeypatch)
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2009/1599", owned_bytes=owned
    )
    assert evaluation.route is TransparentFamilyRouteMembership.OUTSIDE_FAMILY
    assert evaluation.scoped_source_legal_topology_check_violations == ()
    assert evaluation.genesis_check_violations == ()
    assert counts["topology_check"] == 1
