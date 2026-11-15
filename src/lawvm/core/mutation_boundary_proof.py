"""Shared mutation-boundary proof projection.

This module projects passive mutation-boundary accounting into a typed proof
object. It does not authorize replay; callers decide what proof status is
required before promoting evidence to execution.
"""

from collections.abc import Iterable as IterableABC
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal, final
from collections.abc import Mapping, Sequence

from lawvm.core.evidence_surface_report import EvidenceSurfaceReport
from lawvm.core.frozen_values import FrozenDict, freeze_mapping
from lawvm.core.phase_result import Finding
from lawvm.core.mutation_accounting import (
    MUTATION_ACCOUNTING_HARD_CODES,
    MutationInvariantReport,
)
from lawvm.core.parse_witness import (
    ParseWitness,
    parse_witness_from_dict,
    parse_witness_to_dict,
)
from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    dedupe_tree_paths,
    diff_ir_paths_identity_pruned,
    operation_storage_boundary_prefixes,
    partition_changed_paths,
    project_tree_paths_through_prefix,
    tree_path_to_diagnostic_string,
    validate_tree_path,
)
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_sequence,
    require_string_key_mapping,
    require_typed_rows,
)
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

MutationBoundaryProofStatus = Literal[
    "proved",
    "proved_with_allowance",
    "unresolved",
    "violated",
]

PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID = (
    "lawvm.mutation_boundary.verify_per_op.v1"
)
TRANSITION_BOUNDARY_PROOF_ID_DOMAIN = (
    "promotion_transition_per_op_boundary_proof.v1"
)
TRANSITION_BOUNDARY_MATERIALIZATION_SURFACE = "lawvm.core.ir.IRNode"
TRANSITION_BOUNDARY_OWNER_PHASE = "transition_account_preflight"
TRANSITION_BOUNDARY_SAFE_DEFAULT = "block"
MUTATION_BOUNDARY_DETAIL_RULE_ID = "mutation_boundary_proof.typed_detail_mapping"
MUTATION_BOUNDARY_PROOF_STRING_SEQUENCE_RULE_ID = (
    "mutation_boundary_proof.string_sequence"
)
MUTATION_BOUNDARY_PROOF_TREE_PATH_RULE_ID = "mutation_boundary_proof.tree_path"

_VALID_STATUSES = frozenset(MutationBoundaryProofStatus.__args__)
_UNRESOLVED_RESULT_CODES = frozenset(
    {
        "REPLAY_APPLY_BOUNDARY_UNRESOLVED",
        "REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION",
    }
)
_MUTATION_BOUNDARY_REPORT_FORBIDDEN_SHORTCUTS: tuple[str, ...] = (
    "mutation_boundary_proof_as_replay_authorization",
    "proved_boundary_as_target_resolution_proof",
    "unresolved_boundary_as_successful_apply",
)

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationBoundaryProof:
    """Typed proof surface for changed-path containment.

    A proved boundary means the observed changed paths are covered by the
    declared target/effect region plus declared allowance, recovery, or
    migration paths. It is a proof/reporting object, not replay authority.
    """

    proof_id: str
    jurisdiction: str
    materialization_surface: str
    operation_id: str
    owner_phase: str
    rule_id: str
    boundary_proof_status: MutationBoundaryProofStatus
    source_artifact_id: str = ""
    action: str = ""
    intrinsic_operation_id: str = ""
    operation_parse_witness: ParseWitness | None = None
    helper: str = ""
    outcome: str = ""
    selected_target_paths: TreePaths = ()
    allowed_mutation_regions: TreePaths = ()
    changed_paths: TreePaths = ()
    covered_changed_paths: TreePaths = ()
    unexplained_changed_paths: TreePaths = ()
    declared_allowance_paths: TreePaths = ()
    declared_recovery_paths: TreePaths = ()
    declared_recovery_rule_ids: tuple[str, ...] = ()
    declared_migration_paths: TreePaths = ()
    declared_migration_rule_ids: tuple[str, ...] = ()
    matched_allowance_rule_ids: tuple[str, ...] = ()
    result_codes: tuple[str, ...] = ()
    path_set_invariant_holds: bool = True
    safe_default: str = ""
    forbidden_shortcuts: tuple[str, ...] = ()
    detail: Mapping[str, JsonValue] = field(default_factory=FrozenDict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "proof_id", _required_string("proof_id", self.proof_id))
        object.__setattr__(self, "jurisdiction", _required_string("jurisdiction", self.jurisdiction))
        object.__setattr__(
            self,
            "materialization_surface",
            _required_string("materialization_surface", self.materialization_surface),
        )
        object.__setattr__(self, "operation_id", _required_string("operation_id", self.operation_id))
        object.__setattr__(self, "owner_phase", _required_string("owner_phase", self.owner_phase))
        object.__setattr__(self, "rule_id", _required_string("rule_id", self.rule_id))
        if not isinstance(self.source_artifact_id, str):
            raise ValueError("MutationBoundaryProof.source_artifact_id must be a string")
        if not isinstance(self.action, str):
            raise ValueError("MutationBoundaryProof.action must be a string")
        if not isinstance(self.intrinsic_operation_id, str):
            raise ValueError(
                "MutationBoundaryProof.intrinsic_operation_id must be a string"
            )
        if self.operation_parse_witness is not None and not isinstance(
            self.operation_parse_witness, ParseWitness
        ):
            raise ValueError(
                "MutationBoundaryProof.operation_parse_witness must be "
                "ParseWitness when provided"
            )
        status = _required_string("status", self.boundary_proof_status)
        if status not in _VALID_STATUSES:
            raise ValueError(
                "MutationBoundaryProof.status must be one of "
                f"{sorted(_VALID_STATUSES)}"
            )
        object.__setattr__(self, "boundary_proof_status", status)
        def _normalize_proof_paths[T](field_name: str, paths: T) -> TreePaths:
            return _validated_tree_paths(f"MutationBoundaryProof.{field_name}", paths)

        object.__setattr__(
            self,
            "selected_target_paths",
            _normalize_proof_paths("selected_target_paths", self.selected_target_paths),
        )
        object.__setattr__(
            self,
            "allowed_mutation_regions",
            _normalize_proof_paths(
                "allowed_mutation_regions",
                self.allowed_mutation_regions,
            ),
        )
        object.__setattr__(
            self,
            "changed_paths",
            _normalize_proof_paths("changed_paths", self.changed_paths),
        )
        object.__setattr__(
            self,
            "covered_changed_paths",
            _normalize_proof_paths("covered_changed_paths", self.covered_changed_paths),
        )
        object.__setattr__(
            self,
            "unexplained_changed_paths",
            _normalize_proof_paths(
                "unexplained_changed_paths",
                self.unexplained_changed_paths,
            ),
        )
        object.__setattr__(
            self,
            "declared_allowance_paths",
            _normalize_proof_paths(
                "declared_allowance_paths",
                self.declared_allowance_paths,
            ),
        )
        object.__setattr__(
            self,
            "declared_recovery_paths",
            _normalize_proof_paths(
                "declared_recovery_paths",
                self.declared_recovery_paths,
            ),
        )
        object.__setattr__(
            self,
            "declared_migration_paths",
            _normalize_proof_paths(
                "declared_migration_paths",
                self.declared_migration_paths,
            ),
        )
        object.__setattr__(
            self,
            "declared_recovery_rule_ids",
            _string_tuple(
                "MutationBoundaryProof.declared_recovery_rule_ids",
                self.declared_recovery_rule_ids,
            ),
        )
        object.__setattr__(
            self,
            "declared_migration_rule_ids",
            _string_tuple(
                "MutationBoundaryProof.declared_migration_rule_ids",
                self.declared_migration_rule_ids,
            ),
        )
        object.__setattr__(
            self,
            "matched_allowance_rule_ids",
            _string_tuple(
                "MutationBoundaryProof.matched_allowance_rule_ids",
                self.matched_allowance_rule_ids,
            ),
        )
        object.__setattr__(
            self,
            "result_codes",
            _string_tuple("MutationBoundaryProof.result_codes", self.result_codes),
        )
        object.__setattr__(
            self,
            "forbidden_shortcuts",
            _string_tuple(
                "MutationBoundaryProof.forbidden_shortcuts",
                self.forbidden_shortcuts,
            ),
        )
        if not isinstance(self.path_set_invariant_holds, bool):
            raise ValueError("MutationBoundaryProof.path_set_invariant_holds must be a bool")
        object.__setattr__(self, "safe_default", _required_string("safe_default", self.safe_default))
        if not self.forbidden_shortcuts:
            raise ValueError("MutationBoundaryProof.forbidden_shortcuts is required")
        detail = require_string_key_mapping(
            self.detail,
            owner="MutationBoundaryProof",
            field_name="detail",
            rule_id=MUTATION_BOUNDARY_DETAIL_RULE_ID,
        )
        object.__setattr__(self, "detail", freeze_mapping(detail))

    @classmethod
    def from_mutation_invariant_report(
        cls,
        report: MutationInvariantReport,
        *,
        proof_id: str,
        jurisdiction: str,
        materialization_surface: str,
        owner_phase: str,
        safe_default: str,
        forbidden_shortcuts: tuple[str, ...],
    ) -> MutationBoundaryProof:
        result_codes = tuple(result.code for result in report.results)
        return cls(
            proof_id=proof_id,
            jurisdiction=jurisdiction,
            materialization_surface=materialization_surface,
            operation_id=report.op_id,
            owner_phase=owner_phase,
            rule_id=_rule_id_for_report(report),
            boundary_proof_status=_status_for_report(report),
            source_artifact_id=report.source_statute,
            action=report.action,
            intrinsic_operation_id=report.intrinsic_operation_id,
            operation_parse_witness=report.operation_parse_witness,
            helper=report.helper,
            outcome=report.outcome,
            selected_target_paths=report.allowed_roots,
            allowed_mutation_regions=report.permitted_paths,
            changed_paths=report.changed_paths,
            covered_changed_paths=report.covered_changed_paths,
            unexplained_changed_paths=report.unexplained_changed_paths,
            declared_allowance_paths=report.declared_allowance_paths,
            declared_recovery_paths=report.declared_recovery_paths,
            declared_recovery_rule_ids=report.declared_recovery_rule_ids,
            declared_migration_paths=report.declared_migration_paths,
            declared_migration_rule_ids=report.declared_migration_rule_ids,
            matched_allowance_rule_ids=report.matched_allowance_rule_ids,
            result_codes=result_codes,
            path_set_invariant_holds=report.path_set_invariant_holds,
            safe_default=safe_default,
            forbidden_shortcuts=forbidden_shortcuts,
        )

    def to_dict(self) -> dict[str, JsonValue]:
        payload = {
            "proof_id": self.proof_id,
            "jurisdiction": self.jurisdiction,
            "materialization_surface": self.materialization_surface,
            "operation_id": self.operation_id,
            "owner_phase": self.owner_phase,
            "rule_id": self.rule_id,
            "boundary_proof_status": self.boundary_proof_status,
            "helper": self.helper,
            "outcome": self.outcome,
            "selected_target_paths": _path_strings(self.selected_target_paths),
            "allowed_mutation_regions": _path_strings(self.allowed_mutation_regions),
            "changed_paths": _path_strings(self.changed_paths),
            "covered_changed_paths": _path_strings(self.covered_changed_paths),
            "unexplained_changed_paths": _path_strings(self.unexplained_changed_paths),
            "declared_allowance_paths": _path_strings(self.declared_allowance_paths),
            "declared_recovery_paths": _path_strings(self.declared_recovery_paths),
            "declared_recovery_rule_ids": list(self.declared_recovery_rule_ids),
            "declared_migration_paths": _path_strings(self.declared_migration_paths),
            "declared_migration_rule_ids": list(self.declared_migration_rule_ids),
            "matched_allowance_rule_ids": list(self.matched_allowance_rule_ids),
            "result_codes": list(self.result_codes),
            "path_set_invariant_holds": self.path_set_invariant_holds,
            "safe_default": self.safe_default,
            "forbidden_shortcuts": list(self.forbidden_shortcuts),
            "detail": _plain_jsonable(self.detail),
        }
        if self.source_artifact_id:
            payload["source_artifact_id"] = self.source_artifact_id
        if self.action:
            payload["action"] = self.action
        if self.intrinsic_operation_id:
            payload["intrinsic_operation_id"] = self.intrinsic_operation_id
        if self.operation_parse_witness is not None:
            payload["operation_parse_witness"] = parse_witness_to_dict(
                self.operation_parse_witness
            )
        return payload


# The registered per-op blocking finding code for LS-01: a landed op whose
# observed changed paths are NOT a subset of (target ∪ declared migration ∪
# declared recovery ∪ declared editorial projection). Registered in
# ``core/observation_registry.py`` as a blocking violation; the producer
# (apply_resolved_op) and any consumer import this literal so they cannot drift.
MUTATION_BOUNDARY_VIOLATION_AT_OP_CODE = "APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP"
# The non-blocking quirks-mode accounting companion: the same per-op boundary
# escape, recorded (not blocked) so a permissive profile still leaves a visible
# receipt of the unowned mutation.
MUTATION_BOUNDARY_FINDING_AT_OP_CODE = "APPLY.MUTATION_BOUNDARY_FINDING_AT_OP"

PerOpBoundaryStatus = Literal["within_boundary", "out_of_boundary"]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PerOpMutationBoundaryVerdict:
    """Typed per-op mutation-boundary verdict (LS-01).

    ``boundary_status == "out_of_boundary"`` ⟺ the op landed at least one changed
    tree path outside its declared mutation boundary
    (target ∪ declared_migration ∪ declared_recovery ∪ declared_editorial_projection).
    That is a §1.0 per-op violation: under strict it BLOCKS the op, under quirks
    it is recorded as a non-blocking accounting finding. ``out_of_boundary_paths``
    carries the offending diagnostic-string paths (self-evidencing).

    The disposition field is namespaced ``boundary_status`` (not a bare ``status``)
    per the public-schema status-vocabulary discipline (audit-registry VOCAB-02 /
    naming-hygiene Gate 46a).
    """

    op_id: str
    boundary_status: PerOpBoundaryStatus
    changed_paths: tuple[str, ...]
    out_of_boundary_paths: tuple[str, ...]

    @property
    def within_boundary(self) -> bool:
        return self.boundary_status == "within_boundary"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TypedPerOpBoundaryPartition:
    allowed_prefixes: TreePaths
    changed_paths: TreePaths
    covered_changed_paths: TreePaths
    unexplained_changed_paths: TreePaths


def _typed_per_op_boundary_partition(
    before: IRNode,
    after: IRNode,
    operation: LegalOperation,
    *,
    strip_root_prefix: TreePath,
    declared_extra_prefixes: Sequence[TreePath] = (),
    observed_paths: TreePaths | None = None,
) -> _TypedPerOpBoundaryPartition:
    allowed_prefixes = operation_storage_boundary_prefixes(
        operation,
        declared_extra_prefixes,
    )
    raw_changed_paths = (
        observed_paths
        if observed_paths is not None
        else diff_ir_paths_identity_pruned(before, after)
    )
    projection = project_tree_paths_through_prefix(
        raw_changed_paths,
        strip_root_prefix,
        before=before,
        after=after,
    )
    partition = partition_changed_paths(
        projection.projected_paths,
        allowed_prefixes,
    )
    return _TypedPerOpBoundaryPartition(
        allowed_prefixes=allowed_prefixes,
        changed_paths=(
            *projection.projected_paths,
            *projection.unprojectable_paths,
        ),
        covered_changed_paths=partition.covered_changed_paths,
        unexplained_changed_paths=dedupe_tree_paths(
            (
                *partition.unexplained_changed_paths,
                *projection.unprojectable_paths,
            )
        ),
    )


def _boundary_path_identity(paths: TreePaths) -> list[list[list[str]]]:
    return [
        [[kind, label] for kind, label in path]
        for path in paths
    ]


def _required_content_hash(value: JsonValue | None, field_name: str) -> str:
    if (
        type(value) is not str
        or not value.startswith("sha256:")
        or len(value) != 71
        or any(character not in "0123456789abcdef" for character in value[7:])
    ):
        raise ValueError(f"{field_name} must be a canonical sha256 content hash")
    return value


def _factory_required_text(value: JsonValue | None, field_name: str) -> str:
    if type(value) is not str or not value or value != value.strip():
        raise ValueError(f"{field_name} must be exact non-empty canonical text")
    return value


def _factory_optional_text(value: JsonValue | None, field_name: str) -> str:
    if type(value) is not str or value != value.strip():
        raise ValueError(f"{field_name} must be exact canonical text")
    return value


def build_per_op_transition_boundary_proof(
    *,
    before: IRNode,
    after: IRNode,
    before_state_root: str,
    after_state_root: str,
    operation: LegalOperation,
    operation_id: str,
    operation_projection_hash: str,
    jurisdiction: str,
    strip_root_prefix: TreePath = (),
) -> MutationBoundaryProof:
    """Build one deterministic passive proof from the typed per-op verifier.

    The factory owns all proof-policy metadata and identity. Callers supply
    only already-bound semantic inputs; no caller-provided status, paths,
    proof id, rule, surface, or safe default can influence the result.
    """

    if type(before) is not IRNode or type(after) is not IRNode:
        raise TypeError("before and after must be exactly IRNode")
    if type(operation) is not LegalOperation:
        raise TypeError("operation must be exactly LegalOperation")
    if type(operation.action) is not StructuralAction:
        raise TypeError("LegalOperation.action must be exactly StructuralAction")
    operation_id = _factory_required_text(operation_id, "operation_id")
    if operation_id != operation.op_id:
        raise ValueError("operation_id must equal LegalOperation.op_id")
    jurisdiction = _factory_required_text(jurisdiction, "jurisdiction")
    before_state_root = _required_content_hash(
        before_state_root,
        "before_state_root",
    )
    after_state_root = _required_content_hash(
        after_state_root,
        "after_state_root",
    )
    operation_projection_hash = _required_content_hash(
        operation_projection_hash,
        "operation_projection_hash",
    )
    if type(strip_root_prefix) is not tuple:
        raise TypeError("strip_root_prefix must be exactly tuple")
    for index, step in enumerate(strip_root_prefix):
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
            or not step[0]
            or step[0] != step[0].strip()
            or step[1] != step[1].strip()
        ):
            raise ValueError(
                f"strip_root_prefix[{index}] must be an exact canonical path step"
            )
    strip_issues = validate_tree_path(
        strip_root_prefix,
        field_name="strip_root_prefix",
    )
    if strip_issues:
        raise ValueError("; ".join(strip_issues))
    typed = _typed_per_op_boundary_partition(
        before,
        after,
        operation,
        strip_root_prefix=strip_root_prefix,
    )
    boundary_proof_status: MutationBoundaryProofStatus = (
        "violated" if typed.unexplained_changed_paths else "proved"
    )
    identity_body = {
        "recipe_id": PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
        "jurisdiction": jurisdiction,
        "operation_id": operation_id,
        "operation_projection_hash": operation_projection_hash,
        "before_state_root": before_state_root,
        "after_state_root": after_state_root,
        "strip_root_prefix": _boundary_path_identity((strip_root_prefix,))[0],
        "allowed_prefixes": _boundary_path_identity(typed.allowed_prefixes),
        "changed_paths": _boundary_path_identity(typed.changed_paths),
        "covered_changed_paths": _boundary_path_identity(
            typed.covered_changed_paths
        ),
        "unexplained_changed_paths": _boundary_path_identity(
            typed.unexplained_changed_paths
        ),
        "boundary_proof_status": boundary_proof_status,
    }
    source = operation.source
    if source is not None and type(source) is not OperationSource:
        raise TypeError("LegalOperation.source must be exactly OperationSource or None")
    source_artifact_id = (
        _factory_optional_text(
            source.statute_id,
            "LegalOperation.source.statute_id",
        )
        if source is not None
        else ""
    )
    return MutationBoundaryProof(
        proof_id=leaf_hash(TRANSITION_BOUNDARY_PROOF_ID_DOMAIN, identity_body),
        jurisdiction=jurisdiction,
        materialization_surface=TRANSITION_BOUNDARY_MATERIALIZATION_SURFACE,
        operation_id=operation_id,
        owner_phase=TRANSITION_BOUNDARY_OWNER_PHASE,
        rule_id=PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
        boundary_proof_status=boundary_proof_status,
        source_artifact_id=source_artifact_id,
        action=operation.action.value,
        operation_parse_witness=operation.parse_witness,
        selected_target_paths=typed.allowed_prefixes,
        allowed_mutation_regions=typed.allowed_prefixes,
        changed_paths=typed.changed_paths,
        covered_changed_paths=typed.covered_changed_paths,
        unexplained_changed_paths=typed.unexplained_changed_paths,
        result_codes=(
            ("REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",)
            if typed.unexplained_changed_paths
            else ()
        ),
        path_set_invariant_holds=not typed.unexplained_changed_paths,
        safe_default=TRANSITION_BOUNDARY_SAFE_DEFAULT,
        forbidden_shortcuts=_MUTATION_BOUNDARY_REPORT_FORBIDDEN_SHORTCUTS,
        detail={
            "recipe_id": PER_OP_MUTATION_BOUNDARY_VERIFIER_RECIPE_ID,
            "before_state_root": before_state_root,
            "after_state_root": after_state_root,
            "operation_projection_hash": operation_projection_hash,
            "strip_root_prefix": _boundary_path_identity(
                (strip_root_prefix,)
            )[0],
        },
    )


def verify_per_op(
    before: IRNode,
    after: IRNode,
    op: LegalOperation,
    *,
    op_id: str,
    declared_migration_prefixes: Sequence[TreePath] = (),
    declared_recovery_prefixes: Sequence[TreePath] = (),
    declared_editorial_projection_prefixes: Sequence[TreePath] = (),
    strip_root_prefix: TreePath = (),
    observed_paths: TreePaths | None = None,
) -> PerOpMutationBoundaryVerdict:
    """Per-op mutation-boundary REJECT gate (LS-01 / §1.0).

    Computes the operation's storage mutation boundary
    (target ∪ the supplied declared migration / recovery / editorial-projection
    prefixes) and diffs ``before``→``after``. Any observed changed path outside
    that boundary is an ``out_of_boundary`` per-op violation. The aggregate
    fold-end boundary closure (LS-02) only proves the SUM balances; this asserts
    the containment PER OP so a sibling-path edit fails loud on the op that did it
    rather than being absorbed into an aggregate that still nets to zero.

    ``strip_root_prefix`` lets the caller drop a leading materialization wrapper
    step (the FI replay IR is rooted under an unlabeled ``("hcontainer", "")``
    wrapper that tree-diff paths carry but op-nominal LegalAddress targets do
    not) so the observed and declared surfaces align — exactly the normalization
    ``mutation_accounting`` already applies. Without it every wrapped diff path is
    spuriously "out of boundary".

    Pure projection: it computes the verdict and never mutates or emits. The
    production apply site decides the strict (block) / quirks (record) disposition.
    """
    declared_extra: tuple[TreePath, ...] = (
        *declared_migration_prefixes,
        *declared_recovery_prefixes,
        *declared_editorial_projection_prefixes,
    )
    typed = _typed_per_op_boundary_partition(
        before,
        after,
        op,
        strip_root_prefix=strip_root_prefix,
        declared_extra_prefixes=declared_extra,
        observed_paths=observed_paths,
    )
    out_of_boundary = tuple(
        _cached_tree_path_to_diagnostic_string(path)
        for path in typed.unexplained_changed_paths
    )
    return PerOpMutationBoundaryVerdict(
        op_id=str(op_id or ""),
        boundary_status="out_of_boundary" if out_of_boundary else "within_boundary",
        changed_paths=tuple(
            _cached_tree_path_to_diagnostic_string(path)
            for path in typed.changed_paths
        ),
        out_of_boundary_paths=out_of_boundary,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class PerOpMutationBoundaryAudit:
    """Core-owned per-op mutation-boundary audit result (LS-01 / §1.0).

    Wraps the pure :class:`PerOpMutationBoundaryVerdict` together with the
    typed :class:`~lawvm.core.phase_result.Finding` emission the apply site
    consumes. ``findings`` is empty when the op stayed within boundary; on an
    escape it carries exactly one finding whose role/blocking disposition was
    chosen by ``is_strict``:

    * strict → ``APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP`` (role=violation,
      blocking=True) — the op is rejected.
    * quirks → ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP`` (role=observation,
      blocking=False) — a non-blocking accounting receipt.

    Owning the verdict→finding projection HERE (not at each frontend apply
    site) is the §2.3 core-owns-mutation-boundary/findings boundary and the
    §2.5 one-proof-per-family rule: Finland's inline emission and the UK probe
    are two consumers of one producer, never two re-implementations that can
    drift in role, code, or detail shape.
    """

    verdict: PerOpMutationBoundaryVerdict
    findings: tuple[Finding, ...]

    @property
    def within_boundary(self) -> bool:
        return self.verdict.within_boundary


def _finding_json_value(value: JsonValue, *, path: str) -> JsonValue:
    """Validate one exact JSON value used by a typed finding detail."""
    value_type = type(value)
    if value is None or value_type in (str, bool, int):
        return value
    if value_type is list or value_type is tuple:
        sequence = value
        return [
            _finding_json_value(item, path=f"{path}[{index}]")
            for index, item in enumerate(sequence)
        ]
    if value_type is dict:
        mapping = value
        result: dict[str, JsonValue] = {}
        for key, item in mapping.items():
            if type(key) is not str:
                raise TypeError(
                    f"mutation-boundary detail key at {path} must be an exact str"
                )
            result[key] = _finding_json_value(item, path=f"{path}.{key}")
        return result
    raise TypeError(
        f"mutation-boundary detail at {path} is not canonical JSON: "
        f"{value_type.__name__}"
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationBoundaryFindingDetail:
    """Typed, immutable detail payload for the per-op APPLY finding family.

    The public ``Finding.detail`` projection remains the established mapping
    shape. This carrier owns the fields before projection, preventing the
    mutation-boundary producer from constructing authority-facing detail from
    an untyped ``dict[str, JsonValue]``.
    """

    message: str
    op_id: str
    source_statute: str
    changed_paths: tuple[str, ...]
    out_of_boundary_paths: tuple[str, ...]
    boundary_status: PerOpBoundaryStatus
    allowed_mutation_regions: tuple[str, ...]
    declared_migration_paths: tuple[str, ...]
    declared_recovery_paths: tuple[str, ...]
    declared_editorial_projection_paths: tuple[str, ...]
    action: str = ""
    target: str = ""
    operation_source_statute: str = ""
    extras: tuple[tuple[str, JsonValue], ...] = ()

    def __post_init__(self) -> None:
        value = self.message
        if type(value) is not str:
            raise TypeError("mutation-boundary detail message must be an exact str")
        value = self.op_id
        if type(value) is not str:
            raise TypeError("mutation-boundary detail op_id must be an exact str")
        value = self.source_statute
        if type(value) is not str:
            raise TypeError("mutation-boundary detail source_statute must be an exact str")
        value = self.action
        if type(value) is not str:
            raise TypeError("mutation-boundary detail action must be an exact str")
        value = self.target
        if type(value) is not str:
            raise TypeError("mutation-boundary detail target must be an exact str")
        value = self.operation_source_statute
        if type(value) is not str:
            raise TypeError("mutation-boundary detail operation_source_statute must be an exact str")
        if self.boundary_status not in ("within_boundary", "out_of_boundary"):
            raise ValueError("mutation-boundary detail boundary_status is not registered")
        values = self.changed_paths
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TypeError("mutation-boundary detail changed_paths must be a string tuple")
        values = self.out_of_boundary_paths
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TypeError("mutation-boundary detail out_of_boundary_paths must be a string tuple")
        values = self.allowed_mutation_regions
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TypeError("mutation-boundary detail allowed_mutation_regions must be a string tuple")
        values = self.declared_migration_paths
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TypeError("mutation-boundary detail declared_migration_paths must be a string tuple")
        values = self.declared_recovery_paths
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TypeError("mutation-boundary detail declared_recovery_paths must be a string tuple")
        values = self.declared_editorial_projection_paths
        if type(values) is not tuple or any(type(item) is not str for item in values):
            raise TypeError("mutation-boundary detail declared_editorial_projection_paths must be a string tuple")
        if type(self.extras) is not tuple:
            raise TypeError("mutation-boundary detail extras must be a tuple")
        names: set[str] = set()
        for key, value in self.extras:
            if type(key) is not str or key in names:
                raise TypeError("mutation-boundary detail extras must have unique string keys")
            names.add(key)
            _finding_json_value(value, path=f"extras.{key}")

    def to_jsonable(self) -> dict[str, JsonValue]:
        """Project the typed detail to the established finding mapping."""
        result: dict[str, JsonValue] = {
            "message": self.message,
            "op_id": self.op_id,
            "source_statute": self.source_statute,
            "changed_paths": list(self.changed_paths),
            "out_of_boundary_paths": list(self.out_of_boundary_paths),
            "boundary_status": self.boundary_status,
            "allowed_mutation_regions": list(self.allowed_mutation_regions),
            "declared_migration_paths": list(self.declared_migration_paths),
            "declared_recovery_paths": list(self.declared_recovery_paths),
            "declared_editorial_projection_paths": list(
                self.declared_editorial_projection_paths
            ),
        }
        if self.action:
            result["action"] = self.action
        if self.target:
            result["target"] = self.target
        if self.operation_source_statute:
            result["operation_source_statute"] = self.operation_source_statute
        for key, value in self.extras:
            if key in result:
                raise ValueError(f"mutation-boundary detail extra collides with {key!r}")
            result[key] = value
        return result


def mutation_boundary_finding_detail(
    verdict: PerOpMutationBoundaryVerdict,
    *,
    source_statute: str = "",
    operation: LegalOperation | None = None,
    allowed_mutation_regions: Sequence[TreePath] = (),
    declared_migration_prefixes: Sequence[TreePath] = (),
    declared_recovery_prefixes: Sequence[TreePath] = (),
    declared_editorial_projection_prefixes: Sequence[TreePath] = (),
    extra: dict[str, JsonValue] | None = None,
) -> MutationBoundaryFindingDetail:
    """Build the canonical ``Finding.detail`` payload for a per-op escape.

    Single owner of the diagnostic shape so every consumer (FI apply lane, the
    UK probe, future frontends) reports the SAME self-evidencing fields — the
    op id, the full changed-path list, and the concrete out-of-boundary paths
    (never an opaque "boundary violated" with no escaped path, the §1.10
    forbidden diagnostic shape).
    """
    return MutationBoundaryFindingDetail(
        message=(
            "Per-op mutation boundary escaped: the op's changed tree paths are not "
            "a subset of its declared target/migration/recovery/editorial boundary."
        ),
        op_id=verdict.op_id,
        source_statute=str(source_statute or ""),
        changed_paths=verdict.changed_paths,
        out_of_boundary_paths=verdict.out_of_boundary_paths,
        boundary_status=verdict.boundary_status,
        allowed_mutation_regions=tuple(
            _cached_tree_path_to_diagnostic_string(path)
            for path in allowed_mutation_regions
        ),
        declared_migration_paths=tuple(
            _cached_tree_path_to_diagnostic_string(path)
            for path in declared_migration_prefixes
        ),
        declared_recovery_paths=tuple(
            _cached_tree_path_to_diagnostic_string(path)
            for path in declared_recovery_prefixes
        ),
        declared_editorial_projection_paths=tuple(
            _cached_tree_path_to_diagnostic_string(path)
            for path in declared_editorial_projection_prefixes
        ),
        action=operation.action.value if operation is not None else "",
        target=str(operation.target) if operation is not None else "",
        operation_source_statute=(
            str(operation.source.statute_id)
            if operation is not None and operation.source is not None
            else ""
        ),
        extras=tuple(sorted(extra.items())) if extra else (),
    )


def audit_op_mutation_boundary(
    before: IRNode,
    after: IRNode,
    op: LegalOperation,
    *,
    op_id: str,
    source_statute: str = "",
    is_strict: bool = False,
    declared_migration_prefixes: Sequence[TreePath] = (),
    declared_recovery_prefixes: Sequence[TreePath] = (),
    declared_editorial_projection_prefixes: Sequence[TreePath] = (),
    strip_root_prefix: TreePath = (),
    observed_paths: TreePaths | None = None,
    detail_extra: dict[str, JsonValue] | None = None,
) -> PerOpMutationBoundaryAudit:
    """Core-owned per-op mutation-boundary audit (LS-01 / §1.0): verify + emit.

    Runs :func:`verify_per_op` and, on an out-of-boundary escape, emits the
    typed registry finding the apply site consumes — a blocking
    ``APPLY.MUTATION_BOUNDARY_VIOLATION_AT_OP`` violation under strict, or a
    non-blocking ``APPLY.MUTATION_BOUNDARY_FINDING_AT_OP`` observation under
    quirks. A within-boundary op emits nothing (no diagnostic noise on a clean
    apply).

    This is the jurisdiction-neutral producer §2.3 assigns to core. Frontends
    pass their own materialization-wrapper ``strip_root_prefix`` (FI strips the
    ``("hcontainer", "")`` root; UK passes ``()``) and the apply-time
    ``is_strict`` signal, then route the returned findings into their own
    finding ledger — they do NOT re-build the Finding, choose its role, or
    re-derive its detail shape. Pure: never mutates the tree; the caller owns
    the ledger append.
    """
    verdict = verify_per_op(
        before,
        after,
        op,
        op_id=op_id,
        declared_migration_prefixes=declared_migration_prefixes,
        declared_recovery_prefixes=declared_recovery_prefixes,
        declared_editorial_projection_prefixes=declared_editorial_projection_prefixes,
        strip_root_prefix=strip_root_prefix,
        observed_paths=observed_paths,
    )
    if verdict.within_boundary:
        return PerOpMutationBoundaryAudit(verdict=verdict, findings=())
    allowed_mutation_regions = operation_storage_boundary_prefixes(
        op,
        (
            *declared_migration_prefixes,
            *declared_recovery_prefixes,
            *declared_editorial_projection_prefixes,
        ),
    )
    detail = mutation_boundary_finding_detail(
        verdict,
        source_statute=source_statute,
        operation=op,
        allowed_mutation_regions=allowed_mutation_regions,
        declared_migration_prefixes=declared_migration_prefixes,
        declared_recovery_prefixes=declared_recovery_prefixes,
        declared_editorial_projection_prefixes=declared_editorial_projection_prefixes,
        extra=detail_extra,
    )
    projected_detail = detail.to_jsonable()
    if is_strict:
        finding = Finding(
            kind=MUTATION_BOUNDARY_VIOLATION_AT_OP_CODE,
            role="violation",
            stage="apply",
            blocking=True,
            source_statute=str(source_statute or ""),
            detail=projected_detail,
        )
    else:
        finding = Finding(
            kind=MUTATION_BOUNDARY_FINDING_AT_OP_CODE,
            role="observation",
            stage="apply",
            blocking=False,
            source_statute=str(source_statute or ""),
            detail={**projected_detail, "strict_disposition": "record"},
        )
    return PerOpMutationBoundaryAudit(verdict=verdict, findings=(finding,))


def mutation_boundary_audit_enabled(
    env_var: str,
    *,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Opt-in env gate for the per-op mutation-boundary audit.

    Jurisdiction-neutral helper: each frontend names its own flag (UK uses
    ``LAWVM_UK_MUTATION_BOUNDARY_PER_OP``) so the audit is observation-by-
    default — OFF unless the flag is exactly ``"1"`` — keeping production
    replay byte-identical with the audit disabled. Callers at probe/harness
    entry pass the process environment explicitly; when ``env`` is omitted
    the gate stays off.
    """
    if env is None:
        return False
    return (env.get(env_var) or "") == "1"


def mutation_boundary_evidence_report(
    proofs: (
        MutationBoundaryProof
        | Mapping[str, JsonValue]
        | tuple[MutationBoundaryProof | Mapping[str, JsonValue], ...]
    ),
    *,
    jurisdiction: str = "",
    report_kind: str = "mutation_boundary_proof",
) -> EvidenceSurfaceReport:
    """Project mutation-boundary proofs into a shared passive report."""

    rows = tuple(_mutation_boundary_proof(row) for row in _proof_sequence(proofs))
    report_rows = tuple(_mutation_boundary_report_row(row) for row in rows)
    status_counts = _counts(row.boundary_proof_status for row in rows)
    owner_phase_counts = _counts(row.owner_phase for row in rows)
    rule_counts = _counts(row.rule_id for row in rows)
    result_code_counts = _counts(code for row in rows for code in row.result_codes)
    summary = {
        "mutation_boundary_proof_count": len(rows),
        "status_counts": status_counts,
        "owner_phase_counts": owner_phase_counts,
        "rule_counts": rule_counts,
        "result_code_counts": result_code_counts,
        "proved_count": status_counts.get("proved") or 0,
        "proved_with_allowance_count": status_counts.get("proved_with_allowance") or 0,
        "unresolved_count": status_counts.get("unresolved") or 0,
        "violated_count": status_counts.get("violated") or 0,
        "claim_flags": {
            "replay_claims": False,
            "canonical_effect_claims": False,
            "candidate_effect_claims": False,
            "dry_run_claims": False,
            "agreement_claims": False,
        },
    }
    return EvidenceSurfaceReport(
        jurisdiction=jurisdiction or _report_jurisdiction(rows),
        report_kind=report_kind,
        schema="lawvm.mutation_boundary_report.v1",
        truth_claim="passive mutation-boundary path containment proofs",
        replay_claims=False,
        canonical_effect_claims=False,
        candidate_effect_claims=False,
        dry_run_claims=False,
        agreement_claims=False,
        summary=summary,
        filters={"report_kind": report_kind},
        filtered_summary=summary,
        rows=report_rows,
        detail={
            "safe_default": "treat_boundary_proofs_as_apply-accounting_evidence_not_replay_authority",
            "forbidden_shortcuts": _MUTATION_BOUNDARY_REPORT_FORBIDDEN_SHORTCUTS,
            "included_surfaces": ("mutation_boundary_proof",),
        },
    )


def _proof_sequence(
    value: (
        MutationBoundaryProof
        | Mapping[str, JsonValue]
        | tuple[MutationBoundaryProof | Mapping[str, JsonValue], ...]
    ),
) -> tuple[MutationBoundaryProof | Mapping[str, JsonValue], ...]:
    return require_typed_rows(
        value,
        owner="MutationBoundaryProof",
        field_name="proofs",
        row_types=(MutationBoundaryProof,),
        row_description="proof",
    )


def _mutation_boundary_proof(value: MutationBoundaryProof | Mapping[str, JsonValue]) -> MutationBoundaryProof:
    if isinstance(value, MutationBoundaryProof):
        return value
    operation_parse_witness = _operation_parse_witness(value.get("operation_parse_witness"))
    return MutationBoundaryProof(
        proof_id=_mapping_required_string(value, "proof_id"),
        jurisdiction=_mapping_required_string(value, "jurisdiction"),
        materialization_surface=_mapping_required_string(value, "materialization_surface"),
        operation_id=_mapping_required_string(value, "operation_id"),
        owner_phase=_mapping_required_string(value, "owner_phase"),
        rule_id=_mapping_required_string(value, "rule_id"),
        boundary_proof_status=_mapping_status(value),
        source_artifact_id=_mapping_optional_string(value, "source_artifact_id"),
        action=_mapping_optional_string(value, "action"),
        intrinsic_operation_id=_mapping_optional_string(value, "intrinsic_operation_id"),
        operation_parse_witness=operation_parse_witness,
        helper=_mapping_optional_string(value, "helper"),
        outcome=_mapping_optional_string(value, "outcome"),
        selected_target_paths=_tree_paths_from_diagnostics(
            value.get("selected_target_paths"),
            field_name="selected_target_paths",
        ),
        allowed_mutation_regions=_tree_paths_from_diagnostics(
            value.get("allowed_mutation_regions"),
            field_name="allowed_mutation_regions",
        ),
        changed_paths=_tree_paths_from_diagnostics(
            value.get("changed_paths"),
            field_name="changed_paths",
        ),
        covered_changed_paths=_tree_paths_from_diagnostics(
            value.get("covered_changed_paths"),
            field_name="covered_changed_paths",
        ),
        unexplained_changed_paths=_tree_paths_from_diagnostics(
            value.get("unexplained_changed_paths"),
            field_name="unexplained_changed_paths",
        ),
        declared_allowance_paths=_tree_paths_from_diagnostics(
            value.get("declared_allowance_paths"),
            field_name="declared_allowance_paths",
        ),
        declared_recovery_paths=_tree_paths_from_diagnostics(
            value.get("declared_recovery_paths"),
            field_name="declared_recovery_paths",
        ),
        declared_recovery_rule_ids=_mapping_string_sequence(
            value,
            "declared_recovery_rule_ids",
        ),
        declared_migration_paths=_tree_paths_from_diagnostics(
            value.get("declared_migration_paths"),
            field_name="declared_migration_paths",
        ),
        declared_migration_rule_ids=_mapping_string_sequence(
            value,
            "declared_migration_rule_ids",
        ),
        matched_allowance_rule_ids=_mapping_string_sequence(
            value,
            "matched_allowance_rule_ids",
        ),
        result_codes=_mapping_string_sequence(value, "result_codes"),
        path_set_invariant_holds=_mapping_bool(value, "path_set_invariant_holds", default=True),
        safe_default=_mapping_required_string(value, "safe_default"),
        forbidden_shortcuts=_mapping_string_sequence(value, "forbidden_shortcuts"),
        detail=_mapping_or_empty(
            value["detail"] if "detail" in value else {},
        ),
    )


def _mutation_boundary_report_row(proof: MutationBoundaryProof) -> Mapping[str, JsonValue]:
    row = proof.to_dict()
    return {
        **row,
        "surface": "mutation_boundary_proof",
        "row_id": proof.proof_id,
        "subject_id": proof.operation_id,
        "proof_ref": proof.proof_id,
        "boundary_proof_status": proof.boundary_proof_status,
        "forbidden_shortcuts": tuple(
            dict.fromkeys(
                (
                    *proof.forbidden_shortcuts,
                    *_MUTATION_BOUNDARY_REPORT_FORBIDDEN_SHORTCUTS,
                )
            )
        ),
    }


def _status_for_report(report: MutationInvariantReport) -> MutationBoundaryProofStatus:
    result_codes = {result.code for result in report.results}
    if result_codes & MUTATION_ACCOUNTING_HARD_CODES:
        if result_codes <= _UNRESOLVED_RESULT_CODES:
            return "unresolved"
        return "violated"
    if not report.path_set_invariant_holds:
        return "violated"
    if result_codes:
        return "proved_with_allowance"
    return "proved"


def _rule_id_for_report(report: MutationInvariantReport) -> str:
    status = _status_for_report(report)
    if status == "proved":
        return "mutation_boundary_path_set_proved"
    if status == "proved_with_allowance":
        return "mutation_boundary_path_set_proved_with_allowance"
    if status == "unresolved":
        return "mutation_boundary_path_set_unresolved"
    return "mutation_boundary_path_set_violated"


def _required_string(field_name: str, value: JsonValue | None) -> str:
    if not isinstance(value, str):
        raise TypeError(f"MutationBoundaryProof.{field_name} must be a string")
    text = value.strip()
    if not text:
        raise ValueError(f"MutationBoundaryProof.{field_name} is required")
    return text


def _validated_tree_paths(field_name: str, paths: JsonValue | None) -> TreePaths:
    if isinstance(paths, str) or not isinstance(paths, IterableABC):
        raise ValueError(f"{field_name} must be a sequence of tree paths")
    normalized: list[tuple[tuple[str, str], ...]] = []
    for index, path in enumerate(paths):
        if isinstance(path, str) or not isinstance(path, IterableABC):
            raise ValueError(f"{field_name}[{index}] must be a tree path")
        tree_steps: list[tuple[str, str]] = []
        for step_index, step in enumerate(path):
            if isinstance(step, str) or not isinstance(step, IterableABC):
                raise ValueError(
                    f"{field_name}[{index}] step {step_index} must be a path step"
                )
            step_tuple = tuple(step)
            if len(step_tuple) != 2:
                raise ValueError(
                    f"{field_name}[{index}] step {step_index} must have kind and label"
                )
            kind, label = step_tuple
            if not isinstance(kind, str) or not isinstance(label, str):
                raise TypeError(
                    f"{field_name}[{index}] step {step_index} must contain "
                    "string kind and label; "
                    f"rule_id={MUTATION_BOUNDARY_PROOF_TREE_PATH_RULE_ID}"
                )
            tree_steps.append((kind, label))
        tree_path = tuple(tree_steps)
        issues = validate_tree_path(tree_path, field_name=f"{field_name}[{index}]")
        if issues:
            raise ValueError("; ".join(issues))
        normalized.append(tree_path)
    return tuple(normalized)


def _string_tuple(field_name: str, values: JsonValue | None) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(values, tuple):
        raise TypeError(
            f"{field_name} must be a tuple of strings; "
            f"rule_id={MUTATION_BOUNDARY_PROOF_STRING_SEQUENCE_RULE_ID}"
        )
    for index, value in enumerate(values):
        if not isinstance(value, str):
            raise TypeError(
                f"{field_name}[{index}] must be a string; "
                f"rule_id={MUTATION_BOUNDARY_PROOF_STRING_SEQUENCE_RULE_ID}"
            )
        if not value.strip():
            raise ValueError(
                f"{field_name}[{index}] must be a non-empty string; "
                f"rule_id={MUTATION_BOUNDARY_PROOF_STRING_SEQUENCE_RULE_ID}"
            )
    return values


def _path_strings(paths: TreePaths) -> list[str]:
    return [_cached_tree_path_to_diagnostic_string(path) for path in paths]


@lru_cache(maxsize=16384)
def _cached_tree_path_to_diagnostic_string(path: tuple[tuple[str, str], ...]) -> str:
    return tree_path_to_diagnostic_string(path)


def _mapping_required_string(row: Mapping[str, JsonValue], field_name: str) -> str:
    return require_mapping_string(
        row.get(field_name),
        owner="MutationBoundaryProof",
        field_name=field_name,
        required=True,
    )


def _mapping_status(row: Mapping[str, JsonValue]) -> MutationBoundaryProofStatus:
    """Admit the closed proof-status vocabulary at the mapping waist."""

    status = _mapping_required_string(row, "boundary_proof_status")
    if status == "proved":
        return "proved"
    if status == "proved_with_allowance":
        return "proved_with_allowance"
    if status == "unresolved":
        return "unresolved"
    if status == "violated":
        return "violated"
    raise ValueError(
        "MutationBoundaryProof.boundary_proof_status must be one of "
        f"{sorted(_VALID_STATUSES)}"
    )


def _mapping_optional_string(row: Mapping[str, JsonValue], field_name: str) -> str:
    return require_mapping_string(
        row.get(field_name),
        owner="MutationBoundaryProof",
        field_name=field_name,
        required=False,
    )


def _mapping_string_sequence(row: Mapping[str, JsonValue], field_name: str) -> tuple[str, ...]:
    return require_string_sequence(
        row.get(field_name),
        owner="MutationBoundaryProof",
        field_name=field_name,
    )


def _mapping_bool(row: Mapping[str, JsonValue], field_name: str, *, default: bool) -> bool:
    if field_name not in row:
        return default
    value = row[field_name]
    if not isinstance(value, bool):
        raise TypeError(f"MutationBoundaryProof.{field_name} must be a boolean")
    return value


def _operation_parse_witness(value: JsonValue | None) -> ParseWitness | None:
    if value is None:
        return None
    if isinstance(value, ParseWitness):
        return value
    if not isinstance(value, Mapping):
        raise TypeError(
            "MutationBoundaryProof.operation_parse_witness must be a mapping"
        )
    return parse_witness_from_dict(value)


def _tree_paths_from_diagnostics(value: JsonValue | None, *, field_name: str) -> TreePaths:
    paths: list[tuple[tuple[str, str], ...]] = []
    for text in require_string_sequence(
        value,
        owner="MutationBoundaryProof",
        field_name=field_name,
    ):
        path: list[tuple[str, str]] = []
        for step in text.split("/"):
            if ":" in step:
                kind, label = step.split(":", 1)
            else:
                kind, label = step, ""
            path.append((kind, label))
        paths.append(tuple(path))
    return tuple(paths)


def _report_jurisdiction(rows: tuple[MutationBoundaryProof, ...]) -> str:
    jurisdictions = tuple(dict.fromkeys(row.jurisdiction for row in rows if row.jurisdiction))
    if len(jurisdictions) == 1:
        return jurisdictions[0]
    if len(jurisdictions) > 1:
        return "mixed"
    return ""


def _mapping_or_empty(value: JsonValue | None) -> Mapping[str, JsonValue]:
    return require_string_key_mapping(
        value,
        owner="MutationBoundaryProof",
        field_name="detail",
        rule_id=MUTATION_BOUNDARY_DETAIL_RULE_ID,
    )


def _counts(values: IterableABC[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value or "__blank__")
        counts[key] = (counts[key] if key in counts else 0) + 1
    return counts


def _plain_jsonable(value: JsonValue) -> JsonValue:
    if isinstance(value, Mapping):
        return {str(key): _plain_jsonable(inner) for key, inner in value.items()}
    if isinstance(value, list | tuple):
        return [_plain_jsonable(inner) for inner in value]
    if isinstance(value, set | frozenset):
        return sorted((_plain_jsonable(inner) for inner in value), key=repr)
    return value
