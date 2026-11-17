"""One check per subject inside a family-assembly computation; receivers stay closed.

``evaluate_transparent_direct_section_family_assembly`` and the
source-completeness computation each own one immutable exact-source topology
and one genesis computation. Each is checked once; the checker-minted result
goes to the scoped, genesis, composition and original-consumption steps, which
accept it only when it checked exactly that object. The public checkers and
receivers take no result and recompute for any caller.
"""

import copy
import importlib
import pickle
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import fields, is_dataclass, replace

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
from lawvm.finland.exact_source_topology.request import exact_source_topology_request_root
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
            assert isinstance(cloned, ExactSourceTopologyCheckResult)
            cloned_request = make_scoped_source_legal_topology_request(
                tip_pin=_TIP, exact_source_topology=cloned.computation
            )
            cloned_scoped = compute_finland_scoped_source_legal_topology(cloned_request)
            _check_scoped_source_legal_topology_given_topology_check(
                cloned_request, cloned_scoped, cloned
            )
        else:
            assert isinstance(cloned, EnactmentGenesisCheckResult)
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


@pytest.fixture(scope="module")
def immutable_subjects():
    """Real original consumption plus its complete retained checker subjects."""
    raw = _corpus_bytes("2023/127")
    bss, topology = _topology(raw, work_id="2023/127", revision_id="rev:immutable")
    request = make_enactment_genesis_request(tip_pin=_TIP, base_source_set=bss, exact_source_topology=topology)
    genesis = compute_finland_enactment_genesis(request)
    checked = _check_enactment_genesis_given_topology_check(
        request, genesis, check_finland_exact_source_topology(topology.request, topology)
    )
    assert checked.violations == ()
    assert _consume_whole_work_original_given_genesis_check(genesis, checked).consumption_status == "consumed"
    return topology, genesis, checked


@pytest.mark.parametrize("consumer", ("scoped", "base_elaboration"))
def test_topology_alias_refused_before_reused_consumption(consumer: str) -> None:
    topology, scoped_request, scoped, request, genesis = _subject(_act(1, 2))
    checked = check_finland_exact_source_topology(topology.request, topology)
    attempts = list(topology.account.attempts)
    with pytest.raises(TypeError, match="FinlandExactSourceTopologyAccount.attempts"):
        replace(topology, account=replace(topology.account, attempts=attempts))
    # The alias was never retained. Both actual consumers still read the
    # checked contents after a caller changes its rejected population.
    attempts[0] = replace(attempts[0], attempt_root=_FORGED_ROOT)
    assert topology.account.attempts[0].attempt_root != _FORGED_ROOT
    result = _steps(scoped_request, scoped, request, genesis)[consumer](checked)
    assert result.violations == () if consumer == "scoped" else result == ()


def test_genesis_alias_refused_before_real_original_consumption(immutable_subjects) -> None:
    _topology_value, genesis, checked = immutable_subjects
    members = list(genesis.account.members)
    with pytest.raises(TypeError, match="FinlandEnactmentGenesisAccount.members"):
        replace(genesis, account=replace(genesis.account, members=members))
    members[0] = replace(members[0], member_root=_FORGED_ROOT)
    assert genesis.account.members[0].member_root != _FORGED_ROOT
    private = _consume_whole_work_original_given_genesis_check(genesis, checked)
    assert private.consumption_status == "consumed"
    assert private == consume_whole_work_original(genesis)


class _TupleWithMutableAlias(tuple):
    """A tuple subclass can retain caller state; exact-container checks refuse it."""

    alias: list[object]


def _retained_populations(value, path=()):
    if type(value) is tuple:
        yield path, value
        for index, child in enumerate(value):
            yield from _retained_populations(child, (*path, index))
    elif type(value) is bytes:
        yield path, value
    elif is_dataclass(value):
        for field in fields(value):
            yield from _retained_populations(getattr(value, field.name), (*path, field.name))


def _replace_retained_path(value, path, replacement):
    if not path:
        return replacement
    head, *tail = path
    if type(head) is str:
        return replace(value, **{head: _replace_retained_path(getattr(value, head), tail, replacement)})
    children = list(value)
    children[head] = _replace_retained_path(children[head], tail, replacement)
    return tuple(children)


@pytest.mark.parametrize("subject_index", (0, 1), ids=("topology", "genesis"))
@pytest.mark.parametrize("attack", ("mutable_container", "container_subclass", "mutable_element"))
def test_every_retained_population_refuses_mutable_contents(
    immutable_subjects,
    subject_index: int,
    attack: str,
) -> None:
    """Sweep real nested populations, including external BSS, syntax and IR.

    External carriers may construct alone; their receiving topology/genesis
    constructor must refuse them before they become eligible for check reuse.
    """
    subject = immutable_subjects[subject_index]
    seen = set()
    for path, population in _retained_populations(subject):
        if type(population) is bytes:
            replacement = bytearray(population)
        elif attack == "mutable_container":
            replacement = list(population)
        elif attack == "container_subclass":
            replacement = _TupleWithMutableAlias(population)
            replacement.alias = []
        else:
            replacement = ([],)
        try:
            rebuilt = _replace_retained_path(subject, path, replacement)
        except TypeError as error:
            assert "immutable" in str(error) or "exact" in str(error)
        else:
            # IRNode already takes ownership of children at its core owner.
            # Safe normalization must preserve the subject and discard aliases.
            assert attack != "mutable_element"
            assert rebuilt == subject
            retained = rebuilt
            for part in path:
                retained = getattr(retained, part) if type(part) is str else retained[part]
            assert type(retained) is tuple
            assert retained is not replacement
        seen.add(path)
    assert seen


def _retained_scalars(value, path=()):
    if type(value) is tuple:
        for index, child in enumerate(value):
            yield from _retained_scalars(child, (*path, index))
    elif is_dataclass(value):
        for field in fields(value):
            yield from _retained_scalars(getattr(value, field.name), (*path, field.name))
    else:
        yield path


@pytest.mark.parametrize("subject_index", (0, 1), ids=("topology", "genesis"))
def test_retained_scalar_annotations_do_not_admit_mutable_aliases(
    immutable_subjects,
    subject_index: int,
) -> None:
    subject = immutable_subjects[subject_index]
    for path in _retained_scalars(subject):
        with pytest.raises(TypeError, match="immutable|exact"):
            _replace_retained_path(subject, path, [])


def test_reuse_mint_refuses_subject_subclasses_through_public_receivers(immutable_subjects) -> None:
    topology, genesis, _checked = immutable_subjects

    class MutableTopology(type(topology)):
        def __post_init__(self):
            pass

    hostile_topology = MutableTopology(**{field.name: getattr(topology, field.name) for field in fields(topology)})
    scoped_request = make_scoped_source_legal_topology_request(
        tip_pin=_TIP, exact_source_topology=hostile_topology
    )
    scoped = compute_finland_scoped_source_legal_topology(scoped_request)
    with pytest.raises(TypeError, match="exact immutable subjects"):
        check_finland_scoped_source_legal_topology(scoped_request, scoped)

    class MutableGenesis(type(genesis)):
        def __post_init__(self):
            pass

    hostile_genesis = MutableGenesis(**{field.name: getattr(genesis, field.name) for field in fields(genesis)})
    with pytest.raises(TypeError, match="exact immutable subjects"):
        consume_whole_work_original(hostile_genesis)


def test_genesis_refuses_mutable_ir_attribute_and_membership(immutable_subjects) -> None:
    from lawvm.core.ir import IRNode

    _topology_value, genesis, _checked = immutable_subjects
    contribution = genesis.bounded_plain_section_content_bank.contributions[0]

    # Core's mapping freezer preserves unknown typed values. The genesis
    # receiving constructor must establish closure for the IR it retains.
    class MutableAttribute:
        pass

    section = contribution.section_value
    hostile_ir = IRNode(
        kind=section.kind,
        label=section.label,
        text=section.text,
        attrs={"mutable": MutableAttribute()},
        children=section.children,
    )
    with pytest.raises(TypeError, match="IR attributes must be deeply immutable"):
        replace(contribution, section_value=hostile_ir)
    membership = genesis.original_content_membership
    assert membership is not None
    with pytest.raises(TypeError, match="OriginalContentMembership.members"):
        replace(genesis, original_content_membership=replace(membership, members=list(membership.members)))


@pytest.mark.parametrize("owner", ("completeness", "family"))
@pytest.mark.parametrize("substitution", ("foreign_tip", "equal_request"))
def test_producer_topology_must_match_owners_fixed_request(
    monkeypatch: pytest.MonkeyPatch,
    owner: str,
    substitution: str,
) -> None:
    from lawvm.finland.original_enactment_source_completeness.selected_read import OriginalEnactmentReadAttempt
    from lawvm.finland.original_enactment_source_completeness.pins import (
        ORIGINAL_ENACTMENT_LOCATOR,
        ORIGINAL_ENACTMENT_WORK_ID,
    )

    completeness = importlib.import_module("lawvm.finland.original_enactment_source_completeness.compute")
    producer_owner = completeness if owner == "completeness" else assembly
    real_compute = producer_owner.compute_finland_exact_source_topology
    seen = []

    def substitute(request):
        changed = (
            replace(request, tip_pin=request.tip_pin + ":foreign")
            if substitution == "foreign_tip"
            else replace(request)
        )
        changed = replace(
            changed,
            request_root=exact_source_topology_request_root(
                **{
                    field.name: getattr(changed, field.name)
                    for field in fields(changed)
                    if field.name != "request_root"
                }
            ),
        )
        assert changed is not request
        result = real_compute(changed)
        seen.append((request, result))
        return result

    monkeypatch.setattr(producer_owner, "compute_finland_exact_source_topology", substitute)
    counts = _count_topology_checks(monkeypatch)
    genesis_counts = _count_genesis_checks(monkeypatch)
    raw = _corpus_bytes("2023/127")
    if owner == "completeness":
        result = completeness.compute_original_enactment_source_completeness(
            completeness.OriginalEnactmentCompletenessRequest(
                attempts=(
                    OriginalEnactmentReadAttempt(
                        replica_id=ORIGINAL_ENACTMENT_LOCATOR,
                        work_id=ORIGINAL_ENACTMENT_WORK_ID,
                        owned_bytes=raw,
                    ),
                )
            )
        )
        assert result.reason == "source_topology_not_produced"
        assert result.disposition.value == "account_contradicted"
    else:
        result = evaluate_transparent_direct_section_family_assembly(work_id="2023/127", owned_bytes=raw)
        assert result.reason_code == "source_topology_not_produced"
        assert result.selected_legal_state_present is False
    assert len(seen) == 1
    assert counts["topology_check"] == 1
    assert genesis_counts["genesis_check"] == 0
