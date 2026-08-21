"""Declared/observed footprint and neutral operation-account carriers.

The existing apply seam owns mutation, receipts, and independent audits.  This
module composes those already-owned facts into a small neutral account for one
operation.  It never applies an operation, resolves a target, or promotes an
assessment into authority.

The account is intentionally internal evidence vocabulary.  It is not the
private RC0 transition-account implementation and it does not freeze a public
operation/account schema.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar, Literal, final

from lawvm.core.ir import LegalOperation
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    operation_storage_boundary_prefixes,
    path_has_prefix,
    paths_related,
    validate_tree_path,
)
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.operation_calculus import (
    OperationIdentityProjection,
    OperationOutcome,
    OperationOutcomeDisposition,
    project_operation_identity,
)
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.substrate.canonical_json import JsonValue, semantic_hash

class FootprintComparisonStatus(StrEnum):
    """Independent declared-vs-observed footprint status."""

    PROVED = "proved"
    VIOLATED = "violated"
    UNCHECKABLE = "uncheckable"


class AccountResidualCode(StrEnum):
    """Stable residual vocabulary for the neutral account composition seam."""

    DECLARED_FOOTPRINT_INCOMPLETE = "declared_footprint_incomplete"
    OBSERVED_FOOTPRINT_INCOMPLETE = "observed_footprint_incomplete"
    OBSERVED_OUTSIDE_DECLARED = "observed_outside_declared"
    APPLIED_WITHOUT_OBSERVED_WRITE = "applied_without_observed_write"
    NON_APPLIED_WITH_OBSERVED_WRITE = "non_applied_with_observed_write"
    OBSERVATION_AUDIT_MISMATCH = "observation_audit_mismatch"
    RECEIPT_AUDIT_MISMATCH = "receipt_audit_mismatch"
    RECEIPT_BINDING_MISMATCH = "receipt_binding_mismatch"
    RECEIPT_WITHOUT_APPLIED_OUTCOME = "receipt_without_applied_outcome"
    EXPECTED_PATH_UNOBSERVED = "expected_path_unobserved"
    MIGRATION_LINEAGE_UNACCOUNTED = "migration_lineage_unaccounted"
    NOOP_RECORD_MISSING = "noop_record_missing"
    REJECTED_RESIDUAL_MISSING = "rejected_residual_missing"
    OUTCOME_RESIDUAL_PRESENT = "outcome_residual_present"


OPERATION_FOOTPRINT_RULE_ID = "core.operation_footprint.declared_observed.v1"
NEUTRAL_TRANSITION_ACCOUNT_RULE_ID = "core.operation_account.neutral_transition.v1"
RECEIPT_PARENT_CHILD_LIST_RULE_ID = (
    "core.operation_observation.receipt_parent_child_list.v1"
)


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class AccountResidual:
    """One neutral-account residual; it never grants mutation authority."""

    code: AccountResidualCode | str
    detail: str
    source: Literal["footprint", "outcome", "receipt", "lineage", "account"]
    blocking: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, (AccountResidualCode, str)):
            raise TypeError("AccountResidual.code must be a string or AccountResidualCode")
        if type(self.detail) is not str or not self.detail.strip():
            raise ValueError("AccountResidual.detail must be non-empty text")
        if self.source not in {"footprint", "outcome", "receipt", "lineage", "account"}:
            raise ValueError("AccountResidual.source is not a supported account plane")
        if type(self.blocking) is not bool:
            raise TypeError("AccountResidual.blocking must be bool")


def _normalize_paths(paths: TreePaths, *, field_name: str) -> TreePaths:
    if type(paths) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple[TreePath, ...]")
    normalized: list[TreePath] = []
    seen: set[TreePath] = set()
    for index, path in enumerate(paths):
        if type(path) is not tuple:
            raise TypeError(f"{field_name}[{index}] must be exactly tuple")
        for step_index, step in enumerate(path):
            if (
                type(step) is not tuple
                or len(step) != 2
                or type(step[0]) is not str
                or type(step[1]) is not str
            ):
                raise TypeError(
                    f"{field_name}[{index}][{step_index}] must be a pair of strings"
                )
        issues = validate_tree_path(path, field_name=f"{field_name}[{index}]")
        if issues:
            raise ValueError("; ".join(issues))
        if path not in seen:
            seen.add(path)
            normalized.append(path)
    return tuple(normalized)


class ReceiptObservationRule(StrEnum):
    """Closed producer-receipt to independent-observation relations."""

    PARENT_CHILD_LIST = RECEIPT_PARENT_CHILD_LIST_RULE_ID


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReceiptObservationRelation:
    """Named relation binding a receipt claim to observed tree paths.

    The raw receipt footprint remains on ``NeutralTransitionAccount``.  This
    carrier records the separately owned observation-side projection so a
    parent child-list diff is not silently mistaken for the inserted/removed
    child path.  The account builder checks both path populations against the
    exact receipt and independent diff before accepting the relation.
    """

    producer_paths: TreePaths
    effective_paths: TreePaths
    rule: ReceiptObservationRule

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "producer_paths",
            _normalize_paths(self.producer_paths, field_name="producer_paths"),
        )
        object.__setattr__(
            self,
            "effective_paths",
            _normalize_paths(self.effective_paths, field_name="effective_paths"),
        )
        if type(self.rule) is not ReceiptObservationRule:
            raise TypeError("receipt observation rule must be closed")

    @property
    def rule_id(self) -> str:
        return self.rule.value

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "producer_paths": _path_projection(self.producer_paths),
            "effective_paths": _path_projection(self.effective_paths),
            "replay_authorized": False,
        }


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DeclaredFootprint:
    """Typed regions an operation declares it may mutate.

    ``target_paths`` are the storage-boundary prefixes computed by the shared
    core helper.  Non-target paths are explicit, separately named allowances;
    they cannot be smuggled into ``target_paths`` after observation.
    """

    target_paths: TreePaths
    migration_paths: TreePaths = ()
    recovery_paths: TreePaths = ()
    editorial_paths: TreePaths = ()
    # Exact operation paths expected to be represented by the observed diff.
    # This is distinct from the broader allowed storage prefixes above (for
    # example an INSERT observes its parent child-list path while its exact
    # target remains the expected operation path).
    expected_paths: TreePaths = ()
    complete: bool = True
    rule_ids: tuple[str, ...] = ()

    replay_authorized: ClassVar[bool] = False
    rule_id: ClassVar[str] = OPERATION_FOOTPRINT_RULE_ID

    @classmethod
    def from_operation(
        cls,
        operation: LegalOperation,
        *,
        recovery_paths: TreePaths = (),
        editorial_paths: TreePaths = (),
        complete: bool = True,
        rule_ids: tuple[str, ...] = (),
    ) -> DeclaredFootprint:
        """Derive target storage regions from typed operation fields only."""

        if type(operation) is not LegalOperation:
            raise TypeError("operation must be exactly LegalOperation")
        if type(complete) is not bool:
            raise TypeError("complete must be bool")
        target_paths = operation_storage_boundary_prefixes(operation)
        target_path: TreePath = tuple(
            (str(kind), str(label)) for kind, label in operation.target.path
        )

        # The observed tree diff for child-list edits is rooted at the parent
        # container, not at the child that was inserted or removed.  Keep the
        # legal target in the operation identity/outcome, but bind the
        # expected footprint to the path where an independent structural
        # observation can actually witness the change.  Otherwise an exact
        # INSERT/REPEAL can be incorrectly marked ``expected_path_unobserved``
        # even when its parent child-list diff is complete.
        if operation.action in {
            StructuralAction.INSERT,
            StructuralAction.REPEAL,
        }:
            expected_paths: tuple[TreePath, ...] = (target_path[:-1],)
        elif operation.action is StructuralAction.REPLACE and (
            operation.payload is not None
            and target_path
            and (
                str(operation.payload.kind),
                operation.payload.label or "",
            )
            != target_path[-1]
        ):
            expected_paths = (target_path[:-1],)
        else:
            expected_paths = (target_path,)
        migration_paths: tuple[TreePath, ...] = ()
        if operation.destination is not None:
            source_path = target_path
            destination_path = tuple(
                (str(kind), str(label)) for kind, label in operation.destination.path
            )
            migration_paths = (source_path, destination_path)
            expected_paths = (*expected_paths, *migration_paths)
        return cls(
            target_paths=target_paths,
            migration_paths=migration_paths,
            recovery_paths=recovery_paths,
            editorial_paths=editorial_paths,
            expected_paths=expected_paths,
            complete=complete,
            rule_ids=rule_ids,
        )

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "target_paths",
            _normalize_paths(self.target_paths, field_name="target_paths"),
        )
        object.__setattr__(
            self,
            "migration_paths",
            _normalize_paths(self.migration_paths, field_name="migration_paths"),
        )
        object.__setattr__(
            self,
            "recovery_paths",
            _normalize_paths(self.recovery_paths, field_name="recovery_paths"),
        )
        object.__setattr__(
            self,
            "editorial_paths",
            _normalize_paths(self.editorial_paths, field_name="editorial_paths"),
        )
        object.__setattr__(
            self,
            "expected_paths",
            _normalize_paths(self.expected_paths, field_name="expected_paths"),
        )
        if not self.expected_paths:
            object.__setattr__(self, "expected_paths", self.target_paths)
        if type(self.complete) is not bool:
            raise TypeError("DeclaredFootprint.complete must be bool")
        if type(self.rule_ids) is not tuple or any(
            type(rule_id) is not str or not rule_id.strip() for rule_id in self.rule_ids
        ):
            raise TypeError("DeclaredFootprint.rule_ids must be a tuple of non-empty strings")

    def with_fields(self, **changes: object) -> "DeclaredFootprint":
        """Named successor: patch init fields; re-fills empty expected_paths."""
        allowed = {
            "target_paths",
            "migration_paths",
            "recovery_paths",
            "editorial_paths",
            "expected_paths",
            "complete",
            "rule_ids",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(
                "DeclaredFootprint.with_fields() got unexpected field(s): "
                + ", ".join(sorted(unknown))
            )
        if "target_paths" in changes and "expected_paths" not in changes:
            changes = {**changes, "expected_paths": ()}
        return replace(self, **changes)  # type: ignore[arg-type]

    @property
    def all_paths(self) -> TreePaths:
        """Union of target and explicitly owned non-target regions."""

        return _normalize_paths(
            (
                *self.target_paths,
                *self.migration_paths,
                *self.recovery_paths,
                *self.editorial_paths,
            ),
            field_name="DeclaredFootprint.all_paths",
        )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservedFootprint:
    """Independent changed paths observed from the state transition."""

    changed_paths: TreePaths
    source: Literal["tree_diff", "observed_audit", "receipt", "char_span"]
    complete: bool = True

    replay_authorized: ClassVar[bool] = False
    rule_id: ClassVar[str] = OPERATION_FOOTPRINT_RULE_ID

    @classmethod
    def from_audit(cls, audit: ObservedWriteAudit) -> "ObservedFootprint":  # pep649-forward-ref: runtime-name / icontract
        if type(audit) is not ObservedWriteAudit:
            raise TypeError("audit must be exactly ObservedWriteAudit")
        return cls(
            changed_paths=audit.observed_changed_paths,
            source="observed_audit",
            complete=audit.audit_status != "violation" or not audit.unobserved_declared_paths,
        )

    @classmethod
    def from_receipt(cls, receipt: WriteReceipt) -> "ObservedFootprint":  # pep649-forward-ref: runtime-name / icontract
        if type(receipt) is not WriteReceipt:
            raise TypeError("receipt must be exactly WriteReceipt")
        return cls(changed_paths=receipt.declared_footprint, source="receipt")

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "changed_paths",
            _normalize_paths(self.changed_paths, field_name="ObservedFootprint.changed_paths"),
        )
        if self.source not in {"tree_diff", "observed_audit", "receipt", "char_span"}:
            raise ValueError("ObservedFootprint.source is not supported")
        if type(self.complete) is not bool:
            raise TypeError("ObservedFootprint.complete must be bool")


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class FootprintComparison:
    """Result of comparing independently observed paths with declarations."""

    status: FootprintComparisonStatus
    declared_paths: TreePaths
    observed_paths: TreePaths
    expected_paths: TreePaths = ()
    unexplained_paths: TreePaths = ()
    unobserved_paths: TreePaths = ()

    replay_authorized: ClassVar[bool] = False
    rule_id: ClassVar[str] = OPERATION_FOOTPRINT_RULE_ID

    def __post_init__(self) -> None:
        if type(self.status) is not FootprintComparisonStatus:
            raise TypeError("FootprintComparison.status must be FootprintComparisonStatus")
        object.__setattr__(
            self,
            "declared_paths",
            _normalize_paths(self.declared_paths, field_name="FootprintComparison.declared_paths"),
        )
        object.__setattr__(
            self,
            "observed_paths",
            _normalize_paths(self.observed_paths, field_name="FootprintComparison.observed_paths"),
        )
        object.__setattr__(
            self,
            "expected_paths",
            _normalize_paths(
                self.expected_paths,
                field_name="FootprintComparison.expected_paths",
            ),
        )
        object.__setattr__(
            self,
            "unexplained_paths",
            _normalize_paths(
                self.unexplained_paths,
                field_name="FootprintComparison.unexplained_paths",
            ),
        )
        object.__setattr__(
            self,
            "unobserved_paths",
            _normalize_paths(
                self.unobserved_paths,
                field_name="FootprintComparison.unobserved_paths",
            ),
        )
        if self.status is FootprintComparisonStatus.PROVED and (
            self.unexplained_paths or self.unobserved_paths
        ):
            raise ValueError("proved footprint comparison cannot carry unexplained paths")

    @property
    def holds(self) -> bool:
        return self.status is FootprintComparisonStatus.PROVED


def compare_footprints(
    declared: DeclaredFootprint,
    observed: ObservedFootprint,
    *,
    require_expected: bool = True,
) -> FootprintComparison:
    """Conservatively compare changed paths against declared regions."""

    if type(declared) is not DeclaredFootprint:
        raise TypeError("declared must be exactly DeclaredFootprint")
    if type(observed) is not ObservedFootprint:
        raise TypeError("observed must be exactly ObservedFootprint")
    if type(require_expected) is not bool:
        raise TypeError("require_expected must be bool")
    declared_paths = declared.all_paths
    expected_paths = declared.expected_paths if require_expected else ()
    unexplained = tuple(
        path
        for path in observed.changed_paths
        if not path_has_prefix(path, declared_paths)
    )
    unobserved = tuple(
        path
        for path in expected_paths
        if not any(
            not path or not observed_path or paths_related(path, observed_path)
            for observed_path in observed.changed_paths
        )
    )
    if not declared.complete:
        status = FootprintComparisonStatus.UNCHECKABLE
    elif unexplained or unobserved:
        status = FootprintComparisonStatus.VIOLATED
    elif not observed.complete:
        status = FootprintComparisonStatus.UNCHECKABLE
    else:
        status = FootprintComparisonStatus.PROVED
    return FootprintComparison(
        status=status,
        declared_paths=declared_paths,
        observed_paths=observed.changed_paths,
        expected_paths=expected_paths,
        unexplained_paths=unexplained,
        unobserved_paths=unobserved,
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class NeutralTransitionAccount:
    """Composed, non-authorizing evidence for one operation transition."""

    identity: OperationIdentityProjection
    outcome: OperationOutcome
    declared_footprint: DeclaredFootprint
    observed_footprint: ObservedFootprint
    footprint_comparison: FootprintComparison
    receipt: WriteReceipt | None = None
    receipt_footprint: ObservedFootprint | None = None
    receipt_observation: ReceiptObservationRelation | None = None
    observed_audit: ObservedWriteAudit | None = None
    lineage_event_ids: tuple[str, ...] = ()
    residuals: tuple[AccountResidual, ...] = ()
    account_root: str = ""

    replay_authorized: ClassVar[bool] = False
    rule_id: ClassVar[str] = NEUTRAL_TRANSITION_ACCOUNT_RULE_ID

    def __post_init__(self) -> None:
        if type(self.identity) is not OperationIdentityProjection:
            raise TypeError("NeutralTransitionAccount.identity must be OperationIdentityProjection")
        if type(self.outcome) is not OperationOutcome:
            raise TypeError("NeutralTransitionAccount.outcome must be OperationOutcome")
        if self.outcome.operation_identity != self.identity:
            raise ValueError(
                "NeutralTransitionAccount.outcome.operation_identity must match account.identity"
            )
        if type(self.declared_footprint) is not DeclaredFootprint:
            raise TypeError("NeutralTransitionAccount.declared_footprint must be DeclaredFootprint")
        if type(self.observed_footprint) is not ObservedFootprint:
            raise TypeError("NeutralTransitionAccount.observed_footprint must be ObservedFootprint")
        if type(self.footprint_comparison) is not FootprintComparison:
            raise TypeError("NeutralTransitionAccount.footprint_comparison must be FootprintComparison")
        if self.receipt is not None and type(self.receipt) is not WriteReceipt:
            raise TypeError("NeutralTransitionAccount.receipt must be WriteReceipt or None")
        if self.receipt_footprint is not None and type(self.receipt_footprint) is not ObservedFootprint:
            raise TypeError(
                "NeutralTransitionAccount.receipt_footprint must be ObservedFootprint or None"
            )
        if self.receipt is None and self.receipt_footprint is not None:
            raise ValueError("receipt footprint cannot exist without its receipt")
        if self.receipt_observation is not None and type(
            self.receipt_observation
        ) is not ReceiptObservationRelation:
            raise TypeError(
                "NeutralTransitionAccount.receipt_observation must be "
                "ReceiptObservationRelation or None"
            )
        if self.receipt is None and self.receipt_observation is not None:
            raise ValueError(
                "receipt observation relation cannot exist without its receipt"
            )
        if self.receipt_observation is not None and self.receipt is not None:
            if self.receipt_observation.producer_paths != self.receipt.declared_footprint:
                raise ValueError(
                    "receipt observation relation must preserve producer receipt paths"
                )
            if self.receipt_observation.effective_paths != self.observed_footprint.changed_paths:
                raise ValueError(
                    "receipt observation relation must project to observed paths"
                )
        if (
            self.receipt is not None
            and self.receipt_footprint is not None
            and self.receipt_footprint.changed_paths != self.receipt.declared_footprint
        ):
            raise ValueError("receipt footprint must preserve receipt declared paths")
        if self.observed_audit is not None and type(self.observed_audit) is not ObservedWriteAudit:
            raise TypeError(
                "NeutralTransitionAccount.observed_audit must be ObservedWriteAudit or None"
            )
        if type(self.lineage_event_ids) is not tuple or any(
            type(value) is not str or not value.strip() for value in self.lineage_event_ids
        ):
            raise TypeError(
                "NeutralTransitionAccount.lineage_event_ids must be non-empty strings"
            )
        if type(self.residuals) is not tuple or any(
            type(value) is not AccountResidual for value in self.residuals
        ):
            raise TypeError("NeutralTransitionAccount.residuals must contain AccountResidual")
        expected_root = _account_root(self._root_projection())
        if not self.account_root:
            object.__setattr__(self, "account_root", expected_root)
        elif self.account_root != expected_root:
            raise ValueError("NeutralTransitionAccount.account_root is stale")

    def _root_projection(self) -> dict[str, JsonValue]:
        return {
            "effect_id": self.identity.effect_id,
            "occurrence_id": self.identity.occurrence_id,
            "outcome": self.outcome.to_projection(),
            "declared_paths": _path_projection(self.declared_footprint.all_paths),
            "expected_paths": _path_projection(self.declared_footprint.expected_paths),
            "observed_paths": _path_projection(self.observed_footprint.changed_paths),
            "receipt_paths": (
                _path_projection(self.receipt_footprint.changed_paths)
                if self.receipt_footprint is not None
                else []
            ),
            "receipt_observation": (
                self.receipt_observation.to_projection()
                if self.receipt_observation is not None
                else None
            ),
            "footprint_status": self.footprint_comparison.status.value,
            "receipt_present": self.receipt is not None,
            "audit_status": self.observed_audit.audit_status
            if self.observed_audit is not None
            else "not_provided",
            "lineage_event_ids": list(self.lineage_event_ids),
            "residual_codes": [str(value.code) for value in self.residuals],
            "replay_authorized": False,
        }

    @property
    def qualified(self) -> bool:
        """Whether all supplied neutral checks are clean."""

        return (
            self.footprint_comparison.status is FootprintComparisonStatus.PROVED
            and not self.residuals
        )

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "account_root": self.account_root,
            **self._root_projection(),
            "residuals": [
                {
                    "code": str(value.code),
                    "detail": value.detail,
                    "source": value.source,
                    "blocking": value.blocking,
                }
                for value in self.residuals
            ],
            "replay_authorized": False,
        }


def _path_projection(paths: TreePaths) -> list[JsonValue]:
    return [
        [[kind, label] for kind, label in path]
        for path in paths
    ]


def _account_root(body: dict[str, JsonValue]) -> str:
    return semantic_hash(body)


def build_neutral_transition_account(
    *,
    operation: LegalOperation,
    outcome: OperationOutcome,
    identity: OperationIdentityProjection,
    declared_footprint: DeclaredFootprint,
    observed_footprint: ObservedFootprint,
    receipt: WriteReceipt | None = None,
    receipt_observation: ReceiptObservationRelation | None = None,
    observed_audit: ObservedWriteAudit | None = None,
    lineage_event_ids: tuple[str, ...] = (),
    residuals: tuple[AccountResidual, ...] = (),
) -> NeutralTransitionAccount:
    """Compose existing outcome/receipt/audit facts into a neutral account.

    ``operation`` is checked only for exact subject binding.  The function
    does not call any materializer and does not alter the outcome's disposition.
    """

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if type(outcome) is not OperationOutcome:
        raise TypeError("outcome must be exactly OperationOutcome")
    if type(identity) is not OperationIdentityProjection:
        raise TypeError("identity must be exactly OperationIdentityProjection")
    expected_identity = project_operation_identity(operation)
    if identity != expected_identity:
        raise ValueError("supplied identity is not the deterministic identity of operation")
    if outcome.operation_identity != identity:
        raise ValueError("outcome identity is not bound to supplied identity")
    if type(declared_footprint) is not DeclaredFootprint:
        raise TypeError("declared_footprint must be exactly DeclaredFootprint")
    if type(observed_footprint) is not ObservedFootprint:
        raise TypeError("observed_footprint must be exactly ObservedFootprint")
    if receipt_observation is not None and type(
        receipt_observation
    ) is not ReceiptObservationRelation:
        raise TypeError(
            "receipt_observation must be ReceiptObservationRelation or None"
        )
    if receipt is None and receipt_observation is not None:
        raise ValueError("receipt_observation requires a receipt")
    if receipt is not None and receipt_observation is not None:
        if receipt_observation.producer_paths != receipt.declared_footprint:
            raise ValueError(
                "receipt_observation producer paths differ from receipt footprint"
            )
        if receipt_observation.effective_paths != observed_footprint.changed_paths:
            raise ValueError(
                "receipt_observation effective paths differ from observed footprint"
            )
    if type(residuals) is not tuple or any(
        type(value) is not AccountResidual for value in residuals
    ):
        raise TypeError("residuals must contain AccountResidual")

    account_residuals = list(residuals)
    if outcome.disposition is OperationOutcomeDisposition.DECLARED_NOOP and outcome.no_op_record is None:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.NOOP_RECORD_MISSING,
                detail="declared-noop outcome has no typed NoOpRecord",
                source="outcome",
            )
        )
    if outcome.disposition is OperationOutcomeDisposition.REJECTED and not outcome.residuals:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.REJECTED_RESIDUAL_MISSING,
                detail="rejected outcome carries no residual or rejection witness",
                source="outcome",
            )
        )
    for outcome_residual in outcome.residuals:
        account_residuals.append(
            AccountResidual(
                code=f"{AccountResidualCode.OUTCOME_RESIDUAL_PRESENT}:{outcome_residual.code}",
                detail=outcome_residual.detail,
                source="outcome",
            )
        )

    comparison = compare_footprints(
        declared_footprint,
        observed_footprint,
        require_expected=outcome.disposition is OperationOutcomeDisposition.APPLIED,
    )
    receipt_footprint = (
        ObservedFootprint.from_receipt(receipt) if receipt is not None else None
    )
    if not declared_footprint.complete:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.DECLARED_FOOTPRINT_INCOMPLETE,
                detail="declared mutation regions are not complete enough for a proof",
                source="footprint",
            )
        )
    if not observed_footprint.complete:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.OBSERVED_FOOTPRINT_INCOMPLETE,
                detail="observed changed-path population is incomplete",
                source="footprint",
            )
        )
    if comparison.unexplained_paths:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.OBSERVED_OUTSIDE_DECLARED,
                detail=(
                    "independent observed paths escape the declared footprint: "
                    f"{comparison.unexplained_paths!r}"
                ),
                source="footprint",
            )
        )
    if comparison.unobserved_paths:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.EXPECTED_PATH_UNOBSERVED,
                detail=(
                    "expected operation paths have no observed or receipt witness: "
                    f"{comparison.unobserved_paths!r}"
                ),
                source="footprint",
            )
        )
    if outcome.disposition is OperationOutcomeDisposition.APPLIED:
        if not observed_footprint.changed_paths:
            account_residuals.append(
                AccountResidual(
                    code=AccountResidualCode.APPLIED_WITHOUT_OBSERVED_WRITE,
                    detail="applied outcome carries no independent observed changed path",
                    source="outcome",
                )
            )
    elif observed_footprint.changed_paths:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.NON_APPLIED_WITH_OBSERVED_WRITE,
                detail=(
                    "non-applied outcome carries observed changed paths; the state must "
                    "remain unasserted"
                ),
                source="outcome",
            )
        )
    if observed_audit is not None:
        audit_paths = observed_audit.observed_changed_paths
        if audit_paths != observed_footprint.changed_paths:
            account_residuals.append(
                AccountResidual(
                    code=AccountResidualCode.OBSERVATION_AUDIT_MISMATCH,
                    detail="observed audit paths differ from the supplied observed footprint",
                    source="receipt",
                )
            )
        if observed_audit.audit_status == "violation" and receipt_observation is None:
            account_residuals.append(
                AccountResidual(
                    code=AccountResidualCode.RECEIPT_AUDIT_MISMATCH,
                    detail="independent observed-vs-receipt audit reports a violation",
                    source="receipt",
                )
            )
    if (
        receipt is not None
        and receipt.declared_footprint != observed_footprint.changed_paths
        and receipt_observation is None
    ):
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.RECEIPT_AUDIT_MISMATCH,
                detail="receipt declared footprint differs from supplied observed footprint",
                source="receipt",
            )
        )
    if receipt is not None and receipt.op_id != operation.op_id:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.RECEIPT_BINDING_MISMATCH,
                detail=(
                    "receipt op_id is not bound to the exact operation subject: "
                    f"receipt={receipt.op_id!r} operation={operation.op_id!r}"
                ),
                source="receipt",
            )
        )
    if receipt is not None and outcome.disposition is not OperationOutcomeDisposition.APPLIED:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.RECEIPT_WITHOUT_APPLIED_OUTCOME,
                detail="a receipt is present for a declared-no-op or rejected outcome",
                source="receipt",
            )
        )
    if declared_footprint.migration_paths and not lineage_event_ids:
        account_residuals.append(
            AccountResidual(
                code=AccountResidualCode.MIGRATION_LINEAGE_UNACCOUNTED,
                detail="declared migration paths have no lineage event leaves",
                source="lineage",
            )
        )

    return NeutralTransitionAccount(
        identity=identity,
        outcome=outcome,
        declared_footprint=declared_footprint,
        observed_footprint=observed_footprint,
        footprint_comparison=comparison,
        receipt=receipt,
        receipt_footprint=receipt_footprint,
        receipt_observation=receipt_observation,
        observed_audit=observed_audit,
        lineage_event_ids=lineage_event_ids,
        residuals=tuple(account_residuals),
    )


# Explicit aliases for callers using the plan's neutral-account vocabulary.
TransitionAccount = NeutralTransitionAccount
DeclaredOperationFootprint = DeclaredFootprint
ObservedOperationFootprint = ObservedFootprint
NeutralOperationAccount = NeutralTransitionAccount
OperationTransitionAccount = NeutralTransitionAccount
build_transition_account = build_neutral_transition_account
declared_footprint_for = DeclaredFootprint.from_operation


__all__ = [
    "AccountResidual",
    "AccountResidualCode",
    "DeclaredFootprint",
    "DeclaredOperationFootprint",
    "FootprintComparison",
    "FootprintComparisonStatus",
    "NeutralTransitionAccount",
    "NeutralOperationAccount",
    "NEUTRAL_TRANSITION_ACCOUNT_RULE_ID",
    "OPERATION_FOOTPRINT_RULE_ID",
    "OperationTransitionAccount",
    "ObservedFootprint",
    "ObservedOperationFootprint",
    "ReceiptObservationRelation",
    "ReceiptObservationRule",
    "RECEIPT_PARENT_CHILD_LIST_RULE_ID",
    "TransitionAccount",
    "build_neutral_transition_account",
    "build_transition_account",
    "compare_footprints",
    "declared_footprint_for",
]
