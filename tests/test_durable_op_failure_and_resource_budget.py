"""Durable-op failure/retry/idempotence + cumulative resource budgets.

Normative: Pro 21e §17 (resource budgets) + §21 (retry/idempotence).
Programme E2.

Strongest falsifiers:
* same idempotency key bound to a different subject must CONFLICT (not
  succeed or look like absence);
* cumulative budget exhaustion must BLOCK the ingress account while
  retaining the rejected member — never silent success.
"""

from lawvm.core.durable_op_failure import (
    DurableDisposition,
    DurableOpFailureResidualCode,
    RecoveryProcedure,
    RetryClass,
    SideEffectStatus,
    StageDurableWriteOwner,
    StageDurableWriteSubject,
)
from lawvm.core.resource_budget import (
    BudgetDimension,
    IngressAccountStatus,
    IngressMemberDisposition,
    ResourceBudget,
    admit_ingress_member,
    complete_ingress_account,
    open_ingress_account,
)
from lawvm.substrate.roots import leaf_hash


def _root(domain: str, value: str = "x") -> str:
    return leaf_hash(domain, value)


def _write_owner() -> StageDurableWriteOwner:
    return StageDurableWriteOwner(policy_root=_root("stage-durable-write-policy"))


def _subject(*, artifact: str = "artifact-a", kind: str = "publish") -> StageDurableWriteSubject:
    return StageDurableWriteSubject(
        stage_id="stage.test",
        artifact_root=_root(artifact),
        operation_kind=kind,
    )


def test_idempotency_key_subject_conflict_is_not_success() -> None:
    """Strongest falsifier (Pro §21): key reuse across subjects is CONFLICT."""

    owner = _write_owner()
    first = owner.complete(_subject(artifact="a"), idempotency_key="key-1")
    assert first.claims_success
    assert first.disposition is DurableDisposition.COMPLETED

    other = _subject(artifact="b")
    conflict = owner.retry(
        other,
        idempotency_key="key-1",
        attempt_ordinal=2,
        prior_account=first,
        known_bindings=(first.idempotency,) if first.idempotency is not None else (),
    )
    assert conflict.disposition is DurableDisposition.CONFLICT
    assert not conflict.claims_success
    assert conflict.side_effect_status is SideEffectStatus.UNKNOWN
    assert any(
        residual.code
        is DurableOpFailureResidualCode.IDEMPOTENCY_KEY_SUBJECT_CONFLICT
        for residual in conflict.residuals
    )


def test_same_key_same_subject_is_idempotent_replay() -> None:
    owner = _write_owner()
    subject = _subject()
    first = owner.complete(subject, idempotency_key="key-same")
    replay = owner.retry(
        subject,
        idempotency_key="key-same",
        attempt_ordinal=2,
        prior_account=first,
        known_bindings=(first.idempotency,) if first.idempotency is not None else (),
    )
    assert replay.disposition is DurableDisposition.IDEMPOTENT_REPLAY
    assert replay.side_effect_status is SideEffectStatus.NONE
    assert replay.claims_success
    assert replay.prior_attempt_id == first.attempt.attempt_id


def test_retry_after_unknown_without_recovery_is_blocked() -> None:
    owner = _write_owner()
    subject = _subject()
    uncertain = owner.uncertain_failure(
        subject, idempotency_key="key-u", attempt_ordinal=1
    )
    assert uncertain.side_effect_status is SideEffectStatus.UNKNOWN
    blocked = owner.retry(
        subject,
        idempotency_key="key-u",
        attempt_ordinal=2,
        prior_account=uncertain,
        recovery=None,
    )
    assert blocked.disposition is DurableDisposition.BLOCKED
    assert not blocked.claims_success
    assert any(
        residual.code
        is DurableOpFailureResidualCode.RETRY_WITHOUT_RECOVERY_ON_UNKNOWN
        for residual in blocked.residuals
    )


def test_retry_after_unknown_with_named_recovery_completes() -> None:
    owner = _write_owner()
    subject = _subject()
    uncertain = owner.uncertain_failure(
        subject, idempotency_key="key-r", attempt_ordinal=1
    )
    recovered = owner.retry(
        subject,
        idempotency_key="key-r",
        attempt_ordinal=2,
        prior_account=uncertain,
        recovery=RecoveryProcedure(
            procedure_id="stage_durable_write.reconcile_observed_bytes",
            detail="re-read durable commit record before claiming applied side effects",
        ),
    )
    assert recovered.disposition is DurableDisposition.COMPLETED
    assert recovered.side_effect_status is SideEffectStatus.APPLIED
    assert recovered.claims_success
    assert recovered.recovery is not None


def test_exactly_once_duplicate_applied_attempt_conflicts() -> None:
    owner = StageDurableWriteOwner(
        policy_root=_root("exactly-once-policy"),
        retry_class=RetryClass.EXACTLY_ONCE_REQUIRED,
    )
    subject = _subject()
    first = owner.complete(subject, idempotency_key="once")
    duplicate = owner.complete(
        subject, idempotency_key="once", attempt_ordinal=2, prior_account=first
    )
    assert duplicate.disposition is DurableDisposition.CONFLICT
    assert any(
        residual.code
        is DurableOpFailureResidualCode.EXACTLY_ONCE_DUPLICATE_ATTEMPT
        for residual in duplicate.residuals
    )


def test_cumulative_expanded_bytes_exhaustion_blocks_and_retains_member() -> None:
    """Strongest falsifier (Pro §17): exhaustion is typed blocked, not silence."""

    budget = ResourceBudget(max_expanded_bytes=100, max_member_count=10)
    account = open_ingress_account(ingress_id="ingress.test", budget=budget)
    account = admit_ingress_member(
        account,
        member_name="ok.bin",
        declared_expanded_bytes=40,
        compressed_bytes=40,
    )
    assert account.ingress_status is IngressAccountStatus.OPEN
    assert len(account.accepted_members) == 1

    blocked = admit_ingress_member(
        account,
        member_name="bomb.bin",
        declared_expanded_bytes=80,
        compressed_bytes=1,
    )
    assert blocked.ingress_status is IngressAccountStatus.PARTIAL_BLOCKED
    assert not blocked.claims_complete_success
    assert len(blocked.members) == 2
    rejected = blocked.rejected_members
    assert len(rejected) == 1
    assert rejected[0].disposition is IngressMemberDisposition.REJECTED_BUDGET
    assert rejected[0].exhaustion is not None
    assert rejected[0].exhaustion.dimension is BudgetDimension.EXPANDED_BYTES
    assert rejected[0].exhaustion.blocking
    assert blocked.expanded_bytes_used == 40  # rejected load not consumed


def test_member_count_budget_blocks_without_looking_like_absence() -> None:
    budget = ResourceBudget(max_member_count=1, max_expanded_bytes=10_000)
    account = open_ingress_account(ingress_id="ingress.count", budget=budget)
    account = admit_ingress_member(
        account, member_name="a.txt", declared_expanded_bytes=10
    )
    blocked = admit_ingress_member(
        account, member_name="b.txt", declared_expanded_bytes=10
    )
    assert blocked.ingress_status is IngressAccountStatus.PARTIAL_BLOCKED
    assert len(blocked.rejected_members) == 1
    assert blocked.exhaustions[0].dimension is BudgetDimension.MEMBER_COUNT


def test_first_member_exhaustion_is_blocked_budget_not_success() -> None:
    budget = ResourceBudget(max_expanded_bytes=10)
    account = open_ingress_account(ingress_id="ingress.first", budget=budget)
    blocked = admit_ingress_member(
        account, member_name="huge.bin", declared_expanded_bytes=11
    )
    assert blocked.ingress_status is IngressAccountStatus.BLOCKED_BUDGET
    assert not blocked.claims_complete_success
    assert len(blocked.accepted_members) == 0
    assert len(blocked.rejected_members) == 1


def test_complete_ingress_rejects_exhausted_account() -> None:
    budget = ResourceBudget(max_expanded_bytes=10)
    account = open_ingress_account(ingress_id="ingress.seal", budget=budget)
    blocked = admit_ingress_member(
        account, member_name="huge.bin", declared_expanded_bytes=11
    )
    try:
        complete_ingress_account(blocked)
    except Exception as exc:  # noqa: BLE001 — assert named fail-loud
        assert "budget exhaustion" in str(exc)
    else:
        raise AssertionError("exhausted account must not complete as success")


def test_clean_ingress_completes_with_full_member_conservation() -> None:
    budget = ResourceBudget(max_expanded_bytes=1_000, max_member_count=5)
    account = open_ingress_account(ingress_id="ingress.ok", budget=budget)
    account = admit_ingress_member(
        account, member_name="a.bin", declared_expanded_bytes=10, compressed_bytes=10
    )
    account = admit_ingress_member(
        account, member_name="b.bin", declared_expanded_bytes=20, compressed_bytes=20
    )
    sealed = complete_ingress_account(account)
    assert sealed.ingress_status is IngressAccountStatus.COMPLETE
    assert sealed.claims_complete_success
    assert len(sealed.members) == 2
    assert len(sealed.accepted_members) == 2
    assert sealed.rejected_members == ()


def test_compression_ratio_budget_fails_loud() -> None:
    budget = ResourceBudget(max_compression_ratio=10, max_expanded_bytes=10_000)
    account = open_ingress_account(ingress_id="ingress.ratio", budget=budget)
    blocked = admit_ingress_member(
        account,
        member_name="ratio.bin",
        declared_expanded_bytes=1_000,
        compressed_bytes=1,
    )
    assert blocked.ingress_status is IngressAccountStatus.BLOCKED_BUDGET
    assert blocked.exhaustions[0].dimension is BudgetDimension.COMPRESSION_RATIO


def test_no_universal_durable_op_status_symbol() -> None:
    import lawvm.core.durable_op_failure as package

    assert not hasattr(package, "OperationStatus")
    assert not hasattr(package, "ArtifactStatus")
    assert hasattr(package, "DurableDisposition")
    assert hasattr(package, "RetryClass")
