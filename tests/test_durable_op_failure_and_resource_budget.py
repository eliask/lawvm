"""Test-only durable-op failure and cumulative resource budget models.

Strongest falsifiers:
* same idempotency key bound to a different subject must CONFLICT (not
  succeed or look like absence);
* cumulative budget exhaustion must BLOCK the ingress account while
  retaining the rejected member — never silent success.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.fixtures.durable_failure_resource_models.durable_op_failure import (
    AttemptIdentity,
    DurableDisposition,
    DurableOpFailureAccount,
    DurableOpFailureError,
    DurableOpFailureResidual,
    DurableOpFailureResidualCode,
    IdempotencyBinding,
    RecoveryProcedure,
    RetryClass,
    SideEffectStatus,
    StageDurableWriteOwner,
    StageDurableWriteSubject,
    record_durable_op_attempt,
)
from tests.fixtures.durable_failure_resource_models.resource_budget import (
    BudgetDimension,
    BudgetExhaustion,
    IngressAccount,
    IngressAccountStatus,
    IngressMemberDisposition,
    IngressMemberRecord,
    ResourceBudget,
    ResourceBudgetError,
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
    """Key reuse across subjects is CONFLICT, never success or absence."""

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


def test_named_recovery_label_records_model_completion() -> None:
    owner = _write_owner()
    subject = _subject()
    uncertain = owner.uncertain_failure(
        subject, idempotency_key="key-r", attempt_ordinal=1
    )
    recovery_label = RecoveryProcedure(
        procedure_id="stage_durable_write.reconcile_observed_bytes",
        detail="re-read durable commit record before claiming applied side effects",
    )
    recovered = owner.retry(
        subject,
        idempotency_key="key-r",
        attempt_ordinal=2,
        prior_account=uncertain,
        recovery=recovery_label,
    )
    assert recovered.disposition is DurableDisposition.COMPLETED
    assert recovered.side_effect_status is SideEffectStatus.APPLIED
    assert recovered.claims_success
    recovered_label = recovered.recovery
    assert recovered_label is not None
    assert recovered_label == recovery_label
    assert recovered_label.authorizes_mutation is False
    assert recovered_label.replay_authorized is False
    assert recovered.prior_attempt_id == uncertain.attempt.attempt_id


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
    """Exhaustion is typed blocked, not silence."""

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
    import tests.fixtures.durable_failure_resource_models.durable_op_failure as package

    assert not hasattr(package, "OperationStatus")
    assert not hasattr(package, "ArtifactStatus")
    assert hasattr(package, "DurableDisposition")
    assert hasattr(package, "RetryClass")


def test_idempotency_key_conflicts_when_operation_changes_under_same_subject() -> None:
    owner = _write_owner()
    original = _subject(kind="publish")
    first = owner.complete(original, idempotency_key="key-operation")
    changed_operation = _subject(kind="delete")
    assert changed_operation.subject_root == original.subject_root
    assert changed_operation.operation_root != original.operation_root

    conflict = owner.retry(
        changed_operation,
        idempotency_key="key-operation",
        attempt_ordinal=2,
        prior_account=first,
        known_bindings=(first.idempotency,) if first.idempotency is not None else (),
    )
    assert conflict.disposition is DurableDisposition.CONFLICT
    assert conflict.side_effect_status is SideEffectStatus.UNKNOWN
    assert not conflict.claims_success
    assert conflict.prior_attempt_id == first.attempt.attempt_id
    assert [residual.code for residual in conflict.residuals] == [
        DurableOpFailureResidualCode.IDEMPOTENCY_KEY_SUBJECT_CONFLICT
    ]


def test_changed_proposition_retry_is_blocked_with_prior_attempt_reference() -> None:
    owner = _write_owner()
    first_subject = _subject(artifact="first-artifact")
    first = owner.complete(first_subject, idempotency_key="key-proposition")
    changed_subject = _subject(artifact="changed-artifact")
    attempt = AttemptIdentity(
        waist_id=first.attempt.waist_id,
        subject_root=changed_subject.subject_root,
        operation_root=changed_subject.operation_root,
        attempt_ordinal=2,
        policy_root=first.attempt.policy_root,
    )
    changed_binding = IdempotencyBinding(
        key="key-proposition",
        subject_root=changed_subject.subject_root,
        operation_root=changed_subject.operation_root,
    )
    blocked = record_durable_op_attempt(
        attempt=attempt,
        retry_class=RetryClass.AT_LEAST_ONCE,
        disposition=DurableDisposition.COMPLETED,
        side_effect_status=SideEffectStatus.APPLIED,
        idempotency=changed_binding,
        prior_account=first,
    )
    assert blocked.disposition is DurableDisposition.BLOCKED
    assert blocked.side_effect_status is SideEffectStatus.UNKNOWN
    assert not blocked.claims_success
    assert blocked.prior_attempt_id == first.attempt.attempt_id
    assert [residual.code for residual in blocked.residuals] == [
        DurableOpFailureResidualCode.RETRY_CHANGES_PROPOSITION
    ]
    assert blocked.residuals[0].references == (first.attempt.attempt_id,)


def test_at_least_once_completion_without_idempotency_key_is_blocked() -> None:
    owner = _write_owner()
    attempt = owner._attempt(_subject(), attempt_ordinal=1)
    blocked = record_durable_op_attempt(
        attempt=attempt,
        retry_class=RetryClass.AT_LEAST_ONCE,
        disposition=DurableDisposition.COMPLETED,
        side_effect_status=SideEffectStatus.APPLIED,
    )
    assert blocked.disposition is DurableDisposition.BLOCKED
    assert blocked.side_effect_status is SideEffectStatus.UNKNOWN
    assert not blocked.claims_success
    assert [residual.code for residual in blocked.residuals] == [
        DurableOpFailureResidualCode.MISSING_IDEMPOTENCY_KEY
    ]


def test_never_retry_unknown_branch_retains_both_ordered_blockers() -> None:
    owner = StageDurableWriteOwner(
        policy_root=_root("never-retry-policy"),
        retry_class=RetryClass.NEVER_RETRY,
    )
    subject = _subject()
    uncertain = owner.uncertain_failure(
        subject, idempotency_key="key-never", attempt_ordinal=1
    )
    blocked = owner.retry(
        subject,
        idempotency_key="key-never",
        attempt_ordinal=2,
        prior_account=uncertain,
        recovery=None,
    )
    assert blocked.disposition is DurableDisposition.BLOCKED
    assert blocked.side_effect_status is SideEffectStatus.UNKNOWN
    assert not blocked.claims_success
    assert blocked.prior_attempt_id == uncertain.attempt.attempt_id
    assert [residual.code for residual in blocked.residuals] == [
        DurableOpFailureResidualCode.RETRY_WITHOUT_RECOVERY_ON_UNKNOWN,
        DurableOpFailureResidualCode.NEVER_RETRY_VIOLATION,
    ]


# JSON objects stay dynamic only inside this test adapter; constructor arguments
# cross into the fixture models through the field readers below.
type _JsonObject = dict[str, object]


def _exact_object(
    value: object, *, keys: frozenset[str], context: str
) -> _JsonObject:
    if not isinstance(value, dict):
        raise AssertionError(f"{context} must be a JSON object")
    result: _JsonObject = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise AssertionError(f"{context} keys must be strings")
        result[key] = item
    if result.keys() != keys:
        raise AssertionError(f"{context} keys do not match the fixed shape")
    return result


def _expect_text(value: object, *, context: str) -> str:
    if type(value) is not str:
        raise AssertionError(f"{context} must be text")
    return value


def _expect_int(value: object, *, context: str) -> int:
    if type(value) is not int:
        raise AssertionError(f"{context} must be an integer")
    return value


def _expect_bool(value: object, *, context: str) -> bool:
    if type(value) is not bool:
        raise AssertionError(f"{context} must be a boolean")
    return value


def _text_field(fields: _JsonObject, name: str) -> str:
    return _expect_text(fields[name], context=name)


def _int_field(fields: _JsonObject, name: str) -> int:
    return _expect_int(fields[name], context=name)


def _bool_field(fields: _JsonObject, name: str) -> bool:
    return _expect_bool(fields[name], context=name)


def _text_list_field(fields: _JsonObject, name: str) -> tuple[str, ...]:
    value = fields[name]
    if not isinstance(value, list):
        raise AssertionError(f"{name} must be a JSON array")
    return tuple(
        _expect_text(item, context=f"{name}[{index}]")
        for index, item in enumerate(value)
    )


def _fixed_array(value: object, *, size: int, context: str) -> list[object]:
    if not isinstance(value, list) or len(value) != size:
        raise AssertionError(f"{context} must contain exactly {size} entries")
    return list(value)


@dataclass(frozen=True, slots=True)
class _IngressMemberCall:
    member_name: str
    declared_expanded_bytes: int = 0
    compressed_bytes: int = 0
    nesting_depth: int = 0
    streamed_bytes: int | None = None
    wall_time_ms: int = 0
    memory_bytes: int = 0
    pathological_name: bool = False

    def admit_to(self, account: IngressAccount) -> IngressAccount:
        return admit_ingress_member(
            account,
            member_name=self.member_name,
            declared_expanded_bytes=self.declared_expanded_bytes,
            compressed_bytes=self.compressed_bytes,
            nesting_depth=self.nesting_depth,
            streamed_bytes=self.streamed_bytes,
            wall_time_ms=self.wall_time_ms,
            memory_bytes=self.memory_bytes,
            pathological_name=self.pathological_name,
        )


def _member_call(
    member_name: str,
    *,
    declared_expanded_bytes: int = 0,
    compressed_bytes: int = 0,
    nesting_depth: int = 0,
    streamed_bytes: int | None = None,
    wall_time_ms: int = 0,
    memory_bytes: int = 0,
    pathological_name: bool = False,
) -> _IngressMemberCall:
    return _IngressMemberCall(
        member_name=member_name,
        declared_expanded_bytes=declared_expanded_bytes,
        compressed_bytes=compressed_bytes,
        nesting_depth=nesting_depth,
        streamed_bytes=streamed_bytes,
        wall_time_ms=wall_time_ms,
        memory_bytes=memory_bytes,
        pathological_name=pathological_name,
    )


def _member_call_from_json(value: object, *, context: str) -> _IngressMemberCall:
    fields = _exact_object(
        value,
        keys=frozenset(
            {
                "compressed_bytes",
                "declared_expanded_bytes",
                "member_name",
                "memory_bytes",
                "nesting_depth",
                "pathological_name",
                "streamed_bytes",
                "wall_time_ms",
            }
        ),
        context=context,
    )
    streamed_value = fields["streamed_bytes"]
    streamed_bytes = (
        None
        if streamed_value is None
        else _expect_int(streamed_value, context=f"{context}.streamed_bytes")
    )
    return _IngressMemberCall(
        member_name=_text_field(fields, "member_name"),
        declared_expanded_bytes=_int_field(fields, "declared_expanded_bytes"),
        compressed_bytes=_int_field(fields, "compressed_bytes"),
        nesting_depth=_int_field(fields, "nesting_depth"),
        streamed_bytes=streamed_bytes,
        wall_time_ms=_int_field(fields, "wall_time_ms"),
        memory_bytes=_int_field(fields, "memory_bytes"),
        pathological_name=_bool_field(fields, "pathological_name"),
    )


def _golden_residual(value: object, *, context: str) -> DurableOpFailureResidual:
    fields = _exact_object(
        value,
        keys=frozenset({"blocking", "code", "detail", "references", "subject"}),
        context=context,
    )
    return DurableOpFailureResidual(
        code=DurableOpFailureResidualCode(_text_field(fields, "code")),
        subject=_text_field(fields, "subject"),
        detail=_text_field(fields, "detail"),
        references=_text_list_field(fields, "references"),
        blocking=_bool_field(fields, "blocking"),
    )


@dataclass(frozen=True, slots=True)
class _GoldenBank:
    attempt: AttemptIdentity
    idempotency: IdempotencyBinding
    recovery: RecoveryProcedure
    account: DurableOpFailureAccount
    standalone_residual: DurableOpFailureResidual
    stage_subject: StageDurableWriteSubject
    resource_budget: ResourceBudget
    budget_exhaustion: BudgetExhaustion
    ingress_member: IngressMemberRecord
    ingress_account: IngressAccount
    member_calls: tuple[_IngressMemberCall, ...]
    expected: _JsonObject
    claims_success_expected: bool


def _golden_bank() -> _GoldenBank:
    path = (
        Path(__file__).resolve().parent
        / "fixtures"
        / "durable_failure_resource_models"
        / "golden_expectations.json"
    )
    decoded: object = json.loads(path.read_text(encoding="utf-8"))
    root = _exact_object(
        decoded,
        keys=frozenset({"_doc", "expected", "inputs", "properties", "witness_roots"}),
        context="golden bank",
    )
    _expect_text(root["_doc"], context="golden bank._doc")
    _exact_object(
        root["witness_roots"],
        keys=frozenset({"artifact", "operation", "policy", "subject"}),
        context="golden bank.witness_roots",
    )
    expected = _exact_object(
        root["expected"],
        keys=frozenset(
            {
                "budget_exhaustion",
                "durable_op_attempt",
                "durable_op_failure_account",
                "durable_op_failure_residual",
                "durable_op_idempotency",
                "durable_op_recovery",
                "ingress_account",
                "ingress_member",
                "resource_budget",
                "stage_durable_write_operation",
                "stage_durable_write_subject",
            }
        ),
        context="golden bank.expected",
    )
    inputs = _exact_object(
        root["inputs"],
        keys=frozenset(
            {
                "budget_exhaustion",
                "durable_op_account",
                "durable_op_attempt",
                "durable_op_idempotency",
                "durable_op_recovery",
                "durable_op_residual",
                "ingress_account",
                "ingress_member",
                "resource_budget",
                "stage_durable_write",
            }
        ),
        context="golden bank.inputs",
    )
    properties = _exact_object(
        root["properties"],
        keys=frozenset({"durable_op_failure_account.claims_success"}),
        context="golden bank.properties",
    )

    attempt_input = _exact_object(
        inputs["durable_op_attempt"],
        keys=frozenset(
            {"attempt_ordinal", "operation_root", "policy_root", "subject_root", "waist_id"}
        ),
        context="golden inputs.durable_op_attempt",
    )
    attempt = AttemptIdentity(
        waist_id=_text_field(attempt_input, "waist_id"),
        subject_root=_text_field(attempt_input, "subject_root"),
        operation_root=_text_field(attempt_input, "operation_root"),
        attempt_ordinal=_int_field(attempt_input, "attempt_ordinal"),
        policy_root=_text_field(attempt_input, "policy_root"),
    )

    idempotency_input = _exact_object(
        inputs["durable_op_idempotency"],
        keys=frozenset({"key", "operation_root", "subject_root"}),
        context="golden inputs.durable_op_idempotency",
    )
    idempotency = IdempotencyBinding(
        key=_text_field(idempotency_input, "key"),
        subject_root=_text_field(idempotency_input, "subject_root"),
        operation_root=_text_field(idempotency_input, "operation_root"),
    )

    recovery_input = _exact_object(
        inputs["durable_op_recovery"],
        keys=frozenset({"detail", "procedure_id"}),
        context="golden inputs.durable_op_recovery",
    )
    recovery = RecoveryProcedure(
        procedure_id=_text_field(recovery_input, "procedure_id"),
        detail=_text_field(recovery_input, "detail"),
    )

    account_input = _exact_object(
        inputs["durable_op_account"],
        keys=frozenset(
            {
                "disposition",
                "prior_attempt_id",
                "prior_attempt_ordinal",
                "residuals",
                "retry_class",
                "side_effect_status",
            }
        ),
        context="golden inputs.durable_op_account",
    )
    _int_field(account_input, "prior_attempt_ordinal")
    residual_inputs = _fixed_array(
        account_input["residuals"], size=2, context="golden account residuals"
    )
    residuals = tuple(
        _golden_residual(value, context=f"golden account residuals[{index}]")
        for index, value in enumerate(residual_inputs)
    )
    account = DurableOpFailureAccount(
        attempt=attempt,
        retry_class=RetryClass(_text_field(account_input, "retry_class")),
        disposition=DurableDisposition(_text_field(account_input, "disposition")),
        side_effect_status=SideEffectStatus(
            _text_field(account_input, "side_effect_status")
        ),
        idempotency=idempotency,
        recovery=recovery,
        residuals=residuals,
        prior_attempt_id=_text_field(account_input, "prior_attempt_id"),
    )
    standalone_residual = _golden_residual(
        inputs["durable_op_residual"], context="golden inputs.durable_op_residual"
    )

    stage_input = _exact_object(
        inputs["stage_durable_write"],
        keys=frozenset({"artifact_root", "operation_kind", "stage_id"}),
        context="golden inputs.stage_durable_write",
    )
    stage_subject = StageDurableWriteSubject(
        stage_id=_text_field(stage_input, "stage_id"),
        artifact_root=_text_field(stage_input, "artifact_root"),
        operation_kind=_text_field(stage_input, "operation_kind"),
    )

    budget_input = _exact_object(
        inputs["resource_budget"],
        keys=frozenset(
            {
                "max_compression_ratio",
                "max_duplicate_name_count",
                "max_expanded_bytes",
                "max_member_count",
                "max_memory_bytes",
                "max_nesting_depth",
                "max_pathological_name_count",
                "max_streamed_bytes",
                "max_wall_time_ms",
            }
        ),
        context="golden inputs.resource_budget",
    )
    resource_budget = ResourceBudget(
        max_compression_ratio=_int_field(budget_input, "max_compression_ratio"),
        max_duplicate_name_count=_int_field(budget_input, "max_duplicate_name_count"),
        max_expanded_bytes=_int_field(budget_input, "max_expanded_bytes"),
        max_member_count=_int_field(budget_input, "max_member_count"),
        max_memory_bytes=_int_field(budget_input, "max_memory_bytes"),
        max_nesting_depth=_int_field(budget_input, "max_nesting_depth"),
        max_pathological_name_count=_int_field(
            budget_input, "max_pathological_name_count"
        ),
        max_streamed_bytes=_int_field(budget_input, "max_streamed_bytes"),
        max_wall_time_ms=_int_field(budget_input, "max_wall_time_ms"),
    )

    exhaustion_input = _exact_object(
        inputs["budget_exhaustion"],
        keys=frozenset(
            {"attempted", "blocking", "detail", "dimension", "limit", "member_name"}
        ),
        context="golden inputs.budget_exhaustion",
    )
    budget_exhaustion = BudgetExhaustion(
        dimension=BudgetDimension(_text_field(exhaustion_input, "dimension")),
        attempted=_int_field(exhaustion_input, "attempted"),
        limit=_int_field(exhaustion_input, "limit"),
        member_name=_text_field(exhaustion_input, "member_name"),
        detail=_text_field(exhaustion_input, "detail"),
        blocking=_bool_field(exhaustion_input, "blocking"),
    )

    member_input = _exact_object(
        inputs["ingress_member"],
        keys=frozenset(
            {
                "compressed_bytes",
                "declared_expanded_bytes",
                "disposition",
                "exhaustion",
                "is_duplicate_name",
                "is_pathological_name",
                "member_name",
                "memory_bytes",
                "nesting_depth",
                "streamed_bytes",
                "wall_time_ms",
            }
        ),
        context="golden inputs.ingress_member",
    )
    if member_input["exhaustion"] is not None:
        raise AssertionError("golden ingress member must supply a null exhaustion")
    ingress_member = IngressMemberRecord(
        member_name=_text_field(member_input, "member_name"),
        disposition=IngressMemberDisposition(_text_field(member_input, "disposition")),
        declared_expanded_bytes=_int_field(member_input, "declared_expanded_bytes"),
        compressed_bytes=_int_field(member_input, "compressed_bytes"),
        nesting_depth=_int_field(member_input, "nesting_depth"),
        streamed_bytes=_int_field(member_input, "streamed_bytes"),
        wall_time_ms=_int_field(member_input, "wall_time_ms"),
        memory_bytes=_int_field(member_input, "memory_bytes"),
        is_duplicate_name=_bool_field(member_input, "is_duplicate_name"),
        is_pathological_name=_bool_field(member_input, "is_pathological_name"),
        exhaustion=None,
    )

    ingress_input = _exact_object(
        inputs["ingress_account"],
        keys=frozenset({"ingress_id", "member_calls"}),
        context="golden inputs.ingress_account",
    )
    call_inputs = _fixed_array(
        ingress_input["member_calls"], size=2, context="golden ingress member calls"
    )
    member_calls = tuple(
        _member_call_from_json(value, context=f"golden member_calls[{index}]")
        for index, value in enumerate(call_inputs)
    )
    ingress_account = open_ingress_account(
        ingress_id=_text_field(ingress_input, "ingress_id"),
        budget=resource_budget,
    )
    for member_call in member_calls:
        ingress_account = member_call.admit_to(ingress_account)

    return _GoldenBank(
        attempt=attempt,
        idempotency=idempotency,
        recovery=recovery,
        account=account,
        standalone_residual=standalone_residual,
        stage_subject=stage_subject,
        resource_budget=resource_budget,
        budget_exhaustion=budget_exhaustion,
        ingress_member=ingress_member,
        ingress_account=ingress_account,
        member_calls=member_calls,
        expected=expected,
        claims_success_expected=_bool_field(
            properties, "durable_op_failure_account.claims_success"
        ),
    )


def test_all_eleven_hash_domains_match_fixed_independent_goldens() -> None:
    """The fixture encoder is checked against literal independently derived values."""

    bank = _golden_bank()

    observed = {
        "durable_op_attempt": bank.attempt.to_canonical_dict(),
        "durable_op_failure_account": bank.account.to_canonical_dict(),
        "durable_op_failure_residual": bank.standalone_residual.to_canonical_dict(),
        "durable_op_idempotency": bank.idempotency.to_canonical_dict(),
        "durable_op_recovery": bank.recovery.to_canonical_dict(),
        "stage_durable_write_subject": {"subject_root": bank.stage_subject.subject_root},
        "stage_durable_write_operation": {"operation_root": bank.stage_subject.operation_root},
        "resource_budget": bank.resource_budget.to_canonical_dict(),
        "ingress_account": bank.ingress_account.to_canonical_dict(),
        "ingress_member": bank.ingress_member.to_canonical_dict(),
        "budget_exhaustion": bank.budget_exhaustion.to_canonical_dict(),
    }
    assert set(observed) == set(bank.expected)
    assert observed == bank.expected
    assert bank.account.claims_success is bank.claims_success_expected
    assert [row.code for row in bank.account.residuals] == [
        DurableOpFailureResidualCode.RETRY_CHANGES_PROPOSITION,
        DurableOpFailureResidualCode.RETRY_WITHOUT_RECOVERY_ON_UNKNOWN,
    ]
    assert [row.member_name for row in bank.ingress_account.members] == [
        call.member_name for call in bank.member_calls
    ]
    assert [row.disposition for row in bank.ingress_account.members] == [
        IngressMemberDisposition.ACCEPTED,
        IngressMemberDisposition.REJECTED_BUDGET,
    ]


def _account_for_calls(
    budget: ResourceBudget, calls: tuple[_IngressMemberCall, ...]
) -> IngressAccount:
    account = open_ingress_account(
        ingress_id="ingress.dimension-boundary", budget=budget
    )
    for call in calls:
        account = call.admit_to(account)
    return account


# These two adapters intentionally widen only the runtime negative-test call
# surface so the fixture validators receive malformed values unchanged.
def _resource_budget_with_runtime_count(
    constructor: Callable[..., ResourceBudget], value: object
) -> ResourceBudget:
    """Exercise ResourceBudget's runtime exact-int check with malformed JSON-like input."""

    return constructor(max_member_count=value)


def _admit_with_runtime_pathological_flag(
    admit: Callable[..., IngressAccount],
    account: IngressAccount,
    *,
    member_name: str,
    declared_expanded_bytes: int,
    pathological_name: object,
) -> IngressAccount:
    """Exercise the real ingress validator beyond its statically typed call surface."""

    return admit(
        account,
        member_name=member_name,
        declared_expanded_bytes=declared_expanded_bytes,
        pathological_name=pathological_name,
    )


@dataclass(frozen=True, slots=True)
class _BudgetBoundCase:
    dimension: BudgetDimension
    budget: ResourceBudget
    at_prefix: tuple[_IngressMemberCall, ...]
    at_call: _IngressMemberCall
    over_prefix: tuple[_IngressMemberCall, ...]
    over_call: _IngressMemberCall


_BUDGET_BOUND_CASES = (
    _BudgetBoundCase(
        dimension=BudgetDimension.EXPANDED_BYTES,
        budget=ResourceBudget(max_expanded_bytes=10),
        at_prefix=(),
        at_call=_member_call("expanded-at", declared_expanded_bytes=10),
        over_prefix=(),
        over_call=_member_call("expanded-over", declared_expanded_bytes=11),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.MEMBER_COUNT,
        budget=ResourceBudget(max_member_count=2),
        at_prefix=(_member_call("count-prefix-a"),),
        at_call=_member_call("count-at"),
        over_prefix=(_member_call("count-prefix-a"), _member_call("count-prefix-b")),
        over_call=_member_call("count-over"),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.NESTING_DEPTH,
        budget=ResourceBudget(max_nesting_depth=2),
        at_prefix=(),
        at_call=_member_call("depth-at", nesting_depth=2),
        over_prefix=(),
        over_call=_member_call("depth-over", nesting_depth=3),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.COMPRESSION_RATIO,
        budget=ResourceBudget(max_compression_ratio=2, max_expanded_bytes=100),
        at_prefix=(),
        at_call=_member_call("ratio-at", declared_expanded_bytes=2, compressed_bytes=1),
        over_prefix=(),
        over_call=_member_call("ratio-over", declared_expanded_bytes=3, compressed_bytes=1),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.STREAMED_BYTES,
        budget=ResourceBudget(max_streamed_bytes=10),
        at_prefix=(),
        at_call=_member_call("stream-at", streamed_bytes=10),
        over_prefix=(),
        over_call=_member_call("stream-over", streamed_bytes=11),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.WALL_TIME_MS,
        budget=ResourceBudget(max_wall_time_ms=10),
        at_prefix=(),
        at_call=_member_call("wall-at", wall_time_ms=10),
        over_prefix=(),
        over_call=_member_call("wall-over", wall_time_ms=11),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.MEMORY_BYTES,
        budget=ResourceBudget(max_memory_bytes=10),
        at_prefix=(),
        at_call=_member_call("memory-at", memory_bytes=10),
        over_prefix=(),
        over_call=_member_call("memory-over", memory_bytes=11),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.DUPLICATE_NAME_COUNT,
        budget=ResourceBudget(max_duplicate_name_count=1),
        at_prefix=(_member_call("duplicate.bin"),),
        at_call=_member_call("duplicate.bin"),
        over_prefix=(_member_call("duplicate.bin"), _member_call("duplicate.bin")),
        over_call=_member_call("duplicate.bin"),
    ),
    _BudgetBoundCase(
        dimension=BudgetDimension.PATHOLOGICAL_NAME_COUNT,
        budget=ResourceBudget(max_pathological_name_count=1),
        at_prefix=(),
        at_call=_member_call("pathological-at", pathological_name=True),
        over_prefix=(
            _member_call("pathological-prefix", pathological_name=True),
        ),
        over_call=_member_call("pathological-over", pathological_name=True),
    ),
)


@pytest.mark.parametrize(
    "case",
    _BUDGET_BOUND_CASES,
    ids=[case.dimension.value for case in _BUDGET_BOUND_CASES],
)
def test_every_budget_dimension_accepts_equality_and_rejects_overage(
    case: _BudgetBoundCase,
) -> None:
    """Each supplied dimension admits equality and retains an over-limit member."""

    at_account = _account_for_calls(case.budget, (*case.at_prefix, case.at_call))
    assert at_account.ingress_status is IngressAccountStatus.OPEN
    assert at_account.exhaustions == ()
    assert at_account.members[-1].disposition is IngressMemberDisposition.ACCEPTED

    prefix_account = _account_for_calls(case.budget, case.over_prefix)
    over_account = _account_for_calls(case.budget, (*case.over_prefix, case.over_call))
    expected_blocked_status = (
        IngressAccountStatus.PARTIAL_BLOCKED
        if case.over_prefix
        else IngressAccountStatus.BLOCKED_BUDGET
    )
    assert over_account.ingress_status is expected_blocked_status
    assert over_account.members[-1].disposition is IngressMemberDisposition.REJECTED_BUDGET
    assert over_account.rejected_members[-1].exhaustion is not None
    assert over_account.rejected_members[-1].exhaustion.dimension is case.dimension
    assert over_account.expanded_bytes_used == prefix_account.expanded_bytes_used
    assert over_account.streamed_bytes_used == prefix_account.streamed_bytes_used
    assert over_account.wall_time_ms_used == prefix_account.wall_time_ms_used
    assert over_account.memory_bytes_high_water == prefix_account.memory_bytes_high_water
    assert over_account.duplicate_name_count == prefix_account.duplicate_name_count
    assert over_account.pathological_name_count == prefix_account.pathological_name_count


def test_simultaneous_overages_keep_dimension_check_order() -> None:
    budget = ResourceBudget(
        max_member_count=1,
        max_expanded_bytes=5,
        max_streamed_bytes=5,
    )
    account = open_ingress_account(ingress_id="ingress.order-count", budget=budget)
    account = admit_ingress_member(
        account, member_name="first.bin", declared_expanded_bytes=5
    )
    count_and_bytes = admit_ingress_member(
        account,
        member_name="second.bin",
        declared_expanded_bytes=6,
        streamed_bytes=6,
    )
    assert [row.dimension for row in count_and_bytes.exhaustions] == [
        BudgetDimension.MEMBER_COUNT
    ]

    expanded_first = open_ingress_account(
        ingress_id="ingress.order-expanded",
        budget=ResourceBudget(
            max_member_count=5,
            max_expanded_bytes=10,
            max_streamed_bytes=10,
        ),
    )
    expanded_first = admit_ingress_member(
        expanded_first,
        member_name="over-both.bin",
        declared_expanded_bytes=11,
        streamed_bytes=11,
    )
    assert [row.dimension for row in expanded_first.exhaustions] == [
        BudgetDimension.EXPANDED_BYTES
    ]


def test_partial_block_reopens_but_retained_exhaustion_still_blocks_completion() -> None:
    budget = ResourceBudget(max_expanded_bytes=5)
    account = open_ingress_account(ingress_id="ingress.reopen", budget=budget)
    account = admit_ingress_member(
        account, member_name="accepted.bin", declared_expanded_bytes=3
    )
    before_rejection = account
    account = admit_ingress_member(
        account,
        member_name="rejected.bin",
        declared_expanded_bytes=4,
        memory_bytes=9,
        wall_time_ms=8,
    )
    assert account.ingress_status is IngressAccountStatus.PARTIAL_BLOCKED
    assert account.expanded_bytes_used == before_rejection.expanded_bytes_used
    assert account.streamed_bytes_used == before_rejection.streamed_bytes_used
    assert account.wall_time_ms_used == before_rejection.wall_time_ms_used
    assert account.memory_bytes_high_water == before_rejection.memory_bytes_high_water
    retained_exhaustions = account.exhaustions

    reopened = admit_ingress_member(
        account, member_name="later-small.bin", declared_expanded_bytes=1
    )
    assert reopened.ingress_status is IngressAccountStatus.OPEN
    assert reopened.exhaustions == retained_exhaustions
    assert not reopened.claims_complete_success
    with pytest.raises(ResourceBudgetError, match="budget exhaustion"):
        complete_ingress_account(reopened)


def test_duplicate_names_preserve_member_order_and_occurrence_multiplicity() -> None:
    account = open_ingress_account(
        ingress_id="ingress.duplicate-population",
        budget=ResourceBudget(max_duplicate_name_count=1),
    )
    account = admit_ingress_member(
        account, member_name="same.bin", declared_expanded_bytes=0
    )
    account = admit_ingress_member(
        account, member_name="same.bin", declared_expanded_bytes=0
    )
    assert account.duplicate_name_count == 1
    assert [member.member_name for member in account.members] == ["same.bin", "same.bin"]
    assert [member.is_duplicate_name for member in account.members] == [False, True]

    rejected_duplicate = admit_ingress_member(
        account, member_name="same.bin", declared_expanded_bytes=0
    )
    assert rejected_duplicate.ingress_status is IngressAccountStatus.PARTIAL_BLOCKED
    assert [member.member_name for member in rejected_duplicate.members] == [
        "same.bin",
        "same.bin",
        "same.bin",
    ]
    assert [member.disposition for member in rejected_duplicate.members] == [
        IngressMemberDisposition.ACCEPTED,
        IngressMemberDisposition.ACCEPTED,
        IngressMemberDisposition.REJECTED_BUDGET,
    ]
    assert rejected_duplicate.members[-1].is_duplicate_name is True
    assert rejected_duplicate.seen_names == ("same.bin",)
    assert rejected_duplicate.duplicate_name_count == 1

    reopened = admit_ingress_member(
        rejected_duplicate, member_name="later.bin", declared_expanded_bytes=0
    )
    assert reopened.ingress_status is IngressAccountStatus.OPEN
    assert [member.member_name for member in reopened.members] == [
        "same.bin",
        "same.bin",
        "same.bin",
        "later.bin",
    ]
    assert [member.member_name for member in reopened.accepted_members] == [
        "same.bin",
        "same.bin",
        "later.bin",
    ]
    assert [member.member_name for member in reopened.rejected_members] == ["same.bin"]
    assert reopened.seen_names == ("same.bin", "later.bin")
    assert reopened.duplicate_name_count == 1
    assert len(reopened.exhaustions) == 1


def test_default_stream_zero_compression_and_integer_ratio_floor_are_preserved() -> None:
    budget = ResourceBudget(max_expanded_bytes=100, max_compression_ratio=1)
    account = open_ingress_account(ingress_id="ingress.stream-default", budget=budget)
    default_stream = admit_ingress_member(
        account, member_name="zero-compression.bin", declared_expanded_bytes=100
    )
    assert default_stream.members[0].streamed_bytes == 100
    assert default_stream.exhaustions == ()

    floor_ratio = admit_ingress_member(
        open_ingress_account(ingress_id="ingress.ratio-floor", budget=budget),
        member_name="floor-ratio.bin",
        declared_expanded_bytes=19,
        compressed_bytes=10,
    )
    assert floor_ratio.ingress_status is IngressAccountStatus.OPEN
    assert floor_ratio.exhaustions == ()


def test_malformed_boolean_numeric_and_non_nfc_inputs_fail_loud() -> None:
    with pytest.raises(ResourceBudgetError, match="max_expanded_bytes.*positive int"):
        ResourceBudget(max_expanded_bytes=True)
    with pytest.raises(ResourceBudgetError, match="max_member_count.*positive int"):
        _resource_budget_with_runtime_count(ResourceBudget, 1.0)
    account = open_ingress_account(
        ingress_id="ingress.malformed", budget=ResourceBudget()
    )
    with pytest.raises(ResourceBudgetError, match="streamed_bytes.*non-negative int"):
        admit_ingress_member(
            account,
            member_name="bad-stream.bin",
            declared_expanded_bytes=1,
            streamed_bytes=True,
        )
    with pytest.raises(ResourceBudgetError, match="pathological_name must bool"):
        _admit_with_runtime_pathological_flag(
            admit_ingress_member,
            account,
            member_name="bad-pathological.bin",
            declared_expanded_bytes=1,
            pathological_name=1,
        )
    golden_bank = _golden_bank()
    golden_attempt = golden_bank.attempt
    with pytest.raises(ValueError, match="attempt_ordinal must be a positive int"):
        AttemptIdentity(
            waist_id=golden_attempt.waist_id,
            subject_root=golden_attempt.subject_root,
            operation_root=golden_attempt.operation_root,
            attempt_ordinal=True,
            policy_root=golden_attempt.policy_root,
        )
    with pytest.raises(ValueError, match="stripped NFC text"):
        IdempotencyBinding(
            key="e\u0301",
            subject_root=golden_bank.idempotency.subject_root,
            operation_root=golden_bank.idempotency.operation_root,
        )
    with pytest.raises(DurableOpFailureError, match="key must be stripped NFC text"):
        IdempotencyBinding(
            key=" retry-key ",
            subject_root=golden_bank.idempotency.subject_root,
            operation_root=golden_bank.idempotency.operation_root,
        )
