"""Historical mechanism witnesses for the banked transition/commit model.

These cases exercise model helpers over the maintained ``SemanticStreamStore``
substrate. They do not qualify production reservation consumption, namespace
commit, recovery, or phase-local admission.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.fixtures.legal_state_commit_model import (
    LegalStateAuthorityDisposition,
    LegalStateCommitFault,
    LegalStateCommitFaultPhase,
    LegalStateCommitOutcome,
    LegalStateCommitStatus,
    LegalStateCommitStore,
    LegalStateDependencyHeadRef,
    LegalStateHistoryValidity,
    LegalStateTransitionBinding,
    build_commit_bundle,
)
from lawvm.core.promotion_chain_carriers.hashing import canonical_json_hash

_FIXED_NOW = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)


def _clock() -> datetime:
    return _FIXED_NOW


def _root(label: str) -> str:
    return canonical_json_hash({"label": label})


def _binding(
    *,
    namespace_id: str = "statute:demo",
    expected_head_hash: str | None = None,
    expected_generation: int = 0,
    candidate_label: str = "after-1",
    dependency_head: str | None = None,
) -> LegalStateTransitionBinding:
    dep_head = dependency_head if dependency_head is not None else _root("dep-head")
    return LegalStateTransitionBinding(
        namespace_id=namespace_id,
        expected_head_hash=expected_head_hash,
        expected_generation=expected_generation,
        operation_root=_root(f"op:{candidate_label}"),
        before_state_root=_root("before"),
        candidate_state_root=_root(candidate_label),
        policy_root=_root("policy"),
        admission_decision_root=_root("admission"),
        source_dependency_heads=(
            LegalStateDependencyHeadRef(
                dependency_id="source.manifest",
                head_hash=dep_head,
            ),
        ),
    )


def _commit(
    store: LegalStateCommitStore,
    binding: LegalStateTransitionBinding,
    *,
    key: str,
    write_label: str = "write",
    live_dependency_heads: dict[str, str] | None = None,
) -> LegalStateCommitOutcome:
    write_receipt_root = _root(write_label)
    account, _bundle = build_commit_bundle(
        binding=binding,
        applied_write_roots=(_root(f"applied:{write_label}"),),
        receipt_roots=(write_receipt_root,),
        observed_write_roots=(_root(f"observed:{write_label}"),),
        write_receipt_root=write_receipt_root,
    )
    live = live_dependency_heads
    if live is None:
        live = {
            head.dependency_id: head.head_hash
            for head in binding.source_dependency_heads
        }
    return store.commit_transition(
        binding=binding,
        account=account,
        write_receipt_root=write_receipt_root,
        idempotency_key=key,
        live_dependency_heads=live,
    )


def test_commit_publishes_complete_bundle_and_advances_head(tmp_path: Path) -> None:
    store = LegalStateCommitStore(tmp_path / "legal_state.sqlite", clock=_clock)
    binding = _binding()
    outcome = _commit(store, binding, key="first")
    assert outcome.commit_status is LegalStateCommitStatus.COMMITTED
    assert outcome.receipt is not None
    assert outcome.receipt.generation == 1
    head = store.read_head(namespace_id="statute:demo")
    assert head.generation == 1
    assert head.head_hash == outcome.receipt.event_hash
    recovered = store.recover_namespace(namespace_id="statute:demo")
    assert recovered.current_event is not None
    assert recovered.current_event.bundle.account.account_root == outcome.receipt.account_root
    assert recovered.current_event.bundle.state_root == outcome.receipt.state_root
    assert (
        recovered.current_event.bundle.write_receipt_root
        == outcome.receipt.write_receipt_root
    )


def test_two_concurrent_valid_transitions_yield_exactly_one_commit(
    tmp_path: Path,
) -> None:
    """Strongest falsifier: same head, two valid contenders, one winner."""

    store = LegalStateCommitStore(tmp_path / "legal_state.sqlite", clock=_clock)
    first = _binding(candidate_label="after-a")
    second = _binding(candidate_label="after-b")

    def attempt(
        item: tuple[LegalStateTransitionBinding, str],
    ) -> LegalStateCommitOutcome:
        binding, key = item
        return _commit(store, binding, key=key, write_label=key)

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = tuple(executor.map(attempt, ((first, "a"), (second, "b"))))

    committed = [
        result
        for result in results
        if result.commit_status is LegalStateCommitStatus.COMMITTED
    ]
    stale = [
        result
        for result in results
        if result.commit_status is LegalStateCommitStatus.STALE_HEAD
    ]
    assert len(committed) == 1
    assert len(stale) == 1
    assert stale[0].stale_head is not None
    assert stale[0].stale_head.expected_generation == 0
    assert stale[0].stale_head.actual_generation == 1
    assert committed[0].receipt is not None
    history = store.read_history(namespace_id="statute:demo")
    assert len(history) == 1
    assert history[0].event_hash == committed[0].receipt.event_hash


def test_crash_before_cas_keeps_complete_old_head(tmp_path: Path) -> None:
    def fault(phase: LegalStateCommitFaultPhase) -> None:
        if phase is LegalStateCommitFaultPhase.BEFORE_CAS:
            raise LegalStateCommitFault(phase)

    store = LegalStateCommitStore(
        tmp_path / "legal_state.sqlite",
        clock=_clock,
        fault_injector=fault,
    )
    with pytest.raises(LegalStateCommitFault):
        _commit(store, _binding(), key="crash-before")
    recovered = store.recover_namespace(namespace_id="statute:demo")
    assert recovered.head.generation == 0
    assert recovered.head.head_hash is None
    assert recovered.current_event is None


def test_crash_after_cas_recovers_complete_new_state_and_account(
    tmp_path: Path,
) -> None:
    lost = True

    def fault(phase: LegalStateCommitFaultPhase) -> None:
        nonlocal lost
        if phase is LegalStateCommitFaultPhase.AFTER_CAS and lost:
            lost = False
            raise LegalStateCommitFault(phase)

    store = LegalStateCommitStore(
        tmp_path / "legal_state.sqlite",
        clock=_clock,
        fault_injector=fault,
    )
    binding = _binding()
    # AFTER_CAS maps to SemanticStoreLostResponse and returns a committed receipt.
    outcome = _commit(store, binding, key="crash-after")
    assert outcome.commit_status is LegalStateCommitStatus.COMMITTED
    assert outcome.receipt is not None
    recovered = store.recover_namespace(namespace_id="statute:demo")
    assert recovered.current_event is not None
    assert recovered.current_event.bundle.state_root == outcome.receipt.state_root
    assert (
        recovered.current_event.bundle.account.account_root
        == outcome.receipt.account_root
    )
    assert (
        recovered.current_event.bundle.write_receipt_root
        == outcome.receipt.write_receipt_root
    )
    # Retry with the same idempotency key remains one history event.
    retry = _commit(store, binding, key="crash-after")
    assert retry.commit_status is LegalStateCommitStatus.COMMITTED
    assert retry.receipt is not None
    assert retry.receipt.replayed is True
    assert len(store.read_history(namespace_id="statute:demo")) == 1


def test_history_validity_is_distinct_from_current_authority(tmp_path: Path) -> None:
    store = LegalStateCommitStore(tmp_path / "legal_state.sqlite", clock=_clock)
    first_outcome = _commit(store, _binding(candidate_label="v1"), key="v1")
    assert first_outcome.commit_status is LegalStateCommitStatus.COMMITTED
    assert first_outcome.receipt is not None
    first_hash = first_outcome.receipt.event_hash
    second = _binding(
        expected_head_hash=first_hash,
        expected_generation=1,
        candidate_label="v2",
    )
    second_outcome = _commit(store, second, key="v2", write_label="v2")
    assert second_outcome.commit_status is LegalStateCommitStatus.COMMITTED
    assert second_outcome.receipt is not None

    first_disposition = store.dispose_event(
        namespace_id="statute:demo", event_hash=first_hash
    )
    assert first_disposition.history_validity is LegalStateHistoryValidity.RECORDED
    assert (
        first_disposition.authority_disposition
        is LegalStateAuthorityDisposition.SUPERSEDED
    )
    current = store.dispose_event(
        namespace_id="statute:demo",
        event_hash=second_outcome.receipt.event_hash,
    )
    assert current.history_validity is LegalStateHistoryValidity.RECORDED
    assert current.authority_disposition is LegalStateAuthorityDisposition.CURRENT


def test_stale_dependency_head_rejects_before_cas(tmp_path: Path) -> None:
    store = LegalStateCommitStore(tmp_path / "legal_state.sqlite", clock=_clock)
    binding = _binding(dependency_head=_root("bound-dep"))
    outcome = _commit(
        store,
        binding,
        key="stale-dep",
        live_dependency_heads={"source.manifest": _root("live-dep")},
    )
    assert outcome.commit_status is LegalStateCommitStatus.REJECTED
    assert "stale" in outcome.rejection_detail
    assert store.read_head(namespace_id="statute:demo").generation == 0


def test_account_never_authorizes_mutation() -> None:
    binding = _binding()
    account, bundle = build_commit_bundle(
        binding=binding,
        receipt_roots=(_root("receipt"),),
        write_receipt_root=_root("receipt"),
    )
    assert account.authorizes_mutation is False
    assert bundle.account.authorizes_mutation is False
    with pytest.raises(ValueError, match="never authorize"):
        account.__class__(
            binding_root=account.binding_root,
            applied_write_roots=account.applied_write_roots,
            declared_no_op_roots=account.declared_no_op_roots,
            tombstone_roots=account.tombstone_roots,
            rejection_roots=account.rejection_roots,
            residual_roots=account.residual_roots,
            receipt_roots=account.receipt_roots,
            observed_write_roots=account.observed_write_roots,
            authorizes_mutation=True,
        )
