"""FI-C0B canonical INSERT apply observations and population accounting.

This module is deliberately Finland-local.  It observes the already-owned
resolved-op apply boundary and joins the resulting compact records to the
canonical ``LegalOperation`` INSERT denominator through the intrinsic
operation-identity projection.  Nothing in this module is replay authority.
"""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar, cast
from collections.abc import Iterable, Sequence

from lawvm.substrate.canonical_json import JsonValue
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.observed_write_audit import ObservedWriteAudit
from lawvm.core.operation_calculus import (
    OperationIdentityProjection,
    project_operation_identity,
)
from lawvm.core.phase_result import Finding
from lawvm.core.provenance import MigrationEvent, OperationSource, SourceAnchor
from lawvm.core.promotion_chain_carriers.hashing import JsonValue, canonical_json_hash
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.write_receipt import WriteReceipt
from lawvm.finland.ops import FailedOp
from lawvm.finland.promotion_apply_occurrence import (
    FiLandedWriteEvidence,
    FiMutationBoundaryDisposition,
)

FI_CREATION_C0B_RULE_ID = "fi.creation.c0b.canonical_apply_population.v1"


class FiCreationOccupancy(StrEnum):
    UNKNOWN = "unknown"
    ABSENT = "absent"
    PRESENT = "present"
    SUBSTANTIVE = "substantive"


class FiCreationApplyDisposition(StrEnum):
    APPLIED = "applied"
    APPLY_FAILED = "apply_failed"
    NO_APPLY_PASS = "no_apply_pass"
    APPLY_EXCEPTION = "apply_exception"


class FiCreationCoverageDisposition(StrEnum):
    COMPLETE = "complete"
    RESIDUAL = "residual"


class FiCreationPopulationDisposition(StrEnum):
    ELIGIBLE_CREATION_CANDIDATE = "eligible_creation_candidate"
    NOT_INSERT = "not_insert"
    IDENTITY_UNRESOLVED = "identity_unresolved"
    NOT_SENT_TO_APPLY = "not_sent_to_apply"
    APPLY_FAILED = "apply_failed"
    NO_WRITE = "no_write"
    PARENT_ABSENT = "parent_absent"
    TARGET_OCCUPIED = "target_occupied"
    TARGET_BINDING_MISMATCH = "target_binding_mismatch"
    POST_TARGET_NOT_SUBSTANTIVE = "post_target_not_substantive"
    RECEIPT_INCOMPLETE = "receipt_incomplete"
    AUDIT_VIOLATION = "audit_violation"
    CHANGED_PATH_OUTSIDE_TARGET = "changed_path_outside_target"
    BLOCKING_FINDING = "blocking_finding"
    MIGRATION_PRESENT = "migration_present"
    SOURCE_POPULATION_INCOMPLETE = "source_population_incomplete"


@dataclass(frozen=True, slots=True)
class FiCreationSourceFooting:
    """Detached source footing; never carries source bytes or a source tree."""

    statute_id: str
    effective: str
    source_artifact_id: str
    byte_offset: int
    byte_len: int
    quote_hash: str

    def __post_init__(self) -> None:
        for name, value in (
            ("statute_id", self.statute_id),
            ("effective", self.effective),
            ("source_artifact_id", self.source_artifact_id),
            ("quote_hash", self.quote_hash),
        ):
            if type(value) is not str:
                raise TypeError(f"{name} must be exactly str")
        if type(self.byte_offset) is not int or self.byte_offset < -1:
            raise ValueError("byte_offset must be -1 or a non-negative integer")
        if type(self.byte_len) is not int or self.byte_len < -1:
            raise ValueError("byte_len must be -1 or a non-negative integer")


@dataclass(frozen=True, slots=True)
class FiCreationCanonicalMember:
    """Compact denominator member captured before temporal projection rewrites."""

    identity: OperationIdentityProjection
    source: FiCreationSourceFooting
    target_path: TreePath

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    authority: ClassVar[str] = "observation_only"

    def __post_init__(self) -> None:
        if type(self.identity) is not OperationIdentityProjection:
            raise TypeError("identity must be OperationIdentityProjection")
        if type(self.source) is not FiCreationSourceFooting:
            raise TypeError("source must be FiCreationSourceFooting")
        _validate_paths(self.target_path, field_name="target_path")


@dataclass(frozen=True, slots=True)
class FiCreationApplyObservation:
    """Compact observation emitted once for every resolved INSERT apply pass."""

    identity: OperationIdentityProjection | None
    source: FiCreationSourceFooting
    target_path: TreePath
    apply_disposition: FiCreationApplyDisposition
    before_state_root: str
    after_state_root: str
    parent_before: FiCreationOccupancy
    target_before: FiCreationOccupancy
    target_after: FiCreationOccupancy
    receipt_root: str
    receipt_declared_paths: tuple[TreePath, ...]
    audit_root: str
    audit_status: str
    audit_rule_ids: tuple[str, ...]
    changed_path_root: str
    boundary_disposition: str
    boundary_rule_ids: tuple[str, ...]
    created_subtree_root: str
    finding_root: str
    finding_codes: tuple[str, ...]
    blocking_finding_codes: tuple[str, ...]
    failure_root: str
    failure_codes: tuple[str, ...]
    migration_root: str
    migration_count: int
    coverage: FiCreationCoverageDisposition
    residual_codes: tuple[str, ...] = ()

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    authority: ClassVar[str] = "observation_only"

    def __post_init__(self) -> None:
        if self.identity is not None and type(self.identity) is not OperationIdentityProjection:
            raise TypeError("identity must be OperationIdentityProjection or None")
        if type(self.source) is not FiCreationSourceFooting:
            raise TypeError("source must be FiCreationSourceFooting")
        _validate_paths(self.target_path, field_name="target_path")
        if type(self.apply_disposition) is not FiCreationApplyDisposition:
            raise TypeError("apply_disposition must be FiCreationApplyDisposition")
        if type(self.receipt_declared_paths) is not tuple:
            raise TypeError("receipt_declared_paths must be a tuple of paths")
        for path in self.receipt_declared_paths:
            _validate_paths(path, field_name="receipt_declared_paths")
        for name, value in (
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
            ("receipt_root", self.receipt_root),
            ("audit_root", self.audit_root),
            ("changed_path_root", self.changed_path_root),
            ("finding_root", self.finding_root),
            ("failure_root", self.failure_root),
            ("migration_root", self.migration_root),
            ("created_subtree_root", self.created_subtree_root),
        ):
            if type(value) is not str:
                raise TypeError(f"{name} must be exactly str")
        for name, value in (
            ("parent_before", self.parent_before),
            ("target_before", self.target_before),
            ("target_after", self.target_after),
        ):
            if type(value) is not FiCreationOccupancy:
                raise TypeError(f"{name} must be FiCreationOccupancy")
        if type(self.coverage) is not FiCreationCoverageDisposition:
            raise TypeError("coverage must be FiCreationCoverageDisposition")
        if type(self.migration_count) is not int or self.migration_count < 0:
            raise ValueError("migration_count must be non-negative")
        _validate_text_tuple(self.audit_rule_ids, "audit_rule_ids")
        _validate_text_tuple(self.boundary_rule_ids, "boundary_rule_ids")
        _validate_text_tuple(self.finding_codes, "finding_codes")
        _validate_text_tuple(self.blocking_finding_codes, "blocking_finding_codes")
        _validate_text_tuple(self.failure_codes, "failure_codes")
        _validate_text_tuple(self.residual_codes, "residual_codes")
        if self.authority != "observation_only":
            raise ValueError("FI-C0B observations have observation_only authority")

    def to_projection(self) -> dict[str, JsonValue]:
        """Return a JSON-safe observation projection without semantic authority."""

        return {
            "schema": "lawvm.fi.creation.apply_observation.v1",
            "rule_id": FI_CREATION_C0B_RULE_ID,
            "identity": self.identity.to_projection() if self.identity is not None else None,
            "source": {
                "statute_id": self.source.statute_id,
                "effective": self.source.effective,
                "source_artifact_id": self.source.source_artifact_id,
                "byte_offset": self.source.byte_offset,
                "byte_len": self.source.byte_len,
                "quote_hash": self.source.quote_hash,
            },
            "target_path": [list(path) for path in self.target_path],
            "apply_disposition": self.apply_disposition.value,
            "before_state_root": self.before_state_root,
            "after_state_root": self.after_state_root,
            "parent_before": self.parent_before.value,
            "target_before": self.target_before.value,
            "target_after": self.target_after.value,
            "receipt_root": self.receipt_root,
            "receipt_declared_paths": [list(path) for path in self.receipt_declared_paths],
            "audit_root": self.audit_root,
            "audit_status": self.audit_status,
            "audit_rule_ids": list(self.audit_rule_ids),
            "changed_path_root": self.changed_path_root,
            "boundary_disposition": self.boundary_disposition,
            "boundary_rule_ids": list(self.boundary_rule_ids),
            "created_subtree_root": self.created_subtree_root,
            "finding_root": self.finding_root,
            "finding_codes": list(self.finding_codes),
            "blocking_finding_codes": list(self.blocking_finding_codes),
            "failure_root": self.failure_root,
            "failure_codes": list(self.failure_codes),
            "migration_root": self.migration_root,
            "migration_count": self.migration_count,
            "coverage": self.coverage.value,
            "residual_codes": list(self.residual_codes),
            "authority": self.authority,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class FiCreationPopulationRow:
    """One terminal row for one canonical INSERT denominator member."""

    identity: OperationIdentityProjection | None
    source: FiCreationSourceFooting
    target_path: TreePath
    disposition: FiCreationPopulationDisposition
    observation: FiCreationApplyObservation | None
    residual_codes: tuple[str, ...] = ()

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    authority: ClassVar[str] = "observation_only"

    def __post_init__(self) -> None:
        if self.identity is not None and type(self.identity) is not OperationIdentityProjection:
            raise TypeError("identity must be OperationIdentityProjection or None")
        if type(self.source) is not FiCreationSourceFooting:
            raise TypeError("source must be FiCreationSourceFooting")
        _validate_paths(self.target_path, field_name="target_path")
        if type(self.disposition) is not FiCreationPopulationDisposition:
            raise TypeError("disposition must be FiCreationPopulationDisposition")
        if self.observation is not None and type(self.observation) is not FiCreationApplyObservation:
            raise TypeError("observation must be FiCreationApplyObservation or None")
        _validate_text_tuple(self.residual_codes, "residual_codes")


@dataclass(frozen=True, slots=True)
class FiCreationPopulationAccount:
    """Conserved canonical INSERT denominator and apply join account."""

    canonical_insert_count: int
    rows: tuple[FiCreationPopulationRow, ...]
    orphan_apply_observations: tuple[FiCreationApplyObservation, ...]
    apply_observation_count: int
    joined_apply_observation_count: int
    source_population_complete: bool
    account_root: str

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    authority: ClassVar[str] = "observation_only"

    def __post_init__(self) -> None:
        if type(self.canonical_insert_count) is not int or self.canonical_insert_count < 0:
            raise ValueError("canonical_insert_count must be non-negative")
        if type(self.rows) is not tuple or any(type(row) is not FiCreationPopulationRow for row in self.rows):
            raise TypeError("rows must be a tuple of FiCreationPopulationRow")
        if type(self.orphan_apply_observations) is not tuple or any(
            type(item) is not FiCreationApplyObservation for item in self.orphan_apply_observations
        ):
            raise TypeError("orphan_apply_observations must be a tuple of observations")
        if len(self.rows) != self.canonical_insert_count:
            raise ValueError("canonical INSERT denominator does not equal terminal row count")
        if type(self.apply_observation_count) is not int or self.apply_observation_count < 0:
            raise ValueError("apply_observation_count must be non-negative")
        if type(self.joined_apply_observation_count) is not int or self.joined_apply_observation_count < 0:
            raise ValueError("joined_apply_observation_count must be non-negative")
        if self.joined_apply_observation_count + len(self.orphan_apply_observations) != self.apply_observation_count:
            raise ValueError("apply observation conservation account is not closed")
        if type(self.source_population_complete) is not bool:
            raise TypeError("source_population_complete must be bool")
        if type(self.account_root) is not str or not self.account_root.startswith("sha256:"):
            raise ValueError("account_root must be a canonical content hash")
        if self.authority != "observation_only":
            raise ValueError("FI-C0B accounts have observation_only authority")

    @property
    def eligible_rows(self) -> tuple[FiCreationPopulationRow, ...]:
        return tuple(
            row
            for row in self.rows
            if row.disposition is FiCreationPopulationDisposition.ELIGIBLE_CREATION_CANDIDATE
        )

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.creation.population_account.v1",
            "rule_id": FI_CREATION_C0B_RULE_ID,
            "canonical_insert_count": self.canonical_insert_count,
            "rows": [
                {
                    "identity": row.identity.to_projection() if row.identity is not None else None,
                    "source": _source_projection(row.source),
                    "target_path": [list(path) for path in row.target_path],
                    "disposition": row.disposition.value,
                    "observation": row.observation.to_projection() if row.observation is not None else None,
                    "residual_codes": list(row.residual_codes),
                }
                for row in self.rows
            ],
            "orphan_apply_observations": [
                item.to_projection() for item in self.orphan_apply_observations
            ],
            "apply_observation_count": self.apply_observation_count,
            "joined_apply_observation_count": self.joined_apply_observation_count,
            "orphan_apply_observation_count": len(self.orphan_apply_observations),
            "source_population_complete": self.source_population_complete,
            "account_root": self.account_root,
            "authority": self.authority,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class FiCreationC1ObservationProjection:
    """Faithful FI-C1 observation-only projection of one eligible C0B row."""

    identity: OperationIdentityProjection
    source: FiCreationSourceFooting
    target_path: TreePath
    apply_disposition: FiCreationApplyDisposition
    before_state_root: str
    after_state_root: str
    parent_before: FiCreationOccupancy
    target_before: FiCreationOccupancy
    target_after: FiCreationOccupancy
    created_subtree_root: str
    receipt_root: str
    receipt_declared_paths: tuple[TreePath, ...]
    audit_root: str
    audit_status: str
    audit_rule_ids: tuple[str, ...]
    changed_path_root: str
    boundary_disposition: str
    boundary_rule_ids: tuple[str, ...]
    finding_root: str
    finding_codes: tuple[str, ...]
    blocking_finding_codes: tuple[str, ...]
    failure_root: str
    failure_codes: tuple[str, ...]
    migration_root: str
    migration_count: int
    coverage: FiCreationCoverageDisposition
    residual_codes: tuple[str, ...]

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False
    authority: ClassVar[str] = "observation_only"

    def __post_init__(self) -> None:
        if type(self.identity) is not OperationIdentityProjection:
            raise TypeError("identity must be OperationIdentityProjection")
        if type(self.source) is not FiCreationSourceFooting:
            raise TypeError("source must be FiCreationSourceFooting")
        _validate_paths(self.target_path, field_name="target_path")
        if type(self.apply_disposition) is not FiCreationApplyDisposition:
            raise TypeError("apply_disposition must be FiCreationApplyDisposition")
        if type(self.receipt_declared_paths) is not tuple:
            raise TypeError("receipt_declared_paths must be a tuple of paths")
        for path in self.receipt_declared_paths:
            _validate_paths(path, field_name="receipt_declared_paths")
        for name, value in (
            ("before_state_root", self.before_state_root),
            ("after_state_root", self.after_state_root),
            ("created_subtree_root", self.created_subtree_root),
            ("receipt_root", self.receipt_root),
            ("audit_root", self.audit_root),
            ("changed_path_root", self.changed_path_root),
            ("finding_root", self.finding_root),
            ("failure_root", self.failure_root),
            ("migration_root", self.migration_root),
        ):
            if type(value) is not str:
                raise TypeError(f"{name} must be exactly str")
        for name, value in (
            ("parent_before", self.parent_before),
            ("target_before", self.target_before),
            ("target_after", self.target_after),
        ):
            if type(value) is not FiCreationOccupancy:
                raise TypeError(f"{name} must be FiCreationOccupancy")
        if type(self.coverage) is not FiCreationCoverageDisposition:
            raise TypeError("coverage must be FiCreationCoverageDisposition")
        if type(self.migration_count) is not int or self.migration_count < 0:
            raise ValueError("migration_count must be non-negative")
        _validate_text_tuple(self.audit_rule_ids, "audit_rule_ids")
        _validate_text_tuple(self.boundary_rule_ids, "boundary_rule_ids")
        _validate_text_tuple(self.finding_codes, "finding_codes")
        _validate_text_tuple(self.blocking_finding_codes, "blocking_finding_codes")
        _validate_text_tuple(self.failure_codes, "failure_codes")
        _validate_text_tuple(self.residual_codes, "residual_codes")
        if self.authority != "observation_only":
            raise ValueError("FI-C1 projections have observation_only authority")

    def to_projection(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.fi.creation.c1_observation_projection.v1",
            "rule_id": "fi.creation.c1.observation_projection.v1",
            "identity": self.identity.to_projection(),
            "source": _source_projection(self.source),
            "target_path": [list(path) for path in self.target_path],
            "apply_disposition": self.apply_disposition.value,
            "before_state_root": self.before_state_root,
            "after_state_root": self.after_state_root,
            "parent_before": self.parent_before.value,
            "target_before": self.target_before.value,
            "target_after": self.target_after.value,
            "created_subtree_root": self.created_subtree_root,
            "receipt_root": self.receipt_root,
            "receipt_declared_paths": [
                list(path) for path in self.receipt_declared_paths
            ],
            "audit_root": self.audit_root,
            "audit_status": self.audit_status,
            "audit_rule_ids": list(self.audit_rule_ids),
            "changed_path_root": self.changed_path_root,
            "boundary_disposition": self.boundary_disposition,
            "boundary_rule_ids": list(self.boundary_rule_ids),
            "finding_root": self.finding_root,
            "finding_codes": list(self.finding_codes),
            "blocking_finding_codes": list(self.blocking_finding_codes),
            "failure_root": self.failure_root,
            "failure_codes": list(self.failure_codes),
            "migration_root": self.migration_root,
            "migration_count": self.migration_count,
            "coverage": self.coverage.value,
            "residual_codes": list(self.residual_codes),
            "authority": self.authority,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


def project_fi_creation_c1_observations(
    account: FiCreationPopulationAccount,
) -> tuple[FiCreationC1ObservationProjection, ...]:
    """Project only C0B rows already classified as eligible observations."""

    if type(account) is not FiCreationPopulationAccount:
        raise TypeError("account must be FiCreationPopulationAccount")
    projections: list[FiCreationC1ObservationProjection] = []
    for row in account.eligible_rows:
        observation = row.observation
        if observation is None:
            raise RuntimeError("eligible C0B row is missing its apply observation")
        identity = observation.identity
        if identity is None:
            raise RuntimeError("FI-C1 projection requires an identity-complete C0B row")
        projections.append(
            FiCreationC1ObservationProjection(
                identity=identity,
                source=observation.source,
                target_path=observation.target_path,
                apply_disposition=observation.apply_disposition,
                before_state_root=observation.before_state_root,
                after_state_root=observation.after_state_root,
                parent_before=observation.parent_before,
                target_before=observation.target_before,
                target_after=observation.target_after,
                created_subtree_root=observation.created_subtree_root,
                receipt_root=observation.receipt_root,
                receipt_declared_paths=observation.receipt_declared_paths,
                audit_root=observation.audit_root,
                audit_status=observation.audit_status,
                audit_rule_ids=observation.audit_rule_ids,
                changed_path_root=observation.changed_path_root,
                boundary_disposition=observation.boundary_disposition,
                boundary_rule_ids=observation.boundary_rule_ids,
                finding_root=observation.finding_root,
                finding_codes=observation.finding_codes,
                blocking_finding_codes=observation.blocking_finding_codes,
                failure_root=observation.failure_root,
                failure_codes=observation.failure_codes,
                migration_root=observation.migration_root,
                migration_count=observation.migration_count,
                coverage=observation.coverage,
                residual_codes=observation.residual_codes,
            )
        )
    return tuple(projections)


def capture_fi_creation_apply_observation(
    *,
    operation: LegalOperation | None,
    source: OperationSource | None,
    target_path: TreePath | None,
    disposition: str,
    before_ir: IRNode,
    after_ir: IRNode | None,
    landed_evidence: FiLandedWriteEvidence | None,
    receipts: Sequence[WriteReceipt],
    audits: Sequence[ObservedWriteAudit],
    findings: Sequence[Finding],
    failures: Sequence[FailedOp],
    migrations: Sequence[MigrationEvent],
    residual_codes: Iterable[str] = (),
) -> FiCreationApplyObservation:
    """Detach one apply result while the owner still has exact tree values."""

    if type(before_ir) is not IRNode:
        raise TypeError("before_ir must be exactly IRNode")
    if after_ir is not None and type(after_ir) is not IRNode:
        raise TypeError("after_ir must be exactly IRNode or None")
    identity = project_operation_identity(operation) if operation is not None else None
    path = tuple(target_path or ())
    _validate_paths(path, field_name="target_path")
    try:
        apply_disposition = FiCreationApplyDisposition(disposition.lower())
    except ValueError as exc:
        raise ValueError(f"unknown FI-C0B apply disposition: {disposition!r}") from exc

    source_footing = _source_footing(source, receipts)
    before_root = structural_subtree_hash(before_ir)
    after_root = structural_subtree_hash(after_ir) if after_ir is not None else ""
    parent_before = FiCreationOccupancy.UNKNOWN
    target_before = FiCreationOccupancy.UNKNOWN
    target_after = FiCreationOccupancy.UNKNOWN
    target_binding_mismatch = False
    if landed_evidence is not None:
        exact_target = landed_evidence.exact_target_state
        if exact_target is not None:
            if exact_target.path == path:
                target_before = _occupancy_node(exact_target.before_node)
                target_after = _occupancy_node(exact_target.after_node)
            else:
                target_binding_mismatch = True
        for path_state in landed_evidence.path_states:
            if path_state.path == path[:-1] and path:
                parent_before = _occupancy_node(path_state.before_node)
                break

    receipt = receipts[-1] if receipts else None
    audit = audits[-1] if audits else None
    receipt_root = _receipt_root(receipt)
    declared_paths = receipt.declared_footprint if receipt is not None else ()
    audit_root = _audit_root(audit)
    audit_status = audit.audit_status if audit is not None else "unobserved"
    audit_rules = audit.matched_rule_ids if audit is not None else ()
    changed_path_root = _changed_path_root(audit)
    boundary_disposition = "unobserved"
    boundary_rules: tuple[str, ...] = ()
    created_root = ""
    if landed_evidence is not None:
        boundary_disposition = landed_evidence.boundary_account.disposition.value
        boundary_rules = (
            (landed_evidence.boundary_account.diagnostic_code,)
            if landed_evidence.boundary_account.diagnostic_code
            else ()
        )
        target_state = landed_evidence.exact_target_state
        if target_state is not None and target_state.after_node is not None:
            created_root = structural_subtree_hash(target_state.after_node)
    finding_codes = tuple(finding.kind for finding in findings)
    blocking_finding_codes = tuple(
        finding.kind for finding in findings if finding.blocking
    )
    failure_codes = tuple(failure.reason_code or "unspecified_failure" for failure in failures)
    coverage = (
        FiCreationCoverageDisposition.COMPLETE
        if ((apply_disposition is not FiCreationApplyDisposition.APPLIED) or (receipt is not None and audit is not None))
        else FiCreationCoverageDisposition.RESIDUAL
    )
    residual_set = {str(code) for code in residual_codes if str(code)}
    if target_path is None:
        residual_set.add("target_binding_unresolved")
    if target_binding_mismatch:
        residual_set.add("target_binding_mismatch")
    residuals = tuple(sorted(residual_set))
    if identity is None:
        residuals = tuple(sorted({*residuals, "identity_unresolved"}))
    if operation is not None and operation.action is not StructuralAction.INSERT:
        residuals = tuple(sorted({*residuals, "not_insert"}))
    return FiCreationApplyObservation(
        identity=identity,
        source=source_footing,
        target_path=path,
        apply_disposition=apply_disposition,
        before_state_root=before_root,
        after_state_root=after_root,
        parent_before=parent_before,
        target_before=target_before,
        target_after=target_after,
        receipt_root=receipt_root,
        receipt_declared_paths=tuple(declared_paths),
        audit_root=audit_root,
        audit_status=audit_status,
        audit_rule_ids=tuple(audit_rules),
        changed_path_root=changed_path_root,
        boundary_disposition=boundary_disposition,
        boundary_rule_ids=boundary_rules,
        created_subtree_root=created_root,
        finding_root=_finding_root(findings),
        finding_codes=finding_codes,
        blocking_finding_codes=blocking_finding_codes,
        failure_root=_failure_root(failures),
        failure_codes=failure_codes,
        migration_root=_migration_root(migrations),
        migration_count=len(migrations),
        coverage=coverage,
        residual_codes=residuals,
    )


def project_fi_creation_canonical_member(
    operation: LegalOperation,
) -> FiCreationCanonicalMember:
    """Detach one accepted canonical operation before later temporal rewrites."""

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if operation.action is not StructuralAction.INSERT:
        raise ValueError("FI-C0B canonical members are limited to INSERT operations")
    return FiCreationCanonicalMember(
        identity=project_operation_identity(operation),
        source=_source_footing(operation.source, ()),
        target_path=tuple(operation.target.path),
    )


def rebind_fi_creation_observations_to_canonical_operations(
    observations: list[FiCreationApplyObservation],
    canonical_operations: Sequence[LegalOperation],
) -> None:
    """Bind apply observations to the exact emitted canonical operation.

    The apply resolver runs before the group snapshot emits its canonical
    operation projection.  The intrinsic effect id is the only join key used
    here; a duplicate effect id remains a typed identity collision and is not
    silently selected.  Operation ids, list positions, and addresses alone are
    deliberately not used.
    """

    by_effect: dict[str, list[OperationIdentityProjection]] = {}
    for operation in canonical_operations:
        if type(operation) is not LegalOperation or operation.action is not StructuralAction.INSERT:
            continue
        projection = project_operation_identity(operation)
        if projection.residuals or not projection.effect_id:
            continue
        by_effect.setdefault(projection.effect_id, []).append(projection)
    for index, observation in enumerate(observations):
        identity = observation.identity
        if identity is None or not identity.effect_id:
            continue
        candidates = (by_effect[identity.effect_id] if identity.effect_id in by_effect else [])
        if len(candidates) == 1:
            observations[index] = replace(observation, identity=candidates[0])
        elif len(candidates) > 1:
            observations[index] = replace(
                observation,
                residual_codes=tuple(
                    sorted({*observation.residual_codes, "identity_effect_collision"})
                ),
            )


def build_fi_creation_population_account(
    canonical_operations: Sequence[FiCreationCanonicalMember],
    observations: Sequence[FiCreationApplyObservation],
    *,
    source_population_complete: bool = True,
) -> FiCreationPopulationAccount:
    """Join all canonical INSERTs to apply observations by intrinsic identity."""

    if any(type(operation) is not FiCreationCanonicalMember for operation in canonical_operations):
        raise TypeError("canonical_operations must contain FiCreationCanonicalMember values")
    if any(type(item) is not FiCreationApplyObservation for item in observations):
        raise TypeError("observations must contain FiCreationApplyObservation values")

    canonical_rows = tuple(canonical_operations)

    canonical_key_counts: dict[tuple[str, str], int] = {}
    for member in canonical_rows:
        identity = member.identity
        if identity.residuals or identity.occurrence_id is None:
            continue
        key = (identity.effect_id, identity.occurrence_id)
        canonical_key_counts[key] = canonical_key_counts.get(key, 0) + 1

    by_key: dict[tuple[str, str], list[FiCreationApplyObservation]] = {}
    for observation in observations:
        identity = observation.identity
        if identity is None or identity.residuals or identity.occurrence_id is None:
            continue
        by_key.setdefault((identity.effect_id, identity.occurrence_id), []).append(observation)

    rows: list[FiCreationPopulationRow] = []
    joined_observation_ids: set[int] = set()
    for member in canonical_rows:
        identity = member.identity
        source = member.source
        target_path = member.target_path
        residual_codes: set[str] = set()
        if identity.residuals or identity.occurrence_id is None:
            residual_codes.update(str(item.code) for item in identity.residuals)
            residual_codes.add("identity_unresolved")
            rows.append(
                FiCreationPopulationRow(
                    identity=identity,
                    source=source,
                    target_path=target_path,
                    disposition=FiCreationPopulationDisposition.IDENTITY_UNRESOLVED,
                    observation=None,
                    residual_codes=tuple(sorted(residual_codes)),
                )
            )
            continue
        canonical_key = (identity.effect_id, identity.occurrence_id)
        if canonical_key_counts.get(canonical_key, 0) > 1:
            rows.append(
                FiCreationPopulationRow(
                    identity=identity,
                    source=source,
                    target_path=target_path,
                    disposition=FiCreationPopulationDisposition.IDENTITY_UNRESOLVED,
                    observation=None,
                    residual_codes=("canonical_identity_collision",),
                )
            )
            continue
        matches = (by_key[canonical_key] if canonical_key in by_key else [])
        if len(matches) == 0:
            rows.append(
                FiCreationPopulationRow(
                    identity=identity,
                    source=source,
                    target_path=target_path,
                    disposition=FiCreationPopulationDisposition.NOT_SENT_TO_APPLY,
                    observation=None,
                    residual_codes=(FiCreationPopulationDisposition.NOT_SENT_TO_APPLY.value,),
                )
            )
            continue
        if len(matches) != 1:
            rows.append(
                FiCreationPopulationRow(
                    identity=identity,
                    source=source,
                    target_path=target_path,
                    disposition=FiCreationPopulationDisposition.IDENTITY_UNRESOLVED,
                    observation=None,
                    residual_codes=("identity_collision",),
                )
            )
            continue
        observation = matches[0]
        joined_observation_ids.add(id(observation))
        if observation.target_path != target_path:
            rows.append(
                FiCreationPopulationRow(
                    identity=identity,
                    source=source,
                    target_path=target_path,
                    disposition=FiCreationPopulationDisposition.TARGET_BINDING_MISMATCH,
                    observation=observation,
                    residual_codes=("target_binding_mismatch",),
                )
            )
            continue
        disposition, disposition_residuals = _classify_observation(observation)
        rows.append(
            FiCreationPopulationRow(
                identity=identity,
                source=source,
                target_path=target_path,
                disposition=disposition,
                observation=observation,
                residual_codes=disposition_residuals,
            )
        )

    if not source_population_complete:
        rows = [
            replace(
                row,
                disposition=FiCreationPopulationDisposition.SOURCE_POPULATION_INCOMPLETE,
                residual_codes=tuple(
                    sorted({*row.residual_codes, "source_population_incomplete"})
                ),
            )
            for row in rows
        ]

    orphans = tuple(item for item in observations if id(item) not in joined_observation_ids)
    canonical_insert_count = len(canonical_rows)
    apply_observation_count = len(observations)
    joined_apply_observation_count = apply_observation_count - len(orphans)
    row_projection = [
        {
            "identity": row.identity.to_projection() if row.identity is not None else None,
            "disposition": row.disposition.value,
            "target_path": [list(path) for path in row.target_path],
            "residual_codes": list(row.residual_codes),
            "observation": row.observation.to_projection() if row.observation is not None else None,
        }
        for row in rows
    ]
    account_root = canonical_json_hash(
        cast(
            JsonValue,
            {
                "schema": "lawvm.fi.creation.population_account.v1",
                "canonical_insert_count": canonical_insert_count,
                "rows": row_projection,
                "orphans": [item.to_projection() for item in orphans],
                "apply_observation_count": apply_observation_count,
                "joined_apply_observation_count": joined_apply_observation_count,
                "source_population_complete": source_population_complete,
            },
        )
    )
    return FiCreationPopulationAccount(
        canonical_insert_count=canonical_insert_count,
        rows=tuple(rows),
        orphan_apply_observations=orphans,
        apply_observation_count=apply_observation_count,
        joined_apply_observation_count=joined_apply_observation_count,
        source_population_complete=source_population_complete,
        account_root=account_root,
    )


def _classify_observation(
    observation: FiCreationApplyObservation,
) -> tuple[FiCreationPopulationDisposition, tuple[str, ...]]:
    if observation.identity is None or observation.identity.residuals or observation.identity.occurrence_id is None:
        return FiCreationPopulationDisposition.IDENTITY_UNRESOLVED, ("identity_unresolved",)
    if observation.identity.effect_body.action != StructuralAction.INSERT.value:
        return FiCreationPopulationDisposition.NOT_INSERT, ("not_insert",)
    if observation.apply_disposition is FiCreationApplyDisposition.APPLY_EXCEPTION:
        return FiCreationPopulationDisposition.APPLY_FAILED, ("apply_exception",)
    if observation.apply_disposition is FiCreationApplyDisposition.APPLY_FAILED:
        return FiCreationPopulationDisposition.APPLY_FAILED, observation.residual_codes
    if observation.apply_disposition is FiCreationApplyDisposition.NO_APPLY_PASS:
        return FiCreationPopulationDisposition.NO_WRITE, (FiCreationPopulationDisposition.NO_WRITE.value,)
    if not observation.target_path or any(
        code in observation.residual_codes
        for code in ("target_binding_unresolved", "target_binding_mismatch")
    ):
        return FiCreationPopulationDisposition.TARGET_BINDING_MISMATCH, (
            "target_binding_unresolved"
            if "target_binding_unresolved" in observation.residual_codes
            else "target_binding_mismatch",
        )
    if observation.parent_before is FiCreationOccupancy.ABSENT:
        return FiCreationPopulationDisposition.PARENT_ABSENT, ("parent_absent",)
    if observation.target_before in {FiCreationOccupancy.PRESENT, FiCreationOccupancy.SUBSTANTIVE}:
        return FiCreationPopulationDisposition.TARGET_OCCUPIED, ("target_occupied",)
    if observation.coverage is FiCreationCoverageDisposition.RESIDUAL:
        return FiCreationPopulationDisposition.RECEIPT_INCOMPLETE, ("receipt_incomplete",)
    if observation.target_after is not FiCreationOccupancy.SUBSTANTIVE:
        return FiCreationPopulationDisposition.POST_TARGET_NOT_SUBSTANTIVE, ("post_target_not_substantive",)
    if observation.audit_status == "violation":
        return FiCreationPopulationDisposition.AUDIT_VIOLATION, ("audit_violation",)
    if observation.boundary_disposition == FiMutationBoundaryDisposition.VIOLATION.value:
        return FiCreationPopulationDisposition.CHANGED_PATH_OUTSIDE_TARGET, ("changed_path_outside_target",)
    if observation.blocking_finding_codes:
        return FiCreationPopulationDisposition.BLOCKING_FINDING, ("blocking_finding",)
    if observation.migration_count:
        return FiCreationPopulationDisposition.MIGRATION_PRESENT, ("migration_present",)
    return FiCreationPopulationDisposition.ELIGIBLE_CREATION_CANDIDATE, ()


def _source_footing(source: OperationSource | None, receipts: Sequence[WriteReceipt]) -> FiCreationSourceFooting:
    anchor: SourceAnchor | None = source.source_anchor if source is not None else None
    if anchor is None and receipts:
        anchor = receipts[-1].source_anchor
    return FiCreationSourceFooting(
        statute_id=source.statute_id if source is not None else "",
        effective=source.effective if source is not None else "",
        source_artifact_id=anchor.source_artifact_id if anchor is not None else "",
        byte_offset=anchor.byte_offset if anchor is not None else -1,
        byte_len=anchor.byte_len if anchor is not None else -1,
        quote_hash=anchor.quote_hash if anchor is not None else "",
    )


def _occupancy_node(node: IRNode | None) -> FiCreationOccupancy:
    if node is None:
        return FiCreationOccupancy.ABSENT
    if node.text or node.attrs or node.children:
        return FiCreationOccupancy.SUBSTANTIVE
    return FiCreationOccupancy.PRESENT


def _receipt_root(receipt: WriteReceipt | None) -> str:
    if receipt is None:
        return ""
    return canonical_json_hash(
        cast(
            JsonValue,
            {
                "op_id": receipt.op_id,
                "helper": receipt.helper,
                "action": receipt.action,
                "bound_target_path": _path_projection(receipt.bound_target_path),
                "landed_primary_path": _path_projection(receipt.landed_primary_path),
                "declared_footprint": [_path_projection(path) for path in receipt.declared_footprint],
                "recovery_rule_ids": list(receipt.recovery_rule_ids),
                "migration_rule_ids": list(receipt.migration_rule_ids),
                "pre_hashes": dict(receipt.pre_hashes),
                "post_hashes": dict(receipt.post_hashes),
            },
        )
    )


def _audit_root(audit: ObservedWriteAudit | None) -> str:
    if audit is None:
        return ""
    return canonical_json_hash(
        cast(
            JsonValue,
            {
                "op_id": audit.op_id,
                "observed_changed_paths": [_path_projection(path) for path in audit.observed_changed_paths],
                "receipt_declared_paths": [_path_projection(path) for path in audit.receipt_declared_paths],
                "undeclared_paths": [_path_projection(path) for path in audit.undeclared_paths],
                "unobserved_declared_paths": [_path_projection(path) for path in audit.unobserved_declared_paths],
                "audit_status": audit.audit_status,
                "matched_rule_ids": list(audit.matched_rule_ids),
            },
        )
    )


def _changed_path_root(audit: ObservedWriteAudit | None) -> str:
    if audit is None:
        return ""
    return canonical_json_hash(
        cast(JsonValue, [_path_projection(path) for path in audit.observed_changed_paths])
    )


def _finding_root(findings: Sequence[Finding]) -> str:
    return canonical_json_hash(
        cast(
            JsonValue,
            [
                [
                    finding.kind,
                    finding.role,
                    finding.stage,
                    finding.source_statute,
                    finding.blocking,
                    dict(finding.detail),
                ]
                for finding in findings
            ],
        )
    )


def _failure_root(failures: Sequence[FailedOp]) -> str:
    return canonical_json_hash(
        cast(JsonValue, [[failure.reason_code, failure.reason] for failure in failures])
    )


def _migration_root(migrations: Sequence[MigrationEvent]) -> str:
    return canonical_json_hash(
        cast(JsonValue, [[event.event_id, event.kind, event.effective, event.source_statute] for event in migrations])
    )


def _path_projection(path: TreePath | None) -> JsonValue:
    if path is None:
        return None
    return [list(step) for step in path]


def _source_projection(source: FiCreationSourceFooting) -> dict[str, JsonValue]:
    return {
        "statute_id": source.statute_id,
        "effective": source.effective,
        "source_artifact_id": source.source_artifact_id,
        "byte_offset": source.byte_offset,
        "byte_len": source.byte_len,
        "quote_hash": source.quote_hash,
    }


def _validate_paths(path: TreePath, *, field_name: str) -> None:
    if type(path) is not tuple or any(
        type(step) is not tuple
        or len(step) != 2
        or type(step[0]) is not str
        or type(step[1]) is not str
        for step in path
    ):
        raise TypeError(f"{field_name} must be a tuple of (kind, label) pairs")


def _validate_text_tuple(values: tuple[str, ...], field_name: str) -> None:
    if type(values) is not tuple or any(type(value) is not str for value in values):
        raise TypeError(f"{field_name} must be a tuple of strings")
