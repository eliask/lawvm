"""Shared mutation-event carriers.

Mutation events are replay/apply observations recorded at mutation sites. They
are not themselves legal operations; they describe what a frontend helper
touched so boundary checks and evidence code can reason about target ownership.
"""

from dataclasses import dataclass

from lawvm.core.mutation_boundary import (
    RenumberedTreePaths,
    TreePath,
    TreePaths,
    dedupe_tree_paths,
    partition_changed_paths,
    path_has_prefix,
    validate_tree_path,
)
from lawvm.core.parse_witness import ParseWitness

MUTATION_EVENT_RULE_ID_SHAPE_RULE_ID = "mutation_events.rule_id"


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class DeclaredMutationAllowance:
    kind: str
    paths: TreePaths = ()
    rule_id: str = ""
    note: str = ""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationEventCoordinate:
    """Typed identity for one event path in a compartmentalized tree.

    ``TreePath`` is intentionally label-only because it is the shared boundary
    vocabulary. A replay event that fans out over duplicate labels therefore
    needs this additive evidence carrier to retain the selected compartment and
    sparse ordinal frame without smuggling ordinals into the path itself.
    """

    root: str | None
    path: TreePath
    ordinals: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationEvent:
    op_id: str
    source_statute: str
    action: str
    helper: str
    outcome: str
    # Source-owned effective date carried through replay side-channel
    # projection. Structural helpers do not interpret this value; lineage
    # consumers may use it to order a typed MigrationEvent without reaching
    # back to the LegalOperation that caused the write.
    source_effective: str = ""
    # Optional address-coordinate witnesses for the operation that produced
    # the event. Mutation paths remain label paths on this jurisdiction-neutral
    # carrier, so duplicate-label targets would otherwise lose their sparse
    # ordinal frame at the replay-to-lineage seam. Frontends stamp these from
    # typed target/destination addresses; they are evidence, not resolver input.
    resolved_target_ordinals: tuple[tuple[int, int], ...] = ()
    resolved_destination_ordinals: tuple[tuple[int, int], ...] = ()
    intrinsic_operation_id: str = ""
    operation_parse_witness: ParseWitness | None = None
    resolved_target_path: TreePath | None = None
    parent_path: TreePath | None = None
    declared_allowances: tuple[DeclaredMutationAllowance, ...] = ()
    consumed_paths: TreePaths = ()
    created_paths: TreePaths = ()
    removed_paths: TreePaths = ()
    replaced_paths: TreePaths = ()
    # Additive coordinate evidence for fan-out events whose label paths are not
    # injective. Existing path lanes remain backward-compatible boundary
    # projections; consumers needing exact duplicate identity use this typed
    # carrier instead of re-deriving it from rendered text or iteration order.
    replaced_coordinates: tuple[MutationEventCoordinate, ...] = ()
    renumbered_paths: RenumberedTreePaths = ()
    placeholder_created_paths: TreePaths = ()
    placeholder_consumed_paths: TreePaths = ()
    used_fallback_tags: tuple[str, ...] = ()
    failure_reason: str = ""
    reason_code: str = ""


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationEventPathSetReport:
    """Path-set accounting for one mutation event against declared regions."""

    op_id: str
    helper: str
    outcome: str
    touched_paths: TreePaths = ()
    changed_paths: TreePaths = ()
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
    matched_allowance_rule_ids: tuple[str, ...] = ()
    path_set_invariant_holds: bool = True


def validate_declared_mutation_allowance(allowance: DeclaredMutationAllowance) -> tuple[str, ...]:
    """Return validation issues for one declared non-target mutation allowance."""

    issues: list[str] = []
    if not allowance.kind:
        issues.append("declared mutation allowance requires a non-empty kind")
    if not isinstance(allowance.rule_id, str):
        issues.append(
            "declared mutation allowance rule_id must be a string; "
            f"rule_id={MUTATION_EVENT_RULE_ID_SHAPE_RULE_ID}"
        )
    elif allowance.paths and not allowance.rule_id.strip():
        issues.append("declared mutation allowance with paths requires a rule_id")
    for path in allowance.paths:
        issues.extend(validate_tree_path(path, field_name="declared mutation allowance path"))
    return tuple(issues)


def validate_mutation_event_allowances(event: MutationEvent) -> tuple[str, ...]:
    """Return validation issues for all declared allowances on one mutation event."""

    issues: list[str] = []
    for allowance in event.declared_allowances:
        issues.extend(validate_declared_mutation_allowance(allowance))
    return tuple(issues)


def validate_mutation_event_paths(event: MutationEvent) -> tuple[str, ...]:
    """Return validation issues for tree paths carried by one mutation event."""

    issues: list[str] = []
    for path in event.consumed_paths:
        issues.extend(validate_tree_path(path, field_name="mutation event consumed_paths path"))
    for path in event.created_paths:
        issues.extend(validate_tree_path(path, field_name="mutation event created_paths path"))
    for path in event.removed_paths:
        issues.extend(validate_tree_path(path, field_name="mutation event removed_paths path"))
    for path in event.replaced_paths:
        issues.extend(validate_tree_path(path, field_name="mutation event replaced_paths path"))
    for coordinate in event.replaced_coordinates:
        if type(coordinate) is not MutationEventCoordinate:
            issues.append(
                "mutation event replaced_coordinates entry must be "
                "MutationEventCoordinate"
            )
            continue
        issues.extend(
            validate_tree_path(
                coordinate.path,
                field_name="mutation event replaced_coordinates path",
            )
        )
    for path in event.placeholder_created_paths:
        issues.extend(validate_tree_path(path, field_name="mutation event placeholder_created_paths path"))
    for path in event.placeholder_consumed_paths:
        issues.extend(validate_tree_path(path, field_name="mutation event placeholder_consumed_paths path"))
    for old_path, new_path in event.renumbered_paths:
        issues.extend(validate_tree_path(old_path, field_name="mutation event renumbered_paths old path"))
        issues.extend(validate_tree_path(new_path, field_name="mutation event renumbered_paths new path"))
    if event.resolved_target_path is not None:
        issues.extend(validate_tree_path(event.resolved_target_path, field_name="mutation event resolved_target_path"))
    if event.parent_path is not None:
        issues.extend(validate_tree_path(event.parent_path, field_name="mutation event parent_path"))
    return tuple(issues)


def mutation_event_touched_paths(event: MutationEvent) -> TreePaths:
    """Return all paths touched by one mutation event in first-seen order."""
    touched: list[TreePath] = []
    touched.extend(event.consumed_paths)
    touched.extend(event.created_paths)
    touched.extend(event.removed_paths)
    touched.extend(event.replaced_paths)
    touched.extend(event.placeholder_created_paths)
    touched.extend(event.placeholder_consumed_paths)
    for old_path, new_path in event.renumbered_paths:
        touched.append(old_path)
        touched.append(new_path)
    return dedupe_tree_paths(touched)


def mutation_event_declared_allowance_paths(event: MutationEvent) -> TreePaths:
    """Return all declared non-target allowance paths for one event."""
    return dedupe_tree_paths(path for allowance in event.declared_allowances for path in allowance.paths if path)


def mutation_event_allowance_paths_by_kind(
    event: MutationEvent,
    *kinds: str,
) -> TreePaths:
    """Return declared allowance paths matching any of the given kind labels."""

    wanted = set(kinds)
    return dedupe_tree_paths(
        path
        for allowance in event.declared_allowances
        if allowance.kind in wanted
        for path in allowance.paths
        if path
    )


def mutation_event_allowance_rule_ids_by_kind(
    event: MutationEvent,
    *kinds: str,
) -> tuple[str, ...]:
    """Return first-seen declared allowance rule IDs matching kind labels."""

    wanted = set(kinds)
    rule_ids: list[str] = []
    seen: set[str] = set()
    for allowance in event.declared_allowances:
        if allowance.kind not in wanted:
            continue
        rule_id = _allowance_rule_id(allowance)
        if not rule_id or rule_id in seen:
            continue
        seen.add(rule_id)
        rule_ids.append(rule_id)
    return tuple(rule_ids)


def mutation_event_matching_allowance_rule_ids(
    event: MutationEvent,
    path: TreePath,
) -> tuple[str, ...]:
    """Return rule IDs whose declared allowance covers *path*."""

    matched: list[str] = []
    seen: set[str] = set()
    for allowance in event.declared_allowances:
        rule_id = _allowance_rule_id(allowance)
        if not rule_id or rule_id in seen:
            continue
        if any(path_has_prefix(path, (allowed_path,)) for allowed_path in allowance.paths if allowed_path):
            seen.add(rule_id)
            matched.append(rule_id)
    return tuple(matched)


def _allowance_rule_id(allowance: DeclaredMutationAllowance) -> str:
    """Return one allowance rule id without coercing malformed evidence."""

    if not isinstance(allowance.rule_id, str):
        raise ValueError(
            "declared mutation allowance rule_id must be a string; "
            f"rule_id={MUTATION_EVENT_RULE_ID_SHAPE_RULE_ID}"
        )
    return allowance.rule_id.strip()


def build_mutation_event_path_set_report(
    event: MutationEvent,
    allowed_effect_region_paths: TreePaths,
    *,
    touched_paths: TreePaths | None = None,
) -> MutationEventPathSetReport:
    """Partition one event's touched paths through target, recovery, and migration regions."""

    issues = (
        *validate_mutation_event_paths(event),
        *validate_mutation_event_allowances(event),
        *(
            issue
            for path in allowed_effect_region_paths
            for issue in validate_tree_path(path, field_name="allowed effect region path")
        ),
    )
    if issues:
        raise ValueError("; ".join(issues))
    if touched_paths is None:
        touched_paths = mutation_event_touched_paths(event)
    allowed_roots = dedupe_tree_paths(allowed_effect_region_paths)
    if (
        allowed_roots
        and touched_paths
        and not event.declared_allowances
        and all(path_has_prefix(path, allowed_roots) for path in touched_paths)
    ):
        return MutationEventPathSetReport(
            op_id=event.op_id,
            helper=event.helper,
            outcome=event.outcome,
            touched_paths=touched_paths,
            changed_paths=touched_paths,
            allowed_effect_region_paths=allowed_roots,
            permitted_paths=allowed_roots,
            covered_changed_paths=touched_paths,
            path_set_invariant_holds=True,
        )
    declared_allowance_paths = mutation_event_declared_allowance_paths(event)
    declared_recovery_paths = mutation_event_allowance_paths_by_kind(event, "recovery", "recovery_path")
    declared_recovery_rule_ids = mutation_event_allowance_rule_ids_by_kind(event, "recovery", "recovery_path")
    declared_migration_paths = mutation_event_allowance_paths_by_kind(event, "migration", "migration_path")
    declared_migration_rule_ids = mutation_event_allowance_rule_ids_by_kind(event, "migration", "migration_path")
    # Every declared allowance family participates in the mutation boundary,
    # not only recovery/migration.  Editorial projections are typed boundary
    # declarations too (§1.0); dropping them here would make the shared
    # accounting seam disagree with the per-op proof gate and turn an owned
    # source projection into a false REPLAY_APPLY_BOUNDARY_TOUCH_OUTSIDE_TARGET.
    permitted_paths = dedupe_tree_paths(
        (
            *allowed_roots,
            *declared_allowance_paths,
        )
    )
    partition = partition_changed_paths(touched_paths, permitted_paths)
    allowed_non_target_paths = tuple(
        path
        for path in partition.covered_changed_paths
        if not path_has_prefix(path, allowed_roots)
    )
    matched_rule_ids: list[str] = []
    seen_rule_ids: set[str] = set()
    for path in allowed_non_target_paths:
        for rule_id in mutation_event_matching_allowance_rule_ids(event, path):
            if rule_id in seen_rule_ids:
                continue
            seen_rule_ids.add(rule_id)
            matched_rule_ids.append(rule_id)
    return MutationEventPathSetReport(
        op_id=event.op_id,
        helper=event.helper,
        outcome=event.outcome,
        touched_paths=touched_paths,
        changed_paths=touched_paths,
        allowed_effect_region_paths=allowed_roots,
        declared_allowance_paths=declared_allowance_paths,
        declared_recovery_paths=declared_recovery_paths,
        declared_recovery_rule_ids=declared_recovery_rule_ids,
        declared_migration_paths=declared_migration_paths,
        declared_migration_rule_ids=declared_migration_rule_ids,
        permitted_paths=permitted_paths,
        covered_changed_paths=partition.covered_changed_paths,
        unexplained_changed_paths=partition.unexplained_changed_paths,
        allowed_non_target_paths=allowed_non_target_paths,
        matched_allowance_rule_ids=tuple(matched_rule_ids),
        path_set_invariant_holds=not partition.unexplained_changed_paths,
    )
