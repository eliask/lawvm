"""Family-aware closure for the canonical legal-operation waist.

This module is a lowering/checking boundary, not an apply implementation.  It
accepts an already typed :class:`~lawvm.core.ir.LegalOperation` and returns
either a closed operation carrier or a blocked candidate carrying every
closure residual.  In particular, it never repairs a missing field by
re-reading ``raw_text`` or by broadening a target.

The current ``LegalOperation`` type deliberately remains the compatibility
operation carrier.  ``ClosedOperation`` is an internal, non-authorizing
assessment of whether that carrier has enough typed information for a family
to proceed to an existing replay owner.  It is not a portable execution
permit.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Literal

from lawvm.core.ir import LegalOperation, TargetVersionDependency
from lawvm.core.operation_calculus import (
    OperationIdentityProjection,
    project_operation_identity,
)
from lawvm.core.semantic_types import FacetKind, StructuralAction

class OperationFamily(StrEnum):
    """Closed family labels used by the closure checker.

    These labels describe the typed operation shape.  They do not describe a
    source-language phrase and are never inferred from raw prose.
    """

    INSERT_NODE = "insert_node"
    REPLACE_NODE = "replace_node"
    REPEAL_NODE = "repeal_node"
    REPLACE_FACET = "replace_facet"
    PATCH_TEXT = "patch_text"
    RELABEL_NODE = "relabel_node"
    MOVE_NODE = "move_node"

    # Short spellings are aliases for callers that speak in action-family
    # terms; they do not create a second family vocabulary.
    INSERT = "insert_node"
    REPLACE = "replace_node"
    REPEAL = "repeal_node"
    TEXT_PATCH = "patch_text"
    RELABEL = "relabel_node"
    MOVE = "move_node"


class ClosureIssueCode(StrEnum):
    """Stable residual vocabulary for an unclosed operation candidate."""

    OPERATION_TYPE_INVALID = "operation_type_invalid"
    TARGET_INVALID = "target_invalid"
    FAMILY_UNSUPPORTED = "family_unsupported"
    PAYLOAD_REQUIRED = "payload_required"
    REPEAL_PAYLOAD_UNSUPPORTED = "repeal_payload_unsupported"
    TEXT_PATCH_REQUIRED = "text_patch_required"
    DESTINATION_REQUIRED = "destination_required"
    SOURCE_REQUIRED = "source_required"
    SOURCE_UNIT_MISSING = "source_unit_missing"
    EFFECTIVE_MOMENT_MISSING = "effective_moment_missing"
    SOURCE_ANCHOR_MISSING = "source_anchor_missing"
    GROUP_ID_INVALID = "group_id_invalid"
    DEPENDENCY_INVALID = "dependency_invalid"
    IDENTITY_UNRESOLVED = "identity_unresolved"
    FACET_REPLAY_UNSUPPORTED = "facet_replay_unsupported"


OPERATION_CLOSURE_RULE_ID = "core.operation_closure.family_closed.v1"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClosureRequirements:
    """Explicit closure policy for one lowering boundary.

    The defaults are conservative and suitable for a production lowering
    boundary: an operation must carry a source unit, effective moment, and
    exact source anchor.  A migration/shadow lane can intentionally relax one
    requirement, but the resulting carrier remains blocked unless all other
    family obligations are satisfied.
    """

    require_source_identity: bool = True
    require_source_anchor: bool = True
    require_effective_moment: bool = True

    def __post_init__(self) -> None:
        if type(self.require_source_identity) is not bool:
            raise TypeError("ClosureRequirements.require_source_identity must be bool")
        if type(self.require_source_anchor) is not bool:
            raise TypeError("ClosureRequirements.require_source_anchor must be bool")
        if type(self.require_effective_moment) is not bool:
            raise TypeError("ClosureRequirements.require_effective_moment must be bool")


_DEFAULT_CLOSURE_REQUIREMENTS = ClosureRequirements()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClosureResidual:
    """One preserved closure failure; this carrier cannot authorize replay."""

    code: ClosureIssueCode | str
    field: str
    detail: str
    blocking: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.code, (ClosureIssueCode, str)):
            raise TypeError("ClosureResidual.code must be a string or ClosureIssueCode")
        value = self.field
        if type(value) is not str or not value.strip():
            raise ValueError("ClosureResidual.field must be non-empty text")
        value = self.detail
        if type(value) is not str or not value.strip():
            raise ValueError("ClosureResidual.detail must be non-empty text")
        if type(self.blocking) is not bool:
            raise TypeError("ClosureResidual.blocking must be bool")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ClosedOperation:
    """A family-closed operation assessment.

    The wrapped ``LegalOperation`` remains the existing replay input.  This
    record only certifies that required typed fields were present at the
    closure seam; it intentionally has no ``authorize`` or grant method.
    """

    operation: LegalOperation
    family: OperationFamily
    identity: OperationIdentityProjection
    predecessor: TargetVersionDependency | None

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError("ClosedOperation.operation must be exactly LegalOperation")
        if type(self.family) is not OperationFamily:
            raise TypeError("ClosedOperation.family must be OperationFamily")
        if type(self.identity) is not OperationIdentityProjection:
            raise TypeError(
                "ClosedOperation.identity must be OperationIdentityProjection"
            )
        if self.identity.residuals:
            raise ValueError("ClosedOperation cannot carry identity residuals")
        if self.predecessor is not None and type(self.predecessor) is not TargetVersionDependency:
            raise TypeError(
                "ClosedOperation.predecessor must be TargetVersionDependency or None"
            )

    @property
    def effect_id(self) -> str:
        return self.identity.effect_id

    @property
    def occurrence_id(self) -> str:
        occurrence_id = self.identity.occurrence_id
        if occurrence_id is None:
            raise ValueError("closed operation has no occurrence identity")
        return occurrence_id


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class BlockedOperationCandidate:
    """A typed operation candidate that cannot cross the closure boundary."""

    operation: LegalOperation
    family: OperationFamily | None
    identity: OperationIdentityProjection | None
    residuals: tuple[ClosureResidual, ...]
    strict_rejected: bool = True

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError(
                "BlockedOperationCandidate.operation must be exactly LegalOperation"
            )
        if self.family is not None and type(self.family) is not OperationFamily:
            raise TypeError(
                "BlockedOperationCandidate.family must be OperationFamily or None"
            )
        if self.identity is not None and type(self.identity) is not OperationIdentityProjection:
            raise TypeError(
                "BlockedOperationCandidate.identity must be OperationIdentityProjection or None"
            )
        if type(self.residuals) is not tuple or not self.residuals:
            raise ValueError(
                "BlockedOperationCandidate.residuals must be a non-empty tuple"
            )
        if any(type(residual) is not ClosureResidual for residual in self.residuals):
            raise TypeError("BlockedOperationCandidate.residuals must contain ClosureResidual")
        if type(self.strict_rejected) is not bool:
            raise TypeError("BlockedOperationCandidate.strict_rejected must be bool")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class OperationClosureResult:
    """Total closure result: exactly one closed or blocked branch."""

    status: Literal["closed", "blocked"]
    closed: ClosedOperation | None = None
    blocked: BlockedOperationCandidate | None = None

    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if self.status not in {"closed", "blocked"}:
            raise ValueError("OperationClosureResult.status must be closed or blocked")
        if (self.closed is None) == (self.blocked is None):
            raise ValueError("OperationClosureResult must carry exactly one branch")
        if self.status == "closed" and self.closed is None:
            raise ValueError("closed result requires closed operation")
        if self.status == "blocked" and self.blocked is None:
            raise ValueError("blocked result requires blocked candidate")
        if self.status == "closed" and self.blocked is not None:
            raise ValueError("closed result cannot carry blocked candidate")
        if self.status == "blocked" and self.closed is not None:
            raise ValueError("blocked result cannot carry closed operation")

    @property
    def is_closed(self) -> bool:
        return self.status == "closed"

    @property
    def is_blocked(self) -> bool:
        return self.status == "blocked"

    @property
    def closed_operation(self) -> ClosedOperation | None:
        """Named view used by lowering callers."""

        return self.closed

    @property
    def blocked_candidate(self) -> BlockedOperationCandidate | None:
        """Named view used by residual/account callers."""

        return self.blocked

    @property
    def residuals(self) -> tuple[ClosureResidual, ...]:
        return self.blocked.residuals if self.blocked is not None else ()


def operation_family(operation: LegalOperation) -> OperationFamily | None:
    """Classify a typed operation without inspecting any raw/source text."""

    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if operation.action is StructuralAction.INSERT:
        return OperationFamily.INSERT_NODE
    if operation.action is StructuralAction.REPLACE:
        if operation.text_patch is not None:
            return OperationFamily.PATCH_TEXT
        if operation.target.special is not None:
            return OperationFamily.REPLACE_FACET
        return OperationFamily.REPLACE_NODE
    if operation.action is StructuralAction.REPEAL:
        return OperationFamily.REPEAL_NODE
    if operation.action is StructuralAction.RENUMBER:
        return OperationFamily.RELABEL_NODE
    if operation.action is StructuralAction.MOVE:
        return OperationFamily.MOVE_NODE
    if operation.action is StructuralAction.HEADING_REPLACE:
        return OperationFamily.REPLACE_FACET
    if operation.action is StructuralAction.TEXT_PATCH:
        return OperationFamily.PATCH_TEXT
    return None


def _residual(
    code: ClosureIssueCode,
    field: str,
    detail: str,
) -> ClosureResidual:
    return ClosureResidual(code=code, field=field, detail=detail)


def close_operation(
    operation: LegalOperation,
    *,
    requirements: ClosureRequirements = _DEFAULT_CLOSURE_REQUIREMENTS,
) -> OperationClosureResult:
    """Validate one typed operation and return closed or blocked evidence.

    No recovery is performed here.  The operation and all identity residuals
    remain attached to a blocked candidate so a caller can report the exact
    missing proof without re-running extraction.
    """

    if type(requirements) is not ClosureRequirements:
        raise TypeError("requirements must be exactly ClosureRequirements")
    if type(operation) is not LegalOperation:
        # A candidate cannot carry an invalid operation object, so fail loud at
        # this API boundary rather than manufacturing a dynamic residual row.
        raise TypeError("operation must be exactly LegalOperation")

    family = operation_family(operation)
    residuals: list[ClosureResidual] = []
    identity = project_operation_identity(operation)

    if operation.target.path == () and operation.target.special is None:
        residuals.append(
            _residual(
                ClosureIssueCode.TARGET_INVALID,
                "target",
                "operation target has no structural path or typed whole-act facet",
            )
        )
    # A concrete facet is a distinct physical target, not a whole-node
    # replacement with a decorative address suffix.  The current generic
    # apply/observation owners only have node-path footprints: a heading
    # child diff is reported below its host while ``REPLACE`` payload shape
    # can widen the declared boundary to the root, and ``INSERT`` has no
    # facet-child occupancy relation.  Keep the typed facet family visible,
    # but block it at closure until an owner supplies an exact physical path,
    # occupancy, and receipt/checker relation.  WHOLE_ACT is a separate
    # existing family and is deliberately not classified as a concrete facet
    # here.
    facet_blocked_field = (
        "action"
        if operation.action is StructuralAction.HEADING_REPLACE
        else "target.special"
    )
    if (
        operation.action is StructuralAction.HEADING_REPLACE
        or (
            operation.target.special is not None
            and operation.target.special is not FacetKind.WHOLE_ACT
        )
    ):
        residuals.append(
            _residual(
                ClosureIssueCode.FACET_REPLAY_UNSUPPORTED,
                facet_blocked_field,
                (
                    "legacy heading_replace action has no canonical facet owner; "
                    if operation.action is StructuralAction.HEADING_REPLACE
                    else "concrete typed facet lacks an exact apply footprint and independent checker owner; "
                )
                + "strict closure preserves the facet operation as a blocker",
            )
        )
    if family is None:
        residuals.append(
            _residual(
                ClosureIssueCode.FAMILY_UNSUPPORTED,
                "action",
                f"action {operation.action.value!r} has no admitted closure family",
            )
        )
    elif family in {OperationFamily.INSERT_NODE, OperationFamily.REPLACE_NODE, OperationFamily.REPLACE_FACET}:
        if operation.payload is None:
            residuals.append(
                _residual(
                    ClosureIssueCode.PAYLOAD_REQUIRED,
                    "payload",
                    f"family {family.value!r} requires a typed payload",
                )
            )
    elif family is OperationFamily.REPEAL_NODE:
        if operation.payload is not None:
            residuals.append(
                _residual(
                    ClosureIssueCode.REPEAL_PAYLOAD_UNSUPPORTED,
                    "payload",
                    "repeal payload requires a typed tombstone owner not present at this seam",
                )
            )
    elif family is OperationFamily.PATCH_TEXT:
        if operation.text_patch is None:
            residuals.append(
                _residual(
                    ClosureIssueCode.TEXT_PATCH_REQUIRED,
                    "text_patch",
                    "text patch family requires a typed TextPatchSpec",
                )
            )
    elif family in {OperationFamily.RELABEL_NODE, OperationFamily.MOVE_NODE}:
        if operation.destination is None:
            residuals.append(
                _residual(
                    ClosureIssueCode.DESTINATION_REQUIRED,
                    "destination",
                    f"family {family.value!r} requires an exact destination address",
                )
            )

    source = operation.source
    if requirements.require_source_identity:
        if source is None or not source.statute_id.strip():
            residuals.append(
                _residual(
                    ClosureIssueCode.SOURCE_UNIT_MISSING,
                    "source.statute_id",
                    "closed operation requires a non-empty source unit identity",
                )
            )
    elif source is None:
        residuals.append(
            _residual(
                ClosureIssueCode.SOURCE_REQUIRED,
                "source",
                "operation source carrier is unavailable at the closure seam",
            )
        )
    if requirements.require_effective_moment and (
        source is None or not source.effective.strip()
    ):
        residuals.append(
            _residual(
                ClosureIssueCode.EFFECTIVE_MOMENT_MISSING,
                "source.effective",
                "closed operation requires an explicit effective moment",
            )
        )
    if requirements.require_source_anchor and (
        source is None or source.source_anchor is None
    ):
        residuals.append(
            _residual(
                ClosureIssueCode.SOURCE_ANCHOR_MISSING,
                "source.source_anchor",
                "closed operation requires an exact source anchor; raw text is not a fallback",
            )
        )

    if operation.group_id is not None:
        if (
            type(operation.group_id) is not str
            or operation.group_id != operation.group_id.strip()
            or not operation.group_id
            or any(character.isspace() for character in operation.group_id)
        ):
            residuals.append(
                _residual(
                    ClosureIssueCode.GROUP_ID_INVALID,
                    "group_id",
                    "group id must be canonical non-empty text without whitespace",
                )
            )

    dependency = operation.target_version_dependency
    if dependency is not None and type(dependency) is not TargetVersionDependency:
        # ``LegalOperation.__post_init__`` normally prevents this; retaining a
        # named check makes the closure contract total for hostile deserializers.
        residuals.append(
            _residual(
                ClosureIssueCode.DEPENDENCY_INVALID,
                "target_version_dependency",
                "predecessor carrier must be TargetVersionDependency",
            )
        )

    if identity.residuals:
        residuals.append(
            _residual(
                ClosureIssueCode.IDENTITY_UNRESOLVED,
                "operation_identity",
                "intrinsic identity projection carries unresolved residuals",
            )
        )

    if residuals:
        return OperationClosureResult(
            status="blocked",
            blocked=BlockedOperationCandidate(
                operation=operation,
                family=family,
                identity=identity,
                residuals=tuple(residuals),
            ),
        )

    # ``identity.occurrence_id`` is guaranteed by the source requirements and
    # the identity residual check above.  Keep the assertion local so a future
    # identity implementation cannot accidentally turn ``None`` into a
    # portable or positional fallback.
    if identity.occurrence_id is None:
        raise AssertionError("closed operation identity unexpectedly lacks occurrence id")
    if family is None:
        raise AssertionError("closed operation unexpectedly lacks operation family")
    return OperationClosureResult(
        status="closed",
        closed=ClosedOperation(
            operation=operation,
            family=family,
            identity=identity,
            predecessor=dependency,
        ),
    )


# Naming aliases keep the seam discoverable while retaining one implementation.
validate_operation_closure = close_operation
close_legal_operation = close_operation


__all__ = [
    "BlockedOperationCandidate",
    "ClosedOperation",
    "ClosureIssueCode",
    "ClosureRequirements",
    "ClosureResidual",
    "OPERATION_CLOSURE_RULE_ID",
    "OperationClosureResult",
    "OperationFamily",
    "close_legal_operation",
    "close_operation",
    "operation_family",
    "validate_operation_closure",
]
