"""Evidence-only CNF operation-congruence checking.

The canonical normative-form plan requires a second, independently accounted
path for a closed operation.  This module is that narrow boundary: it compares
two already-committed CNF projections with the typed operation outcome and a
neutral transition-account record.  It never calls replay, resolves a target,
parses source text, or turns a matching digest into authority.

The transition account is intentionally an input owned by the operation/account
owner.  Until that owner is independently qualified, a result is
``UNSUPPORTED`` rather than a positive equivalence claim.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue

from lawvm.core.cnf_foundation import CNFProjection, CNFStatus
from lawvm.core.ir import LegalOperation
from lawvm.core.mutation_boundary import TreePath, TreePaths
from lawvm.core.operation_account import NeutralTransitionAccount
from lawvm.core.operation_calculus import (
    NoOpRecord,
    OperationOutcome,
    OperationOutcomeDisposition,
    OperationOutcomeSubtype,
    project_operation_identity,
)
from lawvm.core.operation_closure import OperationFamily, operation_family
from lawvm.substrate.canonical_json import semantic_hash
from lawvm.substrate.roots import leaf_hash

class CNFCongruenceError(ValueError):
    """A malformed congruence carrier."""


class CNFCongruenceStatus(StrEnum):
    MATCHED = "matched"
    UNSUPPORTED = "unsupported"
    MISMATCH = "mismatch"
    INVALID = "invalid"


class CNFOperationAccountBindingStatus(StrEnum):
    """Status of the bounded operation-account-to-CNF bridge."""

    BOUND = "bound"
    BLOCKED = "blocked"


class CNFCongruenceResidualCode(StrEnum):
    BEFORE_BLOCKED = "CNF.CONGRUENCE_BEFORE_BLOCKED"
    AFTER_BLOCKED = "CNF.CONGRUENCE_AFTER_BLOCKED"
    OUTCOME_NOT_APPLIED = "CNF.CONGRUENCE_OUTCOME_NOT_APPLIED"
    OUTCOME_HAS_RESIDUAL = "CNF.CONGRUENCE_OUTCOME_HAS_RESIDUAL"
    NOOP_RECORD_MISSING = "CNF.CONGRUENCE_NOOP_RECORD_MISSING"
    NOOP_RECORD_NOT_IDEMPOTENT = "CNF.CONGRUENCE_NOOP_RECORD_NOT_IDEMPOTENT"
    NOOP_SUBTYPE_MISMATCH = "CNF.CONGRUENCE_NOOP_SUBTYPE_MISMATCH"
    NOOP_OPERATION_ACCOUNT_MISSING = "CNF.CONGRUENCE_NOOP_OPERATION_ACCOUNT_MISSING"
    NOOP_RECEIPT_PRESENT = "CNF.CONGRUENCE_NOOP_RECEIPT_PRESENT"
    NOOP_OBSERVED_WRITE = "CNF.CONGRUENCE_NOOP_OBSERVED_WRITE"
    NOOP_STATE_HEAD_MISMATCH = "CNF.CONGRUENCE_NOOP_STATE_HEAD_MISMATCH"
    NOOP_PROJECTION_MISMATCH = "CNF.CONGRUENCE_NOOP_PROJECTION_MISMATCH"
    EFFECT_ID_MISMATCH = "CNF.CONGRUENCE_EFFECT_ID_MISMATCH"
    OCCURRENCE_ID_MISMATCH = "CNF.CONGRUENCE_OCCURRENCE_ID_MISMATCH"
    BEFORE_PROJECTION_MISMATCH = "CNF.CONGRUENCE_BEFORE_PROJECTION_MISMATCH"
    AFTER_PROJECTION_MISMATCH = "CNF.CONGRUENCE_AFTER_PROJECTION_MISMATCH"
    STATE_HEAD_MISMATCH = "CNF.CONGRUENCE_STATE_HEAD_MISMATCH"
    FOOTPRINT_MISMATCH = "CNF.CONGRUENCE_FOOTPRINT_MISMATCH"
    ACCOUNT_INCOMPLETE = "CNF.CONGRUENCE_ACCOUNT_INCOMPLETE"
    ACCOUNT_OWNER_UNBOUND = "CNF.CONGRUENCE_ACCOUNT_OWNER_UNBOUND"
    OPERATION_ACCOUNT_UNQUALIFIED = "CNF.CONGRUENCE_OPERATION_ACCOUNT_UNQUALIFIED"
    OPERATION_ACCOUNT_ROOT_MISMATCH = "CNF.CONGRUENCE_OPERATION_ACCOUNT_ROOT_MISMATCH"
    OPERATION_ACCOUNT_ROOT_REDERIVATION_MISMATCH = (
        "CNF.CONGRUENCE_OPERATION_ACCOUNT_ROOT_REDERIVATION_MISMATCH"
    )
    ACCOUNT_ROOT_MISMATCH = "CNF.CONGRUENCE_ACCOUNT_ROOT_MISMATCH"
    DECLARED_FOOTPRINT_ROOT_MISMATCH = "CNF.CONGRUENCE_DECLARED_FOOTPRINT_ROOT_MISMATCH"
    OBSERVED_FOOTPRINT_ROOT_MISMATCH = "CNF.CONGRUENCE_OBSERVED_FOOTPRINT_ROOT_MISMATCH"
    OPERATION_FAMILY_UNSUPPORTED = "CNF.CONGRUENCE_OPERATION_FAMILY_UNSUPPORTED"


_DOMAIN_ACCOUNT = "lawvm.cnf.congruence.transition_account.v1"
_DOMAIN_RESULT = "lawvm.cnf.congruence.result.v1"
_DOMAIN_DECLARED_FOOTPRINT = "lawvm.cnf.congruence.declared_footprint.v1"
_DOMAIN_OBSERVED_FOOTPRINT = "lawvm.cnf.congruence.observed_footprint.v1"
CNF4_WHOLE_NODE_REPLACE_RULE_ID: Final[str] = (
    "lawvm.cnf.congruence.whole_node_replace.v1"
)
CNF4_WHOLE_NODE_INSERT_RULE_ID: Final[str] = (
    "lawvm.cnf.congruence.whole_node_insert.v1"
)


def _hash(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise CNFCongruenceError(f"{field_name} must be a sha256 content hash")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise CNFCongruenceError(f"{field_name} must contain hexadecimal digest") from exc
    return value


def _token(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip() or any(char.isspace() for char in value):
        raise CNFCongruenceError(f"{field_name} must be canonical non-empty text")
    return value


def _text(value: JsonValue, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise CNFCongruenceError(f"{field_name} must be canonical non-empty text")
    return value


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFTransitionAccount:
    """Independently-owned expected/observed transition commitments.

    ``complete`` is descriptive evidence, not a caller-granted capability.  A
    matching account is still reported as unsupported until an independent
    account owner binds its grammar and exclusions.
    """

    before_projection_root: str
    after_projection_root: str
    before_state_head: str
    after_state_head: str
    effect_id: str
    occurrence_id: str | None
    declared_footprint_root: str
    observed_footprint_root: str
    account_complete: bool
    account_owner_root: str | None = None
    account_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("before_projection_root", self.before_projection_root),
            ("after_projection_root", self.after_projection_root),
            ("before_state_head", self.before_state_head),
            ("after_state_head", self.after_state_head),
            ("effect_id", self.effect_id),
            ("declared_footprint_root", self.declared_footprint_root),
            ("observed_footprint_root", self.observed_footprint_root),
        ):
            _hash(value, f"transition_account.{name}")
        occurrence = None if self.occurrence_id is None else _hash(self.occurrence_id, "transition_account.occurrence_id")
        owner = None if self.account_owner_root is None else _hash(self.account_owner_root, "transition_account.account_owner_root")
        if type(self.account_complete) is not bool:
            raise CNFCongruenceError("transition_account.account_complete must be bool")
        object.__setattr__(self, "occurrence_id", occurrence)
        object.__setattr__(self, "account_owner_root", owner)
        object.__setattr__(self, "account_root", leaf_hash(_DOMAIN_ACCOUNT, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "before_projection_root": self.before_projection_root,
            "after_projection_root": self.after_projection_root,
            "before_state_head": self.before_state_head,
            "after_state_head": self.after_state_head,
            "effect_id": self.effect_id,
            "occurrence_id": self.occurrence_id,
            "declared_footprint_root": self.declared_footprint_root,
            "observed_footprint_root": self.observed_footprint_root,
            "account_complete": self.account_complete,
            "account_owner_root": self.account_owner_root,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"schema": "lawvm.cnf.congruence.transition_account.v1", **self._body(), "account_root": self.account_root}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFCongruenceRequest:
    before_projection: CNFProjection
    after_projection: CNFProjection
    outcome: OperationOutcome
    transition_account: CNFTransitionAccount
    operation_account: NeutralTransitionAccount | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.before_projection) is not CNFProjection:
            raise CNFCongruenceError("before_projection must be CNFProjection")
        if type(self.after_projection) is not CNFProjection:
            raise CNFCongruenceError("after_projection must be CNFProjection")
        if type(self.outcome) is not OperationOutcome:
            raise CNFCongruenceError("outcome must be OperationOutcome")
        if type(self.transition_account) is not CNFTransitionAccount:
            raise CNFCongruenceError("transition_account must be CNFTransitionAccount")
        if self.operation_account is not None and type(self.operation_account) is not NeutralTransitionAccount:
            raise CNFCongruenceError(
                "operation_account must be exactly NeutralTransitionAccount or None"
            )


def _footprint_projection(paths: TreePaths) -> list[JsonValue]:
    """Canonicalize a footprint as a path set, independent of input order."""

    ordered_paths: tuple[TreePath, ...] = tuple(sorted(paths))
    return [
        [[kind, label] for kind, label in path]
        for path in ordered_paths
    ]


def _footprint_root(domain: str, paths: TreePaths) -> str:
    return leaf_hash(domain, {"paths": _footprint_projection(paths)})


def _neutral_account_root(account: NeutralTransitionAccount) -> str:
    """Re-derive the neutral account commitment without trusting its root."""

    return semantic_hash(account._root_projection())


def _cnf_transition_account_root(account: CNFTransitionAccount) -> str:
    """Re-derive a CNF transition commitment from its typed body."""

    return leaf_hash(_DOMAIN_ACCOUNT, account._body())


def bind_cnf_operation_account(
    *,
    operation: LegalOperation,
    operation_account: NeutralTransitionAccount,
    before_projection: CNFProjection,
    after_projection: CNFProjection,
) -> CNFOperationAccountBinding:
    """Bind the existing apply-account owner to a closed CNF4 operation.

    CNF4 admits identity-preserving whole-node ``REPLACE`` and ``INSERT``.
    The operation/account owner supplies the typed outcome, observed tree
    footprint, receipt, and account root; this bridge never calls replay or
    derives a target from text.  ``REPEAL`` remains blocked until a selected-
    state owner supplies a typed tombstone/occupancy relation for the removed
    intrinsic identity.  If either projection or the operation account is
    blocked, the result retains typed residuals and no positive transition
    account is manufactured.
    """

    if type(operation) is not LegalOperation:
        raise CNFCongruenceError("operation must be exactly LegalOperation")
    if type(operation_account) is not NeutralTransitionAccount:
        raise CNFCongruenceError(
            "operation_account must be exactly NeutralTransitionAccount"
        )
    if type(before_projection) is not CNFProjection:
        raise CNFCongruenceError("before_projection must be exactly CNFProjection")
    if type(after_projection) is not CNFProjection:
        raise CNFCongruenceError("after_projection must be exactly CNFProjection")

    residuals: list[CNFCongruenceResidual] = []
    operation_identity = project_operation_identity(operation)
    expected_operation_account_root = _neutral_account_root(operation_account)
    if operation_account.account_root != expected_operation_account_root:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OPERATION_ACCOUNT_ROOT_REDERIVATION_MISMATCH,
                detail="neutral operation-account root does not rederive from its typed body",
                references=(operation_account.account_root, expected_operation_account_root),
            )
        )
    if operation_identity.effect_id != operation_account.identity.effect_id:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.EFFECT_ID_MISMATCH,
                detail="CNF4 operation identity does not match the neutral account effect",
                references=(
                    operation_identity.effect_id or "effect_id_missing",
                    operation_account.identity.effect_id or "account_effect_id_missing",
                ),
            )
        )
    if operation_identity.occurrence_id != operation_account.identity.occurrence_id:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OCCURRENCE_ID_MISMATCH,
                detail="CNF4 operation occurrence does not match the neutral account occurrence",
                references=(
                    operation_identity.occurrence_id or "occurrence_id_missing",
                    operation_account.identity.occurrence_id or "account_occurrence_id_missing",
                ),
            )
        )
    family = operation_family(operation)
    match family:
        case OperationFamily.REPLACE_NODE:
            if operation.payload is None:
                residuals.append(
                    CNFCongruenceResidual(
                        code=CNFCongruenceResidualCode.OPERATION_FAMILY_UNSUPPORTED,
                        detail="CNF4 whole-node REPLACE requires an identity-preserving payload",
                        references=(operation_account.identity.effect_id,),
                    )
                )
        case OperationFamily.INSERT_NODE:
            if operation.payload is None:
                residuals.append(
                    CNFCongruenceResidual(
                        code=CNFCongruenceResidualCode.OPERATION_FAMILY_UNSUPPORTED,
                        detail="CNF4 whole-node INSERT requires a typed payload",
                        references=(operation_account.identity.effect_id,),
                    )
                )
            elif (
                operation.target.special is not None
                or operation.text_patch is not None
                or operation.text_split is not None
                or operation.parameter_update is not None
                or operation.move_destination is not None
                or operation.payload.kind.__str__() != operation.target.leaf_kind()
                or (operation.payload.label or "") != operation.target.leaf_label()
            ):
                residuals.append(
                    CNFCongruenceResidual(
                        code=CNFCongruenceResidualCode.OPERATION_FAMILY_UNSUPPORTED,
                        detail="CNF4 whole-node INSERT requires a structural payload matching the target",
                        references=(operation_account.identity.effect_id,),
                    )
                )
        case _:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.OPERATION_FAMILY_UNSUPPORTED,
                    detail="CNF4 bounded bridge admits only identity-preserving whole-node REPLACE or INSERT",
                    references=(operation_account.identity.effect_id,),
                )
            )
    if family is OperationFamily.REPLACE_NODE and operation.payload is not None and (
        operation.target.special is not None
        or operation.text_patch is not None
        or operation.text_split is not None
        or operation.parameter_update is not None
        or operation.move_destination is not None
        or operation.payload.kind.__str__() != operation.target.leaf_kind()
        or (operation.payload.label or "") != operation.target.leaf_label()
    ):
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OPERATION_FAMILY_UNSUPPORTED,
                detail="CNF4 whole-node REPLACE requires identity-preserving structural payload",
                references=(operation_account.identity.effect_id,),
            )
        )

    outcome = operation_account.outcome
    if outcome.disposition is OperationOutcomeDisposition.DECLARED_NOOP:
        if outcome.subtype is not OperationOutcomeSubtype.DECLARED_NOOP:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_SUBTYPE_MISMATCH,
                    detail="CNF4 declared-noop requires the exact declared_noop outcome subtype",
                    references=(operation_account.account_root, str(outcome.subtype)),
                )
            )
        no_op_record = outcome.no_op_record
        if type(no_op_record) is not NoOpRecord:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_RECORD_MISSING,
                    detail="CNF4 declared-noop requires an exact typed NoOpRecord",
                    references=(operation_account.account_root,),
                )
            )
        elif no_op_record.idempotent is not True:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_RECORD_NOT_IDEMPOTENT,
                    detail="CNF4 declared-noop requires an idempotent NoOpRecord",
                    references=(operation_account.account_root, no_op_record.rule_id),
                )
            )
        if operation_account.receipt is not None:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_RECEIPT_PRESENT,
                    detail="CNF4 declared-noop cannot carry a landed receipt",
                    references=(operation_account.account_root, operation_account.receipt.op_id),
                )
            )
        if outcome.receipt_present:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_RECEIPT_PRESENT,
                    detail="CNF4 declared-noop outcome cannot claim a receipt",
                    references=(operation_account.account_root,),
                )
            )
        if operation_account.observed_footprint.changed_paths:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_OBSERVED_WRITE,
                    detail="CNF4 declared-noop cannot carry observed changed paths",
                    references=(operation_account.account_root,),
                )
            )
        if outcome.before_state_head != outcome.after_state_head:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_STATE_HEAD_MISMATCH,
                    detail="CNF4 declared-noop requires equal before/after state heads",
                    references=(outcome.before_state_head, outcome.after_state_head),
                )
            )
    elif outcome.disposition is not OperationOutcomeDisposition.APPLIED:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OUTCOME_NOT_APPLIED,
                detail="CNF4 bridge requires an applied or explicitly declared-noop outcome",
                references=(operation_account.account_root,),
            )
        )
    if outcome.residuals:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OUTCOME_HAS_RESIDUAL,
                detail="CNF4 operation outcome carries residuals",
                references=(operation_account.account_root,),
            )
        )
    if not operation_account.qualified:
        residual_codes = tuple(
            sorted(str(item.code) for item in operation_account.residuals)
        )
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OPERATION_ACCOUNT_UNQUALIFIED,
                detail="neutral operation account has blocking footprint, receipt, outcome, or lineage residuals",
                references=(operation_account.account_root, *residual_codes),
            )
        )
    if before_projection.status != CNFStatus.COMPLETE.value or before_projection.cnf_root is None:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.BEFORE_BLOCKED,
                detail="before CNF projection is blocked; no transition root can be bound",
                references=(before_projection.account.account_root,),
            )
        )
    if after_projection.status != CNFStatus.COMPLETE.value or after_projection.cnf_root is None:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.AFTER_BLOCKED,
                detail="after CNF projection is blocked; no transition root can be bound",
                references=(after_projection.account.account_root,),
            )
        )
    if (
        outcome.disposition is OperationOutcomeDisposition.DECLARED_NOOP
        and before_projection.cnf_root is not None
        and after_projection.cnf_root is not None
        and before_projection.cnf_root != after_projection.cnf_root
    ):
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.NOOP_PROJECTION_MISMATCH,
                detail="CNF4 declared-noop requires equal before/after CNF roots",
                references=(before_projection.cnf_root, after_projection.cnf_root),
            )
        )

    ordered_residuals = tuple(
        sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id)
    )
    if ordered_residuals:
        return CNFOperationAccountBinding(
            status=CNFOperationAccountBindingStatus.BLOCKED,
            operation_account_root=operation_account.account_root,
            transition_account=None,
            residuals=ordered_residuals,
        )

    if before_projection.cnf_root is None:
        raise ValueError(
            "CNF operation account binding requires a complete before CNF root"
        )
    if after_projection.cnf_root is None:
        raise ValueError(
            "CNF operation account binding requires a complete after CNF root"
        )
    transition_account = CNFTransitionAccount(
        before_projection_root=before_projection.cnf_root,
        after_projection_root=after_projection.cnf_root,
        before_state_head=operation_account.outcome.before_state_head,
        after_state_head=operation_account.outcome.after_state_head,
        effect_id=operation_account.identity.effect_id,
        occurrence_id=operation_account.identity.occurrence_id,
        declared_footprint_root=_footprint_root(
            _DOMAIN_DECLARED_FOOTPRINT,
            operation_account.declared_footprint.all_paths,
        ),
        observed_footprint_root=_footprint_root(
            _DOMAIN_OBSERVED_FOOTPRINT,
            operation_account.observed_footprint.changed_paths,
        ),
        account_complete=True,
        account_owner_root=operation_account.account_root,
    )
    return CNFOperationAccountBinding(
        status=CNFOperationAccountBindingStatus.BOUND,
        operation_account_root=operation_account.account_root,
        transition_account=transition_account,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFCongruenceResidual:
    code: CNFCongruenceResidualCode
    detail: str
    references: tuple[str, ...] = ()
    residual_id: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.code, CNFCongruenceResidualCode):
            raise CNFCongruenceError("congruence residual code must be CNFCongruenceResidualCode")
        _text(self.detail, "congruence residual detail")
        references = tuple(self.references)
        if not all(type(item) is str and item.strip() for item in references):
            raise CNFCongruenceError("congruence residual references must be non-empty strings")
        object.__setattr__(self, "references", references)
        object.__setattr__(self, "residual_id", leaf_hash(_DOMAIN_RESULT, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {"code": self.code.value, "detail": self.detail, "references": list(self.references)}

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"schema": "lawvm.cnf.congruence.residual.v1", **self._body(), "residual_id": self.residual_id}


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFOperationAccountBinding:
    """Result of binding the existing neutral operation account to CNF.

    The operation account is the owner of apply outcomes, receipts, and typed
    mutation footprints.  This bridge merely binds those commitments to two
    already-produced CNF projections.  It does not apply the operation, derive
    identity, or grant a replay permit.  A blocked bridge keeps its residuals
    and carries no transition account, so callers cannot accidentally treat a
    missing projection/account as a positive congruence input.
    """

    status: CNFOperationAccountBindingStatus
    operation_account_root: str
    transition_account: CNFTransitionAccount | None
    residuals: tuple[CNFCongruenceResidual, ...] = ()

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CNFOperationAccountBindingStatus):
            raise CNFCongruenceError(
                "operation-account binding status must be CNFOperationAccountBindingStatus"
            )
        _hash(self.operation_account_root, "operation_account_binding.operation_account_root")
        if self.transition_account is not None and type(self.transition_account) is not CNFTransitionAccount:
            raise CNFCongruenceError(
                "operation-account binding transition_account must be CNFTransitionAccount or None"
            )
        residuals = tuple(self.residuals)
        if any(type(item) is not CNFCongruenceResidual for item in residuals):
            raise CNFCongruenceError(
                "operation-account binding residuals must be typed CNFCongruenceResidual values"
            )
        object.__setattr__(self, "residuals", residuals)
        if self.status is CNFOperationAccountBindingStatus.BOUND:
            if self.transition_account is None or residuals:
                raise CNFCongruenceError(
                    "bound operation-account binding requires an account and no residuals"
                )
        elif self.transition_account is not None:
            raise CNFCongruenceError(
                "blocked operation-account binding cannot carry a transition account"
            )

    @property
    def qualified(self) -> bool:
        return self.status is CNFOperationAccountBindingStatus.BOUND

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.cnf.congruence.operation_account_binding.v1",
            "status": self.status.value,
            "operation_account_root": self.operation_account_root,
            "transition_account_root": (
                self.transition_account.account_root
                if self.transition_account is not None
                else None
            ),
            "residuals": [item.residual_id for item in self.residuals],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class CNFCongruenceResult:
    status: CNFCongruenceStatus
    residuals: tuple[CNFCongruenceResidual, ...]
    before_projection_root: str
    after_projection_root: str
    account_root: str
    result_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.status, CNFCongruenceStatus):
            raise CNFCongruenceError("result status must CNFCongruenceStatus")
        for name, value in (
            ("before_projection_root", self.before_projection_root),
            ("after_projection_root", self.after_projection_root),
            ("account_root", self.account_root),
        ):
            _hash(value, f"result.{name}")
        if type(self.residuals) is not tuple or not all(type(item) is CNFCongruenceResidual for item in self.residuals):
            raise CNFCongruenceError("result residuals must be typed tuple")
        object.__setattr__(self, "result_root", leaf_hash(_DOMAIN_RESULT, self._body()))

    @property
    def matched(self) -> bool:
        return self.status is CNFCongruenceStatus.MATCHED

    def _body(self) -> dict[str, JsonValue]:
        return {
            "status": self.status.value,
            "residuals": [item.residual_id for item in self.residuals],
            "before_projection_root": self.before_projection_root,
            "after_projection_root": self.after_projection_root,
            "account_root": self.account_root,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {"schema": "lawvm.cnf.congruence.result.v1", **self._body(), "result_root": self.result_root}


def check_cnf_operation_congruence(request: CNFCongruenceRequest) -> CNFCongruenceResult:
    """Compare the two committed paths without replay or semantic re-derivation."""

    if type(request) is not CNFCongruenceRequest:
        raise CNFCongruenceError("request must be CNFCongruenceRequest")
    before = request.before_projection
    after = request.after_projection
    outcome = request.outcome
    account = request.transition_account
    residuals: list[CNFCongruenceResidual] = []
    operation_account = request.operation_account

    expected_account_root = _cnf_transition_account_root(account)
    if account.account_root != expected_account_root:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.ACCOUNT_ROOT_MISMATCH,
                detail="CNF transition-account root does not rederive from its typed body",
                references=(account.account_root, expected_account_root),
            )
        )

    if operation_account is not None:
        expected_operation_account_root = _neutral_account_root(operation_account)
        if operation_account.account_root != expected_operation_account_root:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.OPERATION_ACCOUNT_ROOT_REDERIVATION_MISMATCH,
                    detail="neutral operation-account root does not rederive from its typed body",
                    references=(operation_account.account_root, expected_operation_account_root),
                )
            )
        if account.account_owner_root != operation_account.account_root:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.OPERATION_ACCOUNT_ROOT_MISMATCH,
                    detail="CNF transition account is not bound to the exact neutral operation-account root",
                    references=(
                        account.account_owner_root or "",
                        operation_account.account_root,
                    ),
                )
            )
        if not operation_account.qualified:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.OPERATION_ACCOUNT_UNQUALIFIED,
                    detail="neutral operation account carries residuals and cannot support positive congruence",
                    references=(
                        operation_account.account_root,
                        *sorted(str(item.code) for item in operation_account.residuals),
                    ),
                )
            )
        expected_declared_root = _footprint_root(
            _DOMAIN_DECLARED_FOOTPRINT,
            operation_account.declared_footprint.all_paths,
        )
        expected_observed_root = _footprint_root(
            _DOMAIN_OBSERVED_FOOTPRINT,
            operation_account.observed_footprint.changed_paths,
        )
        if account.declared_footprint_root != expected_declared_root:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.DECLARED_FOOTPRINT_ROOT_MISMATCH,
                    detail="declared footprint root does not rederive from the neutral operation account",
                    references=(account.declared_footprint_root, expected_declared_root),
                )
            )
        if account.observed_footprint_root != expected_observed_root:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.OBSERVED_FOOTPRINT_ROOT_MISMATCH,
                    detail="observed footprint root does not rederive from the neutral operation account",
                    references=(account.observed_footprint_root, expected_observed_root),
                )
            )

    if before.status != CNFStatus.COMPLETE.value or before.account.cnf_root is None:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.BEFORE_BLOCKED,
                detail="before CNF projection is blocked or has no positive root",
            )
        )
    if after.status != CNFStatus.COMPLETE.value or after.account.cnf_root is None:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.AFTER_BLOCKED,
                detail="after CNF projection is blocked or has no positive root",
            )
        )
    is_declared_noop = outcome.disposition is OperationOutcomeDisposition.DECLARED_NOOP
    if outcome.disposition not in {
        OperationOutcomeDisposition.APPLIED,
        OperationOutcomeDisposition.DECLARED_NOOP,
    }:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OUTCOME_NOT_APPLIED,
                detail="congruence requires an applied operation outcome",
            )
        )
    if is_declared_noop:
        if operation_account is None:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_OPERATION_ACCOUNT_MISSING,
                    detail="CNF4 declared-noop requires the qualified neutral operation account",
                )
            )
        if outcome.subtype is not OperationOutcomeSubtype.DECLARED_NOOP:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_SUBTYPE_MISMATCH,
                    detail="CNF4 declared-noop requires the exact declared_noop outcome subtype",
                    references=(str(outcome.subtype),),
                )
            )
        no_op_record = outcome.no_op_record
        if type(no_op_record) is not NoOpRecord:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_RECORD_MISSING,
                    detail="CNF4 declared-noop requires an exact typed NoOpRecord",
                )
            )
        elif no_op_record.idempotent is not True:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_RECORD_NOT_IDEMPOTENT,
                    detail="CNF4 declared-noop requires an idempotent NoOpRecord",
                    references=(no_op_record.rule_id,),
                )
            )
        if outcome.before_state_head != outcome.after_state_head:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_STATE_HEAD_MISMATCH,
                    detail="CNF4 declared-noop requires equal before/after state heads",
                    references=(outcome.before_state_head, outcome.after_state_head),
                )
            )
        if outcome.receipt_present:
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_RECEIPT_PRESENT,
                    detail="CNF4 declared-noop outcome cannot claim a receipt",
                )
            )
        if (
            before.account.cnf_root is not None
            and after.account.cnf_root is not None
            and before.account.cnf_root != after.account.cnf_root
        ):
            residuals.append(
                CNFCongruenceResidual(
                    code=CNFCongruenceResidualCode.NOOP_PROJECTION_MISMATCH,
                    detail="CNF4 declared-noop requires equal before/after CNF roots",
                    references=(before.account.cnf_root, after.account.cnf_root),
                )
            )
        if operation_account is not None:
            if operation_account.outcome != outcome:
                residuals.append(
                    CNFCongruenceResidual(
                        code=CNFCongruenceResidualCode.NOOP_SUBTYPE_MISMATCH,
                        detail="CNF4 declared-noop account outcome must bind the checked outcome exactly",
                        references=(operation_account.account_root,),
                    )
                )
            if operation_account.receipt is not None:
                residuals.append(
                    CNFCongruenceResidual(
                        code=CNFCongruenceResidualCode.NOOP_RECEIPT_PRESENT,
                        detail="CNF4 declared-noop cannot carry a landed receipt",
                        references=(operation_account.receipt.op_id,),
                    )
                )
            if operation_account.observed_footprint.changed_paths:
                residuals.append(
                    CNFCongruenceResidual(
                        code=CNFCongruenceResidualCode.NOOP_OBSERVED_WRITE,
                        detail="CNF4 declared-noop cannot carry observed changed paths",
                    )
                )
    if outcome.residuals:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OUTCOME_HAS_RESIDUAL,
                detail="operation outcome carries blocking residuals",
            )
        )
    if outcome.effect_id != account.effect_id:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.EFFECT_ID_MISMATCH,
                detail="transition account effect id differs from the typed operation outcome",
                references=(outcome.effect_id, account.effect_id),
            )
        )
    if outcome.occurrence_id != account.occurrence_id:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.OCCURRENCE_ID_MISMATCH,
                detail="transition account occurrence id differs from the typed operation outcome",
                references=tuple(
                    item
                    for item in (outcome.occurrence_id, account.occurrence_id)
                    if item is not None
                ),
            )
        )
    if before.account.cnf_root != account.before_projection_root:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.BEFORE_PROJECTION_MISMATCH,
                detail="before projection root differs from the independently accounted transition",
                references=(
                    before.account.cnf_root or "",
                    account.before_projection_root,
                ),
            )
        )
    if after.account.cnf_root != account.after_projection_root:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.AFTER_PROJECTION_MISMATCH,
                detail="after projection root differs from the independently accounted transition",
                references=(
                    after.account.cnf_root or "",
                    account.after_projection_root,
                ),
            )
        )
    if outcome.before_state_head != account.before_state_head or outcome.after_state_head != account.after_state_head:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.STATE_HEAD_MISMATCH,
                detail="typed outcome state heads differ from the transition account",
                references=(
                    outcome.before_state_head,
                    outcome.after_state_head,
                    account.before_state_head,
                    account.after_state_head,
                ),
            )
        )
    # Legacy callers supplied one undifferentiated footprint commitment.  The
    # owner-bound CNF4 lane deliberately uses domain-separated declared and
    # observed roots; their relationship is proved by the neutral account's
    # typed FootprintComparison rather than by comparing unlike hashes.
    if operation_account is None and account.declared_footprint_root != account.observed_footprint_root:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.FOOTPRINT_MISMATCH,
                detail="declared and observed mutation footprints differ",
            )
        )
    if not account.account_complete:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.ACCOUNT_INCOMPLETE,
                detail="transition account is not complete",
            )
        )
    if account.account_owner_root is None:
        residuals.append(
            CNFCongruenceResidual(
                code=CNFCongruenceResidualCode.ACCOUNT_OWNER_UNBOUND,
                detail="canonical transition-account owner is not bound; equality remains unsupported",
            )
        )

    unique = tuple(sorted({item.residual_id: item for item in residuals}.values(), key=lambda item: item.residual_id))
    if any(item.code is CNFCongruenceResidualCode.ACCOUNT_OWNER_UNBOUND for item in unique):
        status = CNFCongruenceStatus.UNSUPPORTED
    elif unique:
        status = CNFCongruenceStatus.MISMATCH
    else:
        status = CNFCongruenceStatus.MATCHED
    return CNFCongruenceResult(
        status=status,
        residuals=unique,
        before_projection_root=account.before_projection_root,
        after_projection_root=account.after_projection_root,
        account_root=account.account_root,
    )


__all__ = [
    "CNF4_WHOLE_NODE_INSERT_RULE_ID",
    "CNF4_WHOLE_NODE_REPLACE_RULE_ID",
    "CNFCongruenceError",
    "CNFCongruenceRequest",
    "CNFCongruenceResidual",
    "CNFCongruenceResidualCode",
    "CNFCongruenceResult",
    "CNFCongruenceStatus",
    "CNFOperationAccountBinding",
    "CNFOperationAccountBindingStatus",
    "CNFTransitionAccount",
    "bind_cnf_operation_account",
    "check_cnf_operation_congruence",
]
