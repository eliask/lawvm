"""Independent observed-vs-declared audit for landed write receipts."""

from dataclasses import dataclass
from typing import Literal

from lawvm.core.ir import IRNode, IRStatute, LegalOperation
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    dedupe_tree_paths,
    diff_ir_paths_identity_pruned,
    project_tree_paths_through_prefix,
    validate_tree_path,
)
from lawvm.core.write_receipt import WriteReceipt

ObservedWriteAuditStatus = Literal["clean", "qualified", "violation"]

COMPLETE_SECTION_REPLACE_AUDIT_REFINEMENT_PROFILE = (
    "observed_write_audit.complete_section_replace_raw_to_target.v1"
)
CONSUMED_CHILD_PARENT_HOST_RULE_ID = (
    "observed_write_audit.consumed_child_parent_host.v1"
)

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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
            if observed != declared:
                raise ValueError(
                    "ObservedWriteAudit.qualified requires observed and declared "
                    "paths to match"
                )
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
    host_observation = _consumed_child_parent_host_observation(
        before,
        after,
        receipt,
        observed,
        strip_root_prefix=strip_root_prefix,
    )
    observed = host_observation.observed
    matched_rule_ids = host_observation.matched_rule_ids
    rule_consumed_observations = host_observation.consumed_observations
    # A named rule that reinterprets one observed host as its consumed child
    # also explains that observation when the projection could not place it.
    # The rule has already proved the exact parent/child shape, so the alias
    # ambiguity that made the raw coordinate unprojectable is resolved.
    if rule_consumed_observations:
        consumed_members = set(rule_consumed_observations)
        unprojectable_paths = tuple(
            path for path in unprojectable_paths if path not in consumed_members
        )
    declared = receipt.declared_footprint()
    declared_members = set(dedupe_tree_paths(declared))
    observed_members = set(dedupe_tree_paths(observed))
    # Unprojectable coordinates stay undeclared even when a declared path spells
    # the same tuple: the alias was not a clean projection of the diff.
    undeclared = dedupe_tree_paths(
        (
            *(path for path in observed if path not in declared_members),
            *unprojectable_paths,
        )
    )
    unobserved_declared = tuple(
        path for path in declared if path not in observed_members
    )
    exact_clean = (
        dedupe_tree_paths(observed) == dedupe_tree_paths(declared)
        and not unprojectable_paths
    )
    # A named rule id does not qualify a proper prefix. Exact path equality is
    # clean; every other footprint is a violation with the extra paths named.
    if exact_clean and matched_rule_ids:
        audit_status: ObservedWriteAuditStatus = "qualified"
    elif exact_clean:
        audit_status: ObservedWriteAuditStatus = "clean"
        matched_rule_ids: tuple[str, ...] = ()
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


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ParentHostObservation:
    """Observed paths after the consumed-child parent-host rule was tried."""

    observed: TreePaths
    matched_rule_ids: tuple[str, ...]
    consumed_observations: TreePaths


def _consumed_child_parent_host_observation(
    before: IRNode | IRStatute,
    after: IRNode | IRStatute,
    receipt: WriteReceipt,
    observed: TreePaths,
    *,
    strip_root_prefix: TreePath,
) -> _ParentHostObservation:
    """Map one consumed child observed at its changed parent host.

    A legal-PIT removal deletes the child node, so the identity-pruned diff
    names the parent whose child sequence changed. The receipt names the
    consumed child. This rule is admitted only when the parent metadata is
    unchanged, exactly one child is removed, and the receipt declares exactly
    that child path.
    """

    def _unchanged() -> _ParentHostObservation:
        return _ParentHostObservation(
            observed=observed, matched_rule_ids=(), consumed_observations=()
        )

    if type(before) is not IRNode or type(after) is not IRNode:
        return _unchanged()
    if receipt.action != "repeal" or len(receipt.consumed_paths) != 1:
        return _unchanged()
    child_path = receipt.consumed_paths[0]
    if not child_path:
        return _unchanged()
    host_path = child_path[:-1]
    observed_paths = dedupe_tree_paths(observed)
    host_observations = {host_path}
    if strip_root_prefix:
        # A single wrapper produces the canonical host and its storage
        # spelling together: the raw diff names the wrapper while the
        # projection cannot drop the optional root coordinate unambiguously.
        host_observations.add(strip_root_prefix + host_path)
    if not observed_paths or not set(observed_paths) <= host_observations:
        return _unchanged()
    if set(dedupe_tree_paths(receipt.declared_footprint())) != {child_path}:
        return _unchanged()
    from lawvm.core import tree_ops

    storage_host_path = strip_root_prefix + host_path
    storage_child_path = strip_root_prefix + child_path
    before_host = tree_ops.resolve(before, storage_host_path)
    after_host = tree_ops.resolve(after, storage_host_path)
    before_child = tree_ops.resolve(before, storage_child_path)
    after_child = tree_ops.resolve(after, storage_child_path)
    if (
        before_host is None
        or after_host is None
        or before_child is None
        or after_child is not None
        or before_host.kind is not after_host.kind
        or before_host.label != after_host.label
        or before_host.text != after_host.text
        or before_host.attrs != after_host.attrs
    ):
        return _unchanged()
    child_key = child_path[-1]
    before_indices = tuple(
        index
        for index, child in enumerate(before_host.children)
        if (child.kind.value, child.label or "") == child_key
    )
    if len(before_indices) != 1:
        return _unchanged()
    (child_index,) = before_indices
    expected_after_children = tuple(
        child
        for index, child in enumerate(before_host.children)
        if index != child_index
    )
    if expected_after_children != after_host.children:
        return _unchanged()
    # The host-level child comparison cannot distinguish duplicate wrapper
    # coordinates.  Prove the consumed child removal reproduces the complete
    # after state, so no sibling compartment carries an undeclared change.
    expected_after = tree_ops.remove_at(before, storage_child_path)
    if expected_after != after:
        return _unchanged()
    consumed_observations = tuple(
        path for path in observed_paths if path in host_observations
    )
    return _ParentHostObservation(
        observed=(child_path,),
        matched_rule_ids=(CONSUMED_CHILD_PARENT_HOST_RULE_ID,),
        consumed_observations=consumed_observations,
    )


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
