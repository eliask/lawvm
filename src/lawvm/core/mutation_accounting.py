"""Shared mutation-event accounting.

This module turns mutation-site observations into passive invariant reports.
It does not decide whether a frontend may recover; it only classifies whether
recorded tree touches are missing, unresolved, target-covered, allowance-
covered, or outside declared mutation regions.
"""

from collections.abc import Iterable as IterableABC
from dataclasses import dataclass, replace
from collections.abc import Iterable

from lawvm.core.mutation_boundary import (
    TreePath,
    TreePaths,
    dedupe_tree_paths,
    path_has_prefix,
    path_is_strict_prefix,
    validate_tree_path,
)
from lawvm.core.mutation_events import (
    DeclaredMutationAllowance,
    MutationEvent,
    MutationEventCoordinate,
    build_mutation_event_path_set_report,
    mutation_event_declared_allowance_paths,
    mutation_event_touched_paths,
    validate_mutation_event_allowances,
    validate_mutation_event_paths,
)
from lawvm.core.parse_witness import ParseWitness

# The Finland replay IR is rooted under an unlabeled hcontainer wrapper
# (``("hcontainer", "")``). Tree-diff paths and resolver-bound event paths both
# carry this step, while op-nominal addresses (LegalAddress paths) do not.
# Normalize it away before comparing so the two surfaces align exactly.
_WRAPPER_ROOT_STEP: TreePath = (("hcontainer", ""),)

MUTATION_ACCOUNTING_HARD_CODES = frozenset(
    {
        "REPLAY_SKIPPED_OP_MUTATED_TREE",
        "REPLAY_FAILED_OP_MUTATED_TREE",
        "REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION",
        "REPLAY_APPLY_BOUNDARY_UNRESOLVED",
        "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
        "REPLAY_UNKNOWN_MUTATION_OUTCOME",
    }
)
MUTATION_ACCOUNTING_RESULT_CODES = MUTATION_ACCOUNTING_HARD_CODES | frozenset(
    {
        "REPLAY_APPLY_BOUNDARY_TOUCH_ALLOWED",
        # Stage-0 passive observation: the independent observed-vs-declared
        # tree cross-check saw a changed path the op's mutation events do not
        # explain. Not a hard code yet — it records findings only and never
        # changes replay behavior.
        "REPLAY_UNDECLARED_TREE_TOUCH",
    }
)
MUTATION_ACCOUNTING_RULE_SEQUENCE_RULE_ID = "mutation_accounting.rule_sequence"

APPLIED_MUTATION_OUTCOMES = frozenset(
    {
        "applied",
        "inserted_node",
        "removed_node",
        "renumbered_node",
        "replaced_node",
        "schedule_list_entries_repealed",
        "schedule_list_entry_inserted",
        "schedule_list_entry_replaced",
        "schedule_table_rows_inserted",
        "connector_preceding_child_list_entry_inserted",
        "table_column_inserted",
        "table_rows_inserted",
        "table_rows_replaced",
        # UK's source-column replacement lane preserves every non-target
        # column while expanding the source-named column.  It is a structural
        # table-row replacement, not an unknown outcome: keep the local label
        # on the evidence event but classify it as an applied mutation so the
        # conservation/boundary ledger can account for its touched table path.
        "source_column_table_rows_replaced",
        "whole_act_repealed",
        "whole_act_text_patch_applied",
    }
)
FAILED_MUTATION_OUTCOMES = frozenset({"failed"})
FAILED_AFTER_WRITE_MUTATION_OUTCOMES = frozenset({"failed_after_write"})
SKIPPED_MUTATION_OUTCOMES = frozenset({"skipped"})

def mutation_event_outcome_family(outcome: str) -> str:
    """Classify frontend-specific mutation outcomes for shared accounting.

    The original ``MutationEvent.outcome`` remains the evidence surface. This
    adapter only lets shared invariant checks reason over specific applied
    outcomes without forcing frontends to erase their local outcome labels.
    ``failed_after_write`` is a landed write that failed audit: it is not
    unknown and not a failed-before no-write.
    """

    normalized = str(outcome or "")
    if normalized in APPLIED_MUTATION_OUTCOMES:
        return "applied"
    if normalized in FAILED_AFTER_WRITE_MUTATION_OUTCOMES:
        return "failed_after_write"
    if normalized in FAILED_MUTATION_OUTCOMES:
        return "failed"
    if normalized in SKIPPED_MUTATION_OUTCOMES:
        return "skipped"
    return "unknown"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationAccountingResult:
    code: str
    op_id: str
    helper: str
    touched_count: int = 0
    allowed_roots: TreePaths = ()
    out_of_scope_paths: TreePaths = ()
    allowed_paths: TreePaths = ()
    matched_allowance_rule_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.code not in MUTATION_ACCOUNTING_RESULT_CODES:
            raise ValueError(f"MutationAccountingResult.code is not a known mutation-accounting code: {self.code!r}")
        if not isinstance(self.op_id, str):
            raise ValueError("MutationAccountingResult.op_id must be a string")
        if not isinstance(self.helper, str):
            raise ValueError("MutationAccountingResult.helper must be a string")
        if not isinstance(self.touched_count, int) or isinstance(self.touched_count, bool) or self.touched_count < 0:
            raise ValueError("MutationAccountingResult.touched_count must be a non-negative int")
        object.__setattr__(
            self,
            "allowed_roots",
            _normalize_tree_paths("MutationAccountingResult.allowed_roots", self.allowed_roots),
        )
        object.__setattr__(
            self,
            "out_of_scope_paths",
            _normalize_tree_paths("MutationAccountingResult.out_of_scope_paths", self.out_of_scope_paths),
        )
        object.__setattr__(
            self,
            "allowed_paths",
            _normalize_tree_paths("MutationAccountingResult.allowed_paths", self.allowed_paths),
        )
        object.__setattr__(
            self,
            "matched_allowance_rule_ids",
            _normalize_rule_ids(
                "MutationAccountingResult.matched_allowance_rule_ids",
                self.matched_allowance_rule_ids,
            ),
        )

    def as_violation_string(self) -> str:
        base = f"{self.code} op_id={self.op_id or '<missing>'} helper={self.helper}"
        if self.code in {
            "REPLAY_SKIPPED_OP_MUTATED_TREE",
            "REPLAY_FAILED_OP_MUTATED_TREE",
            "REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
            "REPLAY_UNKNOWN_MUTATION_OUTCOME",
        }:
            return f"{base} touched={self.touched_count}"
        return base


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationInvariantReport:
    op_id: str
    helper: str
    outcome: str
    source_statute: str = ""
    action: str = ""
    intrinsic_operation_id: str = ""
    operation_parse_witness: ParseWitness | None = None
    touched_paths: TreePaths = ()
    changed_paths: TreePaths = ()
    allowed_roots: TreePaths = ()
    allowed_effect_region_paths: TreePaths = ()
    declared_allowance_paths: TreePaths = ()
    declared_recovery_paths: TreePaths = ()
    declared_recovery_rule_ids: tuple[str, ...] = ()
    declared_migration_paths: TreePaths = ()
    declared_migration_rule_ids: tuple[str, ...] = ()
    permitted_paths: TreePaths = ()
    covered_changed_paths: TreePaths = ()
    unexplained_changed_paths: TreePaths = ()
    allowed_non_target_paths: TreePaths = ()
    out_of_scope_paths: TreePaths = ()
    matched_allowance_rule_ids: tuple[str, ...] = ()
    path_set_invariant_holds: bool = True
    results: tuple[MutationAccountingResult, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.op_id, str):
            raise ValueError("MutationInvariantReport.op_id must be a string")
        if not isinstance(self.helper, str):
            raise ValueError("MutationInvariantReport.helper must be a string")
        if not isinstance(self.outcome, str):
            raise ValueError("MutationInvariantReport.outcome must be a string")
        if not isinstance(self.source_statute, str):
            raise ValueError("MutationInvariantReport.source_statute must be a string")
        if not isinstance(self.action, str):
            raise ValueError("MutationInvariantReport.action must be a string")
        if not isinstance(self.intrinsic_operation_id, str):
            raise ValueError(
                "MutationInvariantReport.intrinsic_operation_id must be a string"
            )
        if self.operation_parse_witness is not None and not isinstance(
            self.operation_parse_witness, ParseWitness
        ):
            raise ValueError(
                "MutationInvariantReport.operation_parse_witness must be "
                "ParseWitness when provided"
            )
        def _normalize_report_paths[T](field_name: str, paths: T) -> TreePaths:
            return _normalize_tree_paths(f"MutationInvariantReport.{field_name}", paths)

        object.__setattr__(
            self,
            "touched_paths",
            _normalize_report_paths("touched_paths", self.touched_paths),
        )
        object.__setattr__(
            self,
            "changed_paths",
            _normalize_report_paths("changed_paths", self.changed_paths),
        )
        object.__setattr__(
            self,
            "allowed_roots",
            _normalize_report_paths("allowed_roots", self.allowed_roots),
        )
        object.__setattr__(
            self,
            "allowed_effect_region_paths",
            _normalize_report_paths(
                "allowed_effect_region_paths",
                self.allowed_effect_region_paths,
            ),
        )
        object.__setattr__(
            self,
            "declared_allowance_paths",
            _normalize_report_paths(
                "declared_allowance_paths",
                self.declared_allowance_paths,
            ),
        )
        object.__setattr__(
            self,
            "declared_recovery_paths",
            _normalize_report_paths(
                "declared_recovery_paths",
                self.declared_recovery_paths,
            ),
        )
        object.__setattr__(
            self,
            "declared_migration_paths",
            _normalize_report_paths(
                "declared_migration_paths",
                self.declared_migration_paths,
            ),
        )
        object.__setattr__(
            self,
            "permitted_paths",
            _normalize_report_paths("permitted_paths", self.permitted_paths),
        )
        object.__setattr__(
            self,
            "covered_changed_paths",
            _normalize_report_paths(
                "covered_changed_paths",
                self.covered_changed_paths,
            ),
        )
        object.__setattr__(
            self,
            "unexplained_changed_paths",
            _normalize_report_paths(
                "unexplained_changed_paths",
                self.unexplained_changed_paths,
            ),
        )
        object.__setattr__(
            self,
            "allowed_non_target_paths",
            _normalize_report_paths(
                "allowed_non_target_paths",
                self.allowed_non_target_paths,
            ),
        )
        object.__setattr__(
            self,
            "out_of_scope_paths",
            _normalize_report_paths("out_of_scope_paths", self.out_of_scope_paths),
        )
        object.__setattr__(
            self,
            "declared_recovery_rule_ids",
            _normalize_rule_ids("MutationInvariantReport.declared_recovery_rule_ids", self.declared_recovery_rule_ids),
        )
        object.__setattr__(
            self,
            "declared_migration_rule_ids",
            _normalize_rule_ids("MutationInvariantReport.declared_migration_rule_ids", self.declared_migration_rule_ids),
        )
        object.__setattr__(
            self,
            "matched_allowance_rule_ids",
            _normalize_rule_ids("MutationInvariantReport.matched_allowance_rule_ids", self.matched_allowance_rule_ids),
        )
        if not isinstance(self.path_set_invariant_holds, bool):
            raise ValueError("MutationInvariantReport.path_set_invariant_holds must be a bool")
        results = tuple(self.results)
        if not all(isinstance(result, MutationAccountingResult) for result in results):
            raise ValueError("MutationInvariantReport.results must contain MutationAccountingResult records")
        object.__setattr__(self, "results", results)


def _normalize_tree_paths[T](field_name: str, paths: T) -> TreePaths:
    if not isinstance(paths, IterableABC):
        raise ValueError(f"{field_name} must be an iterable of tree paths")
    normalized: list[TreePath] = []
    for index, path in enumerate(paths):
        if isinstance(path, str):
            raise ValueError(f"{field_name}[{index}] must be a tree path, not a string")
        if not isinstance(path, IterableABC):
            raise ValueError(f"{field_name}[{index}] must be a tree path")
        tree_steps: list[tuple[str, str]] = []
        for step_index, step in enumerate(path):
            if isinstance(step, str):
                raise ValueError(f"{field_name}[{index}] step {step_index} must be a path step, not a string")
            if not isinstance(step, IterableABC):
                raise ValueError(f"{field_name}[{index}] step {step_index} must be a path step")
            step_tuple = tuple(step)
            if len(step_tuple) != 2 or not all(isinstance(value, str) for value in step_tuple):
                raise ValueError(f"{field_name}[{index}] step {step_index} must be a pair of strings")
            kind, label = step_tuple
            if not isinstance(kind, str) or not isinstance(label, str):
                raise ValueError(f"{field_name}[{index}] step {step_index} must be a pair of strings")
            tree_steps.append((kind, label))
        tree_path = tuple(tree_steps)
        issues = validate_tree_path(tree_path, field_name=f"{field_name}[{index}]")
        if issues:
            raise ValueError("; ".join(issues))
        normalized.append(tree_path)
    return tuple(normalized)


def _normalize_rule_ids(field_name: str, rule_ids: Iterable[str]) -> tuple[str, ...]:
    if isinstance(rule_ids, str) or not isinstance(rule_ids, (list, tuple)):
        raise TypeError(
            f"{field_name} must be a list/tuple of strings; "
            f"rule_id={MUTATION_ACCOUNTING_RULE_SEQUENCE_RULE_ID}"
        )
    normalized: list[str] = []
    for index, rule_id in enumerate(rule_ids):
        if not isinstance(rule_id, str):
            raise TypeError(
                f"{field_name}[{index}] must be a string; "
                f"rule_id={MUTATION_ACCOUNTING_RULE_SEQUENCE_RULE_ID}"
            )
        text = rule_id.strip()
        if not text:
            raise ValueError(
                f"{field_name}[{index}] must be a non-empty string; "
                f"rule_id={MUTATION_ACCOUNTING_RULE_SEQUENCE_RULE_ID}"
            )
        normalized.append(text)
    return tuple(normalized)


def build_mutation_invariant_reports(
    events: Iterable[MutationEvent],
    *,
    parent_boundary_helpers: frozenset[str] = frozenset({"apply_op", "_apply_legacy_dispatch"}),
    parent_boundary_actions: frozenset[str] = frozenset({"insert", "move"}),
    strip_root_prefix: TreePath = (),
) -> tuple[MutationInvariantReport, ...]:
    """Return typed mutation-boundary reports for replay/apply events.

    ``parent_boundary_helpers`` lets frontends preserve legacy accounting for
    broad dispatch helpers that should only admit parent paths for child-list
    actions. Direct helper events normally use both resolved target and parent.
    """

    _validate_strip_root_prefix(strip_root_prefix)
    reports: list[MutationInvariantReport] = []
    for raw_event in events:
        issues = (
            *validate_mutation_event_paths(raw_event),
            *validate_mutation_event_allowances(raw_event),
        )
        if issues:
            raise ValueError("; ".join(issues))
        # Event paths are physical write coordinates, while the declared
        # target/parent paths are often legal-address coordinates.  A frontend
        # may provide one exact transport-wrapper prefix to project both into
        # the same frame.  The raw event remains the evidence source; this
        # projected copy is used only for typed boundary accounting.
        raw_touched_paths = mutation_event_touched_paths(raw_event)
        event = _project_event_paths(raw_event, strip_root_prefix)
        projected_touched_paths = mutation_event_touched_paths(event)
        # Keep the physical write footprint on the report for evidence/proof
        # consumers.  Only the containment partition uses the projected frame.
        touched_paths = raw_touched_paths
        results: list[MutationAccountingResult] = []
        allowed_roots: TreePaths = ()
        declared_allowance_paths: TreePaths = ()
        declared_recovery_paths: TreePaths = ()
        declared_recovery_rule_ids: tuple[str, ...] = ()
        declared_migration_paths: TreePaths = ()
        declared_migration_rule_ids: tuple[str, ...] = ()
        allowed_effect_region_paths: TreePaths = ()
        permitted_paths: TreePaths = ()
        covered_changed_paths: TreePaths = ()
        unexplained_changed_paths: TreePaths = ()
        allowed_non_target_paths: TreePaths = ()
        out_of_scope_paths: TreePaths = ()
        matched_allowance_rule_ids: tuple[str, ...] = ()
        path_set_invariant_holds = True
        path_report = None
        outcome_family = mutation_event_outcome_family(event.outcome)
        if outcome_family == "unknown":
            # An outcome label missing from the registered outcome sets means
            # this event's mutations would silently bypass all boundary
            # accounting. Fail loudly instead of skipping the event.
            results.append(
                MutationAccountingResult(
                    code="REPLAY_UNKNOWN_MUTATION_OUTCOME",
                    op_id=event.op_id,
                    helper=event.helper,
                    touched_count=len(touched_paths),
                )
            )
        elif outcome_family == "skipped":
            if touched_paths:
                results.append(
                    MutationAccountingResult(
                        code="REPLAY_SKIPPED_OP_MUTATED_TREE",
                        op_id=event.op_id,
                        helper=event.helper,
                        touched_count=len(touched_paths),
                    )
                )
        elif outcome_family == "failed":
            if touched_paths:
                results.append(
                    MutationAccountingResult(
                        code="REPLAY_FAILED_OP_MUTATED_TREE",
                        op_id=event.op_id,
                        helper=event.helper,
                        touched_count=len(touched_paths),
                    )
                )
        elif outcome_family in {"applied", "failed_after_write"}:
            if not touched_paths:
                results.append(
                    MutationAccountingResult(
                        code="REPLAY_MISSING_PRIMARY_TARGET_CONSUMPTION",
                        op_id=event.op_id,
                        helper=event.helper,
                    )
                )
            else:
                allowed_roots = _event_allowed_roots(
                    event,
                    parent_boundary_helpers=parent_boundary_helpers,
                    parent_boundary_actions=parent_boundary_actions,
                )
                allowed_effect_region_paths = allowed_roots
                path_report = build_mutation_event_path_set_report(
                    event,
                    allowed_effect_region_paths,
                    touched_paths=projected_touched_paths,
                )
                declared_allowance_paths = path_report.declared_allowance_paths
                declared_recovery_paths = path_report.declared_recovery_paths
                declared_recovery_rule_ids = path_report.declared_recovery_rule_ids
                declared_migration_paths = path_report.declared_migration_paths
                declared_migration_rule_ids = path_report.declared_migration_rule_ids
                if not allowed_roots:
                    results.append(
                        MutationAccountingResult(
                            code="REPLAY_APPLY_BOUNDARY_UNRESOLVED",
                            op_id=event.op_id,
                            helper=event.helper,
                        )
                    )
                else:
                    permitted_paths = path_report.permitted_paths
                    covered_changed_paths = path_report.covered_changed_paths
                    unexplained_changed_paths = path_report.unexplained_changed_paths
                    allowed_non_target_paths = path_report.allowed_non_target_paths
                    out_of_scope_paths = unexplained_changed_paths
                    path_set_invariant_holds = path_report.path_set_invariant_holds
                    if allowed_non_target_paths:
                        matched_allowance_rule_ids = path_report.matched_allowance_rule_ids
                        results.append(
                            MutationAccountingResult(
                                code="REPLAY_APPLY_BOUNDARY_TOUCH_ALLOWED",
                                op_id=event.op_id,
                                helper=event.helper,
                                touched_count=len(allowed_non_target_paths),
                                allowed_roots=allowed_roots,
                                allowed_paths=allowed_non_target_paths,
                                matched_allowance_rule_ids=matched_allowance_rule_ids,
                            )
                        )
                    if out_of_scope_paths:
                        results.append(
                            MutationAccountingResult(
                                code="REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET",
                                op_id=event.op_id,
                                helper=event.helper,
                                touched_count=len(out_of_scope_paths),
                                allowed_roots=allowed_roots,
                                out_of_scope_paths=out_of_scope_paths,
                            )
                        )
        if path_report is None:
            path_report = build_mutation_event_path_set_report(
                event,
                (),
                touched_paths=projected_touched_paths,
            )
            declared_allowance_paths = path_report.declared_allowance_paths
            declared_recovery_paths = path_report.declared_recovery_paths
            declared_recovery_rule_ids = path_report.declared_recovery_rule_ids
            declared_migration_paths = path_report.declared_migration_paths
            declared_migration_rule_ids = path_report.declared_migration_rule_ids
        reports.append(
            MutationInvariantReport(
                op_id=event.op_id,
                helper=event.helper,
                outcome=event.outcome,
                source_statute=event.source_statute,
                action=event.action,
                intrinsic_operation_id=event.intrinsic_operation_id,
                operation_parse_witness=event.operation_parse_witness,
                touched_paths=touched_paths,
                changed_paths=touched_paths,
                allowed_roots=allowed_roots,
                allowed_effect_region_paths=allowed_effect_region_paths,
                declared_allowance_paths=declared_allowance_paths,
                declared_recovery_paths=declared_recovery_paths,
                declared_recovery_rule_ids=declared_recovery_rule_ids,
                declared_migration_paths=declared_migration_paths,
                declared_migration_rule_ids=declared_migration_rule_ids,
                permitted_paths=permitted_paths,
                covered_changed_paths=covered_changed_paths,
                unexplained_changed_paths=unexplained_changed_paths,
                allowed_non_target_paths=allowed_non_target_paths,
                out_of_scope_paths=out_of_scope_paths,
                matched_allowance_rule_ids=matched_allowance_rule_ids,
                path_set_invariant_holds=path_set_invariant_holds,
                results=tuple(results),
            )
        )
    return tuple(reports)


def analyze_mutation_accounting(
    events: Iterable[MutationEvent],
) -> list[MutationAccountingResult]:
    """Return typed passive replay-lint results for mutation accounting."""

    return analyze_mutation_invariant_reports(build_mutation_invariant_reports(events))


def analyze_mutation_invariant_reports(
    reports: Iterable[MutationInvariantReport],
) -> list[MutationAccountingResult]:
    """Return typed passive replay-lint results from typed invariant reports."""

    violations: list[MutationAccountingResult] = []
    for report in reports:
        violations.extend(report.results)
    return violations


def check_mutation_accounting(events: Iterable[MutationEvent]) -> list[str]:
    """Return passive replay-lint violations for mutation accounting."""

    return check_mutation_invariant_reports(build_mutation_invariant_reports(events))


def check_mutation_invariant_reports(
    reports: Iterable[MutationInvariantReport],
) -> list[str]:
    """Return passive replay-lint violations from typed invariant reports."""

    return [
        result.as_violation_string()
        for result in analyze_mutation_invariant_reports(reports)
        if result.code in MUTATION_ACCOUNTING_HARD_CODES
    ]


def _event_allowed_roots(
    event: MutationEvent,
    *,
    parent_boundary_helpers: frozenset[str],
    parent_boundary_actions: frozenset[str],
) -> TreePaths:
    if event.helper in parent_boundary_helpers:
        return tuple(
            path
            for path in (
                event.resolved_target_path,
                event.parent_path if event.action in parent_boundary_actions else None,
            )
            if path is not None
        )
    return tuple(path for path in (event.resolved_target_path, event.parent_path) if path is not None)


def _validate_strip_root_prefix(prefix: TreePath) -> None:
    if type(prefix) is not tuple:
        raise TypeError("strip_root_prefix must be exactly tuple")
    for index, step in enumerate(prefix):
        if type(step) is not tuple or len(step) != 2 or any(
            type(value) is not str for value in step
        ):
            raise TypeError(
                "strip_root_prefix[{}] must be an exact pair of strings".format(index)
            )
    issues = validate_tree_path(prefix, field_name="strip_root_prefix")
    if issues:
        raise ValueError("; ".join(issues))


def _project_path_through_root_prefix(path: TreePath, prefix: TreePath) -> TreePath:
    if prefix and path[: len(prefix)] == prefix:
        return path[len(prefix) :]
    return path


def _project_paths_through_root_prefix(
    paths: TreePaths,
    prefix: TreePath,
) -> TreePaths:
    return tuple(_project_path_through_root_prefix(path, prefix) for path in paths)


def _project_replaced_coordinate(
    coordinate: MutationEventCoordinate,
    strip_root_prefix: TreePath,
) -> MutationEventCoordinate:
    return replace(
        coordinate,
        path=_project_path_through_root_prefix(coordinate.path, strip_root_prefix),
    )


def _project_event_paths(
    event: MutationEvent,
    strip_root_prefix: TreePath,
) -> MutationEvent:
    if not strip_root_prefix:
        return event

    def optional_path(path: TreePath | None) -> TreePath | None:
        return (
            _project_path_through_root_prefix(path, strip_root_prefix)
            if path is not None
            else None
        )

    def allowance(owned: DeclaredMutationAllowance) -> DeclaredMutationAllowance:
        return replace(
            owned,
            paths=_project_paths_through_root_prefix(owned.paths, strip_root_prefix),
        )

    return replace(
        event,
        resolved_target_path=optional_path(event.resolved_target_path),
        parent_path=optional_path(event.parent_path),
        declared_allowances=tuple(allowance(item) for item in event.declared_allowances),
        consumed_paths=_project_paths_through_root_prefix(event.consumed_paths, strip_root_prefix),
        created_paths=_project_paths_through_root_prefix(event.created_paths, strip_root_prefix),
        removed_paths=_project_paths_through_root_prefix(event.removed_paths, strip_root_prefix),
        replaced_paths=_project_paths_through_root_prefix(event.replaced_paths, strip_root_prefix),
        replaced_coordinates=tuple(
            _project_replaced_coordinate(coordinate, strip_root_prefix)
            for coordinate in event.replaced_coordinates
        ),
        renumbered_paths=tuple(
            (
                _project_path_through_root_prefix(old_path, strip_root_prefix),
                _project_path_through_root_prefix(new_path, strip_root_prefix),
            )
            for old_path, new_path in event.renumbered_paths
        ),
        placeholder_created_paths=_project_paths_through_root_prefix(
            event.placeholder_created_paths,
            strip_root_prefix,
        ),
        placeholder_consumed_paths=_project_paths_through_root_prefix(
            event.placeholder_consumed_paths,
            strip_root_prefix,
        ),
    )


def _strip_wrapper_root(path: TreePath) -> TreePath:
    """Drop a leading unlabeled hcontainer wrapper step if present."""
    if path[: len(_WRAPPER_ROOT_STEP)] == _WRAPPER_ROOT_STEP:
        return path[len(_WRAPPER_ROOT_STEP):]
    return path


def declared_paths_for_events(events: Iterable[MutationEvent]) -> TreePaths:
    """Collect every wrapper-normalized path a set of op events declares touching.

    Pulls the explicit touched paths (consumed/created/removed/replaced/
    placeholder/renumbered), the resolved target and parent identities, and any
    declared non-target allowance paths. These are the regions the op's events
    say it is allowed to change.
    """
    declared: list[TreePath] = []
    for event in events:
        declared.extend(mutation_event_touched_paths(event))
        if event.resolved_target_path is not None:
            declared.append(event.resolved_target_path)
        if event.parent_path is not None:
            declared.append(event.parent_path)
        declared.extend(mutation_event_declared_allowance_paths(event))
    return dedupe_tree_paths(_strip_wrapper_root(path) for path in declared)


def observed_paths_explained_by_declared(
    observed_path: TreePath,
    declared_paths: TreePaths,
) -> bool:
    """Return whether one observed tree path is accounted for by declared paths.

    An observed path is explained when it lies inside any declared region
    (declared path is a prefix of it), OR when it is a pure-container ancestor
    of a declared path (a strict prefix). The latter covers child-list-shape
    collapse at a container level (chapter/section) produced by an insert or
    repeal: the parent path shows as changed, and any declared child inside it
    explains that container-level change.
    """
    normalized = _strip_wrapper_root(observed_path)
    if path_has_prefix(normalized, declared_paths):
        return True
    return any(path_is_strict_prefix(normalized, declared) for declared in declared_paths)


def observed_vs_declared_cross_check(
    op_id: str,
    helper: str,
    observed_paths: TreePaths,
    events: Iterable[MutationEvent],
) -> MutationAccountingResult | None:
    """Return a passive REPLAY_UNDECLARED_TREE_TOUCH result, or None when clean.

    Independent observed-vs-declared check: every observed changed path must be
    explained by the op's declared mutation-event paths. Any path that is not
    is recorded as a Stage-0 observation finding (non-blocking, never alters
    replay behavior).
    """
    declared_paths = declared_paths_for_events(events)
    undeclared = tuple(
        _strip_wrapper_root(path)
        for path in observed_paths
        if not observed_paths_explained_by_declared(path, declared_paths)
    )
    if not undeclared:
        return None
    return MutationAccountingResult(
        code="REPLAY_UNDECLARED_TREE_TOUCH",
        op_id=op_id,
        helper=helper,
        touched_count=len(undeclared),
        out_of_scope_paths=undeclared,
        allowed_paths=declared_paths,
    )
