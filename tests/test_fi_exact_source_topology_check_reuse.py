"""One check per subject inside a family-assembly computation; receivers stay closed.

``evaluate_transparent_direct_section_family_assembly`` and the
source-completeness computation each own one immutable exact-source topology
and one genesis computation. Each is checked once; the checker-minted result
goes to the scoped, genesis, composition and original-consumption steps, which
accept it only when it checked exactly that object. The public checkers and
receivers take no result and recompute for any caller.
"""

import copy
import pickle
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
from lawvm.finland.enactment_genesis import check as genesis_check_module
from lawvm.finland.enactment_genesis.body_fragment_composition import (
    _check_body_fragment_composition_given_genesis_check,
    _compute_body_fragment_composition_given_genesis_check,
    check_finland_body_fragment_composition,
    compute_finland_body_fragment_composition,
)
from lawvm.finland.enactment_genesis.check import (
    EnactmentGenesisCheckResult,
    EnactmentGenesisCheckViolation,
    _check_base_elaboration_given_topology_check,
    _check_enactment_genesis_given_topology_check,
    check_finland_enactment_genesis,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalWithholdReason,
    _consume_whole_work_original_given_genesis_check,
    consume_whole_work_original,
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
    with pytest.raises(TypeError, match="InitVar"):
        replace(result, violations=(ExactSourceTopologyCheckViolation.ORDER_MISMATCH,))
    # A result is not a cached boolean.
    with pytest.raises(TypeError, match="no truth value"):
        bool(result)


@pytest.fixture(params=("topology", "genesis"))
def checked_result(
    request: pytest.FixtureRequest,
) -> ExactSourceTopologyCheckResult | EnactmentGenesisCheckResult:
    topology, _scoped_request, _scoped, genesis_request, genesis = _subject(_act(1, 2))
    topology_result = check_finland_exact_source_topology(topology.request, topology)
    if request.param == "topology":
        return topology_result
    return _check_enactment_genesis_given_topology_check(
        genesis_request, genesis, topology_result
    )


@pytest.mark.parametrize("cloning", (copy.copy, copy.deepcopy), ids=("copy", "deepcopy"))
def test_check_result_refuses_copy(
    checked_result: ExactSourceTopologyCheckResult | EnactmentGenesisCheckResult,
    cloning: Callable,
) -> None:
    with pytest.raises(TypeError, match=f"{type(checked_result).__name__}.*recompute the checker"):
        cloning(checked_result)


def test_check_result_refuses_deepcopy_with_its_subjects(
    checked_result: ExactSourceTopologyCheckResult | EnactmentGenesisCheckResult,
) -> None:
    # Visit the subjects first so deepcopy has already memoized their clones.
    graph = (checked_result.request, checked_result.computation, checked_result)
    with pytest.raises(TypeError, match=f"{type(checked_result).__name__}.*recompute the checker"):
        copy.deepcopy(graph)


@pytest.mark.parametrize("protocol", range(pickle.HIGHEST_PROTOCOL + 1))
def test_check_result_refuses_pickle_with_or_without_its_subjects(
    checked_result: ExactSourceTopologyCheckResult | EnactmentGenesisCheckResult,
    protocol: int,
) -> None:
    for value in (
        checked_result,
        (checked_result.request, checked_result.computation, checked_result),
    ):
        with pytest.raises(TypeError, match=f"{type(checked_result).__name__}.*recompute the checker"):
            pickle.dumps(value, protocol=protocol)


def test_check_result_refuses_direct_reduction(
    checked_result: ExactSourceTopologyCheckResult | EnactmentGenesisCheckResult,
) -> None:
    with pytest.raises(TypeError, match=f"{type(checked_result).__name__}.*recompute the checker"):
        checked_result.__reduce__()
    for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
        with pytest.raises(TypeError, match=f"{type(checked_result).__name__}.*recompute the checker"):
            checked_result.__reduce_ex__(protocol)


@pytest.mark.parametrize("carrier", ("topology", "genesis"))
@pytest.mark.parametrize("cloning", ("deepcopy", "pickle"))
def test_copied_checks_cannot_reach_consumers(
    monkeypatch: pytest.MonkeyPatch, carrier: str, cloning: str,
) -> None:
    """CR-1: the reviewer's copied 2023/127 graph stops before consumption."""
    bss, topology = _topology(
        _corpus_bytes("2023/127"), work_id="2023/127", revision_id="rev:copy-custody-probe"
    )
    genesis_request = make_enactment_genesis_request(
        tip_pin=_TIP, base_source_set=bss, exact_source_topology=topology
    )
    genesis = compute_finland_enactment_genesis(genesis_request)
    topology_result = check_finland_exact_source_topology(topology.request, topology)
    genesis_result = _check_enactment_genesis_given_topology_check(
        genesis_request, genesis, topology_result
    )
    assert topology_result.violations == genesis_result.violations == ()

    # Honest objects still reach the private production consumers.
    scoped_request = make_scoped_source_legal_topology_request(
        tip_pin=_TIP, exact_source_topology=topology
    )
    scoped = compute_finland_scoped_source_legal_topology(scoped_request)
    assert _check_scoped_source_legal_topology_given_topology_check(
        scoped_request, scoped, topology_result
    ).violations == ()
    original = _consume_whole_work_original_given_genesis_check(genesis, genesis_result)
    assert original.consumption_status == "consumed"
    assert original == consume_whole_work_original(genesis)

    result = topology_result if carrier == "topology" else genesis_result
    topology_counts = _count_topology_checks(monkeypatch)
    genesis_counts = _count_genesis_checks(monkeypatch)
    reached_step = False
    with pytest.raises(TypeError, match=f"{type(result).__name__}.*recompute the checker"):
        cloned = (
            copy.deepcopy(result)
            if cloning == "deepcopy"
            else pickle.loads(pickle.dumps(result))
        )
        reached_step = True
        if carrier == "topology":
            cloned_request = make_scoped_source_legal_topology_request(
                tip_pin=_TIP, exact_source_topology=cloned.computation
            )
            cloned_scoped = compute_finland_scoped_source_legal_topology(cloned_request)
            _check_scoped_source_legal_topology_given_topology_check(
                cloned_request, cloned_scoped, cloned
            )
        else:
            _consume_whole_work_original_given_genesis_check(cloned.computation, cloned)
    assert reached_step is False
    assert topology_counts["topology_check"] == genesis_counts["genesis_check"] == 0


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
    assert steps["genesis"](honest).violations == check_finland_enactment_genesis(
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


def _count_genesis_checks(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """Count every genesis check: the public checker and family steps share this step."""
    original = genesis_check_module._check_enactment_genesis_given_topology_check
    counts: Counter[str] = Counter()

    def counting(*args, **kwargs):
        counts["genesis_check"] += 1
        return original(*args, **kwargs)

    for module in tuple(sys.modules.values()):
        if getattr(module, "_check_enactment_genesis_given_topology_check", None) is original:
            monkeypatch.setattr(
                module, "_check_enactment_genesis_given_topology_check", counting
            )
    return counts


def test_genesis_result_is_minted_only_by_the_checker() -> None:
    topology, _scoped_request, _scoped, genesis_request, genesis = _subject(_act(1, 2))
    result = _check_enactment_genesis_given_topology_check(
        genesis_request,
        genesis,
        check_finland_exact_source_topology(topology.request, topology),
    )
    assert result.violations == check_finland_enactment_genesis(genesis_request, genesis)
    with pytest.raises(TypeError, match="minted only by"):
        EnactmentGenesisCheckResult(
            request=genesis_request,
            computation=genesis,
            request_root=genesis_request.request_root,
            claim_root=genesis.claim_root,
            violations=(),
            _seal=object(),
        )
    with pytest.raises(TypeError, match="InitVar"):
        replace(result, violations=())
    with pytest.raises(TypeError, match="no truth value"):
        bool(result)


def test_composition_steps_refuse_a_genesis_result_for_another_subject() -> None:
    topology, _scoped_request, _scoped, genesis_request, genesis = _subject(_act(1, 2))
    topology_check = check_finland_exact_source_topology(topology.request, topology)
    honest = _check_enactment_genesis_given_topology_check(
        genesis_request, genesis, topology_check
    )
    composition = _compute_body_fragment_composition_given_genesis_check(
        genesis_request, genesis, honest
    )
    # The bound steps agree with the public recomputing entries.
    assert composition == compute_finland_body_fragment_composition(
        genesis_request, observation_genesis=genesis
    )
    assert _check_body_fragment_composition_given_genesis_check(
        genesis_request, composition, honest
    ) == check_finland_body_fragment_composition(genesis_request, composition)
    assert _consume_whole_work_original_given_genesis_check(
        genesis, honest
    ) == consume_whole_work_original(genesis)

    # Equal content is not custody: a recomputed twin's check does not bind.
    twin = compute_finland_enactment_genesis(genesis_request)
    assert twin == genesis and twin is not genesis
    foreign = _check_enactment_genesis_given_topology_check(
        genesis_request, twin, topology_check
    )
    steps = (
        lambda result: _compute_body_fragment_composition_given_genesis_check(
            genesis_request, genesis, result
        ),
        lambda result: _check_body_fragment_composition_given_genesis_check(
            genesis_request, composition, result
        ),
        lambda result: _consume_whole_work_original_given_genesis_check(genesis, result),
    )
    for result in (foreign, (), None):
        for step in steps:
            with pytest.raises(ValueError, match="not bound to this computation"):
                step(result)


def test_public_genesis_receivers_recompute_on_a_tampered_genesis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    topology, _scoped_request, _scoped, genesis_request, genesis = _subject(_act(1, 2))
    honest = _check_enactment_genesis_given_topology_check(
        genesis_request,
        genesis,
        check_finland_exact_source_topology(topology.request, topology),
    )
    assert honest.violations == ()
    tampered = replace(genesis, claim_root=_FORGED_ROOT)
    counts = _count_genesis_checks(monkeypatch)

    assert check_finland_enactment_genesis(genesis_request, tampered)
    assert counts["genesis_check"] == 1
    received = consume_whole_work_original(tampered)
    assert counts["genesis_check"] == 2
    assert received.withhold_reason is WholeWorkOriginalWithholdReason.CHECK_REFUSED
    # The honest result for the untampered object never stands in for it.
    with pytest.raises(ValueError, match="not bound to this computation"):
        _consume_whole_work_original_given_genesis_check(tampered, honest)


def test_in_family_route_checks_each_subject_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2023/127: the family evaluation checks its own topology and genesis once.

    The evaluation re-enters through the source-completeness owner for each of
    its four claimed grids. Each re-entry builds its own subjects: the
    completeness computation (one topology, one genesis check), its nested
    family evaluation (one and one), and the claim source binding, which checks
    the claim request's topology (one topology check). Before the bound steps
    the same evaluation made 32 genesis checks.
    """
    owned = _corpus_bytes("2023/127")
    topology_counts = _count_topology_checks(monkeypatch)
    genesis_counts = _count_genesis_checks(monkeypatch)
    evaluation = evaluate_transparent_direct_section_family_assembly(
        work_id="2023/127", owned_bytes=owned
    )
    assert evaluation.route is TransparentFamilyRouteMembership.IN_FAMILY
    assert evaluation.genesis_check_violations == ()
    assert evaluation.composition_check_violations == ()
    outer = (1, 1)
    per_grid = (1 + 1 + 1, 1 + 1)
    assert (topology_counts["topology_check"], genesis_counts["genesis_check"]) == (
        outer[0] + 4 * per_grid[0],
        outer[1] + 4 * per_grid[1],
    )
