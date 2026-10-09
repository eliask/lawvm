"""Independent observed-vs-declared audit for landed write receipts."""

from dataclasses import dataclass
from typing import Literal

from lawvm.core.ir import IRNode, IRStatute, LegalOperation
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    dedupe_tree_paths,
    diff_ir_paths_identity_pruned,
    paths_related,
    project_tree_paths_through_prefix,
    validate_tree_path,
)
from lawvm.core.write_receipt import WriteReceipt

ObservedWriteAuditStatus = Literal["clean", "qualified", "violation"]

COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE = (
    "observed_write_audit.complete_section_replace_raw_to_target.v1"
)

@dataclass(frozen=True, slots=True, match_args=False)
class ObservedWriteAudit:
    """Compare actual before/after tree changes against one WriteReceipt.

    This is the independent side of the apply receipt contract: the receipt is
    what the helper claims it wrote; the audit reads the tree diff and checks
    whether that claim covers the observed mutation footprint.
    """

    op_id: str
    observed_changed_paths: TreePaths
    receipt_declared_paths: TreePaths
    undeclared_paths: TreePaths
    unobserved_declared_paths: TreePaths
    audit_status: ObservedWriteAuditStatus
    matched_rule_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.op_id) is not str:
            raise TypeError("ObservedWriteAudit.op_id must be exactly str")
        path_fields = (
            ("observed_changed_paths", self.observed_changed_paths),
            ("receipt_declared_paths", self.receipt_declared_paths),
            ("undeclared_paths", self.undeclared_paths),
            ("unobserved_declared_paths", self.unobserved_declared_paths),
        )
        for field_name, paths in path_fields:
            if type(paths) is not tuple:
                raise TypeError(
                    f"ObservedWriteAudit.{field_name} must be exactly tuple"
                )
            _validate_paths(paths, field_name=field_name)
        if type(self.audit_status) is not str or self.audit_status not in {
            "clean",
            "qualified",
            "violation",
        }:
            raise ValueError("ObservedWriteAudit.audit_status must be clean, qualified, or violation")
        if type(self.matched_rule_ids) is not tuple or any(
            type(rule_id) is not str for rule_id in self.matched_rule_ids
        ):
            raise TypeError(
                "ObservedWriteAudit.matched_rule_ids must be a tuple of strings"
            )

        observed = dedupe_tree_paths(self.observed_changed_paths)
        declared = dedupe_tree_paths(self.receipt_declared_paths)
        has_unexplained_paths = bool(
            self.undeclared_paths or self.unobserved_declared_paths
        )
        if self.audit_status == "clean":
            if observed != declared:
                raise ValueError(
                    "ObservedWriteAudit.clean requires observed and declared "
                    "paths to match"
                )
            if has_unexplained_paths:
                raise ValueError(
                    "ObservedWriteAudit.clean cannot carry undeclared or "
                    "unobserved paths"
                )
            if self.matched_rule_ids:
                raise ValueError(
                    "ObservedWriteAudit.clean cannot carry matched_rule_ids"
                )
        elif self.audit_status == "qualified":
            if not self.matched_rule_ids:
                raise ValueError("ObservedWriteAudit.qualified requires matched_rule_ids")
            if has_unexplained_paths:
                raise ValueError(
                    "ObservedWriteAudit.qualified cannot carry undeclared or "
                    "unobserved paths"
                )
        else:
            if not has_unexplained_paths and observed == declared:
                raise ValueError(
                    "ObservedWriteAudit.violation requires a path divergence"
                )
            if self.matched_rule_ids:
                raise ValueError(
                    "ObservedWriteAudit.violation cannot carry matched_rule_ids"
                )


def build_observed_write_audit(
    before: IRNode | IRStatute,
    after: IRNode | IRStatute,
    receipt: WriteReceipt,
    *,
    observed_paths: TreePaths | None = None,
    strip_root_prefix: TreePath = (),
) -> ObservedWriteAudit:
    """Build a passive receipt audit from an actual before/after IR diff.

    ``observed_paths`` lets a caller reuse a diff already computed for this
    before/after pair while preserving the same audit checks.
    ``strip_root_prefix`` projects an independently computed raw diff into a
    subject-bound coordinate surface. A caller may supply one or the other,
    never both. Both one-root ``IRNode`` states and full ``IRStatute`` forests
    are accepted; the latter retain their ``lawvm_root`` compartment prefix so
    body and supplement labels cannot collide.
    """

    if type(strip_root_prefix) is not tuple:
        raise TypeError("strip_root_prefix must be exactly tuple")
    prefix_issues = validate_tree_path(
        strip_root_prefix,
        field_name="strip_root_prefix",
    )
    if prefix_issues:
        raise ValueError("; ".join(prefix_issues))
    if observed_paths is not None and strip_root_prefix:
        raise ValueError(
            "observed_paths and a non-empty strip_root_prefix are mutually exclusive"
        )
    if type(before) is not type(after) or type(before) not in {IRNode, IRStatute}:
        raise TypeError(
            "before and after must be matching IRNode or IRStatute instances"
        )
    if observed_paths is not None:
        raw_observed = observed_paths
    elif type(before) is IRNode and type(after) is IRNode:
        raw_observed = diff_ir_paths_identity_pruned(before, after)
    elif type(before) is IRStatute and type(after) is IRStatute:
        # Import lazily: ``statute_tree_paths`` uses ``tree_ops`` for path
        # resolution, and ``tree_ops`` imports this audit carrier for its
        # receipt-returning primitives.  Keeping this dependency at the
        # full-statute call site preserves the module's acyclic import waist.
        from lawvm.core.statute_tree_paths import diff_ir_statute_paths_identity_pruned

        raw_observed = diff_ir_statute_paths_identity_pruned(before, after)
    else:
        raise TypeError(
            "before and after must be matching IRNode or IRStatute instances"
        )

    if isinstance(before, IRNode) and isinstance(after, IRNode):
        projection = project_tree_paths_through_prefix(
            raw_observed,
            strip_root_prefix,
            before=before,
            after=after,
        )
        projected_paths = projection.projected_paths
        unprojectable_paths = projection.unprojectable_paths
    else:
        # The exact-type check above has already established that this is the
        # matching IRStatute arm.  Forest paths are already rooted and cannot
        # be projected through an IRNode wrapper prefix.
        if strip_root_prefix:
            raise ValueError(
                "strip_root_prefix is supported only for IRNode audit states"
            )
        projected_paths = raw_observed
        unprojectable_paths = ()
    observed = (
        *projected_paths,
        *unprojectable_paths,
    )
    declared = receipt.declared_footprint
    undeclared = dedupe_tree_paths(
        (
            *_unrelated_observed_paths(observed, declared),
            *unprojectable_paths,
        )
    )
    unobserved_declared = _unrelated_declared_paths(declared, observed)
    exact_clean = dedupe_tree_paths(observed) == dedupe_tree_paths(declared)
    if exact_clean and not unprojectable_paths:
        audit_status: ObservedWriteAuditStatus = "clean"
        matched_rule_ids: tuple[str, ...] = ()
    elif (
        not unprojectable_paths
        and not undeclared
        and not unobserved_declared
        and receipt.named_rule_ids
    ):
        audit_status = "qualified"
        matched_rule_ids = receipt.named_rule_ids
    else:
        audit_status = "violation"
        matched_rule_ids = ()
    return ObservedWriteAudit(
        op_id=receipt.op_id,
        observed_changed_paths=observed,
        receipt_declared_paths=declared,
        undeclared_paths=undeclared,
        unobserved_declared_paths=unobserved_declared,
        audit_status=audit_status,
        matched_rule_ids=matched_rule_ids,
    )


def _unrelated_observed_paths(observed: TreePaths, declared: TreePaths) -> TreePaths:
    return tuple(path for path in observed if not _path_related_to_any(path, declared))


def _unrelated_declared_paths(declared: TreePaths, observed: TreePaths) -> TreePaths:
    return tuple(path for path in declared if not _path_related_to_any(path, observed))


def _path_related_to_any(path: TreePath, candidates: TreePaths) -> bool:
    return any(paths_related(path, candidate) for candidate in candidates)


def _validate_paths(paths: TreePaths, *, field_name: str) -> None:
    issues = tuple(
        issue
        for path in paths
        for issue in validate_tree_path(path, field_name=field_name)
    )
    if issues:
        raise ValueError("; ".join(issues))


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ObservedCompleteSectionReplaceAuditRefinement:
    """Process-local raw-to-target audit relation for one complete-section REPLACE.

    Non-granting evidence only. Retains the original operation, the
    pre-refinement receipt, the independently computed complete physical audit,
    and the producer/canonicalized/selected path tuples. Enclosing landed or
    member evidence continues to own full trees, path states, completeness, and
    the final receipt/audit pair.
    """

    profile_id: str
    original_operation: LegalOperation
    pre_refinement_receipt: WriteReceipt
    complete_physical_audit: ObservedWriteAudit
    producer_observed_paths: TreePaths
    canonicalized_observed_paths: TreePaths
    refinement_selected_paths: TreePaths

    def __post_init__(self) -> None:
        if (
            type(self.profile_id) is not str
            or self.profile_id != COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE
        ):
            raise ValueError(
                "ObservedCompleteSectionReplaceAuditRefinement.profile_id must be "
                "the complete-section raw-to-target profile"
            )
        if type(self.original_operation) is not LegalOperation:
            raise TypeError(
                "ObservedCompleteSectionReplaceAuditRefinement.original_operation "
                "must be exact LegalOperation"
            )
        if type(self.pre_refinement_receipt) is not WriteReceipt:
            raise TypeError(
                "ObservedCompleteSectionReplaceAuditRefinement.pre_refinement_receipt "
                "must be exact WriteReceipt"
            )
        if type(self.complete_physical_audit) is not ObservedWriteAudit:
            raise TypeError(
                "ObservedCompleteSectionReplaceAuditRefinement.complete_physical_audit "
                "must be exact ObservedWriteAudit"
            )
        for field_name, paths in (
            ("producer_observed_paths", self.producer_observed_paths),
            ("canonicalized_observed_paths", self.canonicalized_observed_paths),
            ("refinement_selected_paths", self.refinement_selected_paths),
        ):
            if type(paths) is not tuple:
                raise TypeError(
                    f"ObservedCompleteSectionReplaceAuditRefinement.{field_name} "
                    "must be exactly tuple"
                )
            _validate_paths(paths, field_name=field_name)
