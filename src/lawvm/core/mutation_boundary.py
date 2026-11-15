"""Shared IR changed-path helpers for mutation-boundary checks."""

from collections import Counter
from dataclasses import dataclass
from typing import TypeAlias
from collections.abc import Callable, Iterable, Sequence

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.ir_helpers import _kind_str
from lawvm.core.semantic_types import StructuralAction
from lawvm.substrate.canonical_json import JsonValue

TreePathStep: TypeAlias = tuple[str, str]
TreePath: TypeAlias = tuple[TreePathStep, ...]
TreePaths: TypeAlias = tuple[TreePath, ...]
RenumberedTreePaths: TypeAlias = tuple[tuple[TreePath, TreePath], ...]

@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class NodeShapeSignature:
    """IR node identity used for changed-path comparison, excluding children."""

    kind: str
    label: str | None
    text: str
    attrs: tuple[tuple[str, JsonValue], ...]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ChildPairingSignature:
    """Evidence used to pair duplicate path-key wrappers across snapshots.

    ``TreePath`` deliberately has no ordinal component, so an anonymous
    wrapper can be descended into only when the transition itself supplies a
    stable, source-carried discriminator.  The discriminator is restricted to
    explicit ``id``/``eId`` attributes found in the wrapper subtree; rendered
    text, child order, and Python object identity are not identity evidence.
    """

    path_key: TreePathStep
    shape: NodeShapeSignature
    stable_subtree_identity: tuple[tuple[str, str], ...] | None


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TreePathPrefixProjection:
    """Total result of projecting changed paths into one root coordinate frame."""

    projected_paths: TreePaths
    unprojectable_paths: TreePaths

    def __post_init__(self) -> None:
        for field_name, paths in (
            ("projected_paths", self.projected_paths),
            ("unprojectable_paths", self.unprojectable_paths),
        ):
            if type(paths) is not tuple:
                raise TypeError(f"{field_name} must be exactly tuple")
            issues = tuple(
                issue
                for index, path in enumerate(paths)
                for issue in _exact_tree_path_issues(
                    path,
                    field_name=f"{field_name}[{index}]",
                )
            )
            if issues:
                raise ValueError("; ".join(issues))


def _exact_tree_path_issues(
    path,
    *,
    field_name: str,
) -> tuple[str, ...]:
    if type(path) is not tuple:
        return (f"{field_name} must be exactly tuple",)
    issues: list[str] = []
    for index, step in enumerate(path):
        if (
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or type(step[1]) is not str
        ):
            issues.append(
                f"{field_name}[{index}] must be an exact pair of strings"
            )
            continue
        kind_text = str(step[0])
        label_text = str(step[1])
        if not kind_text or kind_text != kind_text.strip():
            issues.append(f"{field_name}[{index}] kind must be canonical")
        if label_text != label_text.strip():
            issues.append(f"{field_name}[{index}] label must be canonical")
    return tuple(issues)



def validate_tree_path(
    path: TreePath,
    *,
    field_name: str = "tree path",
    allow_root: bool = True,
) -> tuple[str, ...]:
    """Return validation issues for the shared mutation-boundary path shape."""

    if not path:
        if allow_root:
            return ()
        return (f"{field_name} must not be the root path",)

    issues: list[str] = []
    for index, step in enumerate(path):
        if len(step) != 2:
            issues.append(f"{field_name} step {index} must have kind and label")
            continue
        kind, _label = step
        if not str(kind).strip():
            issues.append(f"{field_name} step {index} requires a non-empty kind")
    return tuple(issues)


def tree_path_from_legal_address(address: LegalAddress) -> TreePath:
    """Project a legal node address into mutation-boundary path form."""

    return tuple((str(kind), str(label)) for kind, label in address.path)


def tree_path_to_diagnostic_string(path: TreePath | str | Iterable[TreePathStep | str]) -> str:
    """Render a mutation-boundary tree path for human and JSON diagnostics."""
    if isinstance(path, str):
        return path
    if not isinstance(path, Iterable):
        return str(path)
    steps: list[str] = []
    for step in path:
        if isinstance(step, str):
            steps.append(step)
            continue
        if not isinstance(step, Iterable):
            steps.append(str(step))
            continue
        step_tuple = tuple(step)
        if len(step_tuple) == 0:
            continue
        kind = str(step_tuple[0])
        label = str(step_tuple[1]) if len(step_tuple) > 1 else ""
        steps.append(f"{kind}:{label}" if label else kind)
    return "/".join(steps)


def operation_storage_boundary_prefixes(
    op: LegalOperation,
    declared_extra_prefixes: Sequence[TreePath] = (),
) -> TreePaths:
    """Return storage paths an operation is allowed to change by action shape.

    Structural child-list edits are observed at the parent path by
    ``diff_ir_paths``. Text edits are observed at the target path. Replacement
    usually changes the target node, but a payload with a different leaf key
    changes the parent child-list shape and therefore needs the parent boundary.
    """

    target_path = tree_path_from_legal_address(op.target)
    if str(op.target.special or "") == "whole_act":
        # A full-statute audit projects WHOLE_ACT onto the two physical
        # compartments before calling this helper.  The synthetic ``forest``
        # identity is useful as a receipt subject, but an empty prefix here
        # would authorize every coordinate, including statute metadata fields.
        # Keep the historical root-wide allowance for a single IRNode tree;
        # recognize the rooted projection explicitly so only body and
        # supplements are covered.
        if target_path == (("lawvm_root", "forest"),):
            return dedupe_tree_paths(
                (
                    (("lawvm_root", "body"),),
                    (("lawvm_root", "supplements"),),
                    *declared_extra_prefixes,
                )
            )
        return dedupe_tree_paths(((), *declared_extra_prefixes))

    action = op.action
    if action in {StructuralAction.TEXT_PATCH, StructuralAction.HEADING_REPLACE}:
        return dedupe_tree_paths((target_path, *declared_extra_prefixes))
    if action is StructuralAction.INSERT:
        return dedupe_tree_paths((_parent_tree_path(target_path), *declared_extra_prefixes))
    if action is StructuralAction.REPEAL:
        return dedupe_tree_paths((_parent_tree_path(target_path), *declared_extra_prefixes))
    if action is StructuralAction.RENUMBER:
        prefixes = [_parent_tree_path(target_path)]
        if op.destination is not None:
            prefixes.append(_parent_tree_path(tree_path_from_legal_address(op.destination)))
        return dedupe_tree_paths((*prefixes, *declared_extra_prefixes))
    if action is StructuralAction.MOVE:
        # A move is a declared migration across two sibling containers: the
        # source parent loses the witnessed subtree and the destination parent
        # receives it.  Keep both coordinates in the shared boundary so strict
        # apply can prove the complete CoW footprint instead of treating the
        # destination as an unexplained sibling mutation.
        prefixes = [_parent_tree_path(target_path)]
        if op.destination is not None:
            prefixes.append(
                _parent_tree_path(tree_path_from_legal_address(op.destination))
            )
        return dedupe_tree_paths((*prefixes, *declared_extra_prefixes))
    if action is StructuralAction.REPLACE:
        if _replace_payload_changes_target_key(op):
            return dedupe_tree_paths((_parent_tree_path(target_path), *declared_extra_prefixes))
        return dedupe_tree_paths((target_path, *declared_extra_prefixes))
    return dedupe_tree_paths((target_path, *declared_extra_prefixes))


def build_operation_mutation_boundary_report(
    before: IRNode,
    after: IRNode,
    op: LegalOperation,
    declared_extra_prefixes: Sequence[TreePath] = (),
) -> MutationBoundaryReport:
    """Build a mutation-boundary report from an operation's declared target."""

    return build_mutation_boundary_report(
        before,
        after,
        operation_storage_boundary_prefixes(op, declared_extra_prefixes),
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ChangedPathPartition:
    """Changed paths split by whether a declared boundary covers them."""

    covered_changed_paths: TreePaths
    unexplained_changed_paths: TreePaths

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "covered_changed_paths",
            _validated_tree_paths(self.covered_changed_paths, field_name="covered changed path", dedupe=False),
        )
        object.__setattr__(
            self,
            "unexplained_changed_paths",
            _validated_tree_paths(self.unexplained_changed_paths, field_name="unexplained changed path", dedupe=False),
        )


def partition_changed_paths(
    changed_paths: Sequence[TreePath],
    allowed_prefixes: Sequence[TreePath],
) -> ChangedPathPartition:
    """Partition changed paths into covered and unexplained paths."""

    issues = (
        *(
            issue
            for path in changed_paths
            for issue in validate_tree_path(path, field_name="changed path")
        ),
        *(
            issue
            for path in allowed_prefixes
            for issue in validate_tree_path(path, field_name="allowed prefix")
        ),
    )
    if issues:
        raise ValueError("; ".join(issues))
    allowed = tuple(allowed_prefixes)
    covered = tuple(path for path in changed_paths if path_has_prefix(path, allowed))
    unexplained = tuple(path for path in changed_paths if not path_has_prefix(path, allowed))
    return ChangedPathPartition(
        covered_changed_paths=covered,
        unexplained_changed_paths=unexplained,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MutationBoundaryReport:
    """Changed-path accounting against declared legal mutation regions."""

    changed_paths: TreePaths
    allowed_prefixes: TreePaths
    covered_changed_paths: TreePaths
    unexplained_changed_paths: TreePaths

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "changed_paths",
            _validated_tree_paths(self.changed_paths, field_name="changed path", dedupe=False),
        )
        object.__setattr__(
            self,
            "allowed_prefixes",
            _validated_tree_paths(self.allowed_prefixes, field_name="allowed prefix"),
        )
        object.__setattr__(
            self,
            "covered_changed_paths",
            _validated_tree_paths(self.covered_changed_paths, field_name="covered changed path", dedupe=False),
        )
        object.__setattr__(
            self,
            "unexplained_changed_paths",
            _validated_tree_paths(self.unexplained_changed_paths, field_name="unexplained changed path", dedupe=False),
        )


def build_mutation_boundary_report(
    before: IRNode,
    after: IRNode,
    allowed_prefixes: Sequence[TreePath],
) -> MutationBoundaryReport:
    """Diff two IR trees and classify changes by declared mutation boundaries."""

    changed_paths = diff_ir_paths(before, after)
    allowed = tuple(allowed_prefixes)
    partition = partition_changed_paths(changed_paths, allowed)
    return MutationBoundaryReport(
        changed_paths=changed_paths,
        allowed_prefixes=allowed,
        covered_changed_paths=partition.covered_changed_paths,
        unexplained_changed_paths=partition.unexplained_changed_paths,
    )


def diff_ir_paths(before: IRNode, after: IRNode) -> TreePaths:
    """Return structural paths whose node content or child shape differs."""

    return tuple(_diff_ir_paths(before, after, ()))


def diff_ir_paths_identity_pruned(before: IRNode, after: IRNode) -> TreePaths:
    """Identity-short-circuited variant of :func:`diff_ir_paths`.

    LawVM replay state is persistent: an apply that touches one subtree shares
    every untouched subtree by identity with the prior state. Pruning recursion
    at ``before is after`` makes a per-op before/after diff cost proportional to
    the touched region rather than the whole tree (~0.06ms median per op),
    which is what makes a passive per-op observed-vs-declared cross-check cheap
    enough to run on every op in the fold.
    """

    return tuple(_diff_ir_paths_identity_pruned(before, after, ()))


def unexplained_changed_paths(
    changed_paths: Sequence[TreePath],
    allowed_prefixes: Sequence[TreePath],
) -> TreePaths:
    """Return changed paths outside every declared mutation boundary prefix."""

    return partition_changed_paths(changed_paths, allowed_prefixes).unexplained_changed_paths


def path_has_prefix(path: TreePath, allowed_prefixes: Sequence[TreePath]) -> bool:
    """Return true when *path* is inside one of the allowed changed-path regions."""

    for prefix in allowed_prefixes:
        if len(path) >= len(prefix) and path[: len(prefix)] == prefix:
            return True
    return False


def path_is_strict_prefix(prefix: TreePath, full: TreePath) -> bool:
    """Return true when *prefix* is a proper ancestor path of *full*."""

    issues = (
        *validate_tree_path(prefix, field_name="prefix path"),
        *validate_tree_path(full, field_name="full path"),
    )
    if issues:
        raise ValueError("; ".join(issues))
    return len(prefix) < len(full) and full[: len(prefix)] == prefix


def normalize_tree_path_for_relation(
    path: TreePath,
    *,
    ignored_kinds: frozenset[str] = frozenset(),
) -> TreePath:
    """Drop relation-irrelevant path steps while preserving legal order."""

    issues = validate_tree_path(path)
    if issues:
        raise ValueError("; ".join(issues))
    return tuple(step for step in path if step[0] not in ignored_kinds)


def project_tree_paths_through_prefix(
    paths: TreePaths,
    prefix: TreePath,
    *,
    before: IRNode,
    after: IRNode,
) -> TreePathPrefixProjection:
    """Project a complete changed-path set through one exact leading prefix.

    An empty prefix is identity. A nonempty prefix denotes an optional root
    coordinate. A path is projectable only when its direct and prefixed
    spellings do not coexist anywhere in either state and its selected spelling
    resolves at most once per state. Mixed coordinate sets are likewise
    unprojectable. This frame-aware rule prevents a changed path from
    collapsing onto an unchanged alias that the diff set alone cannot expose.
    """

    if type(before) is not IRNode or type(after) is not IRNode:
        raise TypeError("before and after must be exactly IRNode")
    if type(paths) is not tuple:
        raise TypeError("paths must be exactly tuple")
    if type(prefix) is not tuple:
        raise TypeError("prefix must be exactly tuple")
    issues = _exact_tree_path_issues(prefix, field_name="prefix")
    for index, path in enumerate(paths):
        issues = (
            *issues,
            *_exact_tree_path_issues(path, field_name=f"paths[{index}]"),
        )
    if issues:
        raise ValueError("; ".join(issues))
    if not prefix:
        return TreePathPrefixProjection(
            projected_paths=paths,
            unprojectable_paths=(),
        )
    matching = tuple(
        path[: len(prefix)] == prefix
        for path in paths
    )
    mixed_coordinates = any(matching) and not all(matching)
    projected: list[TreePath] = []
    unprojectable: list[TreePath] = []
    for path, matches in zip(paths, matching, strict=True):
        if matches:
            candidate = path[len(prefix) :]
            direct_alias_exists = (
                _tree_path_occurrence_count(before, candidate) > 0
                or _tree_path_occurrence_count(after, candidate) > 0
            )
            selected_is_ambiguous = (
                _tree_path_occurrence_count(before, path) > 1
                or _tree_path_occurrence_count(after, path) > 1
            )
            if direct_alias_exists or selected_is_ambiguous:
                unprojectable.append(path)
            else:
                projected.append(candidate)
        else:
            prefixed_alias = prefix + path
            prefixed_alias_exists = (
                _tree_path_occurrence_count(before, prefixed_alias) > 0
                or _tree_path_occurrence_count(after, prefixed_alias) > 0
            )
            selected_is_ambiguous = (
                _tree_path_occurrence_count(before, path) > 1
                or _tree_path_occurrence_count(after, path) > 1
            )
            if mixed_coordinates or prefixed_alias_exists or selected_is_ambiguous:
                unprojectable.append(path)
            else:
                projected.append(path)
    return TreePathPrefixProjection(
        projected_paths=tuple(projected),
        unprojectable_paths=tuple(unprojectable),
    )


def _tree_path_occurrence_count(node: IRNode, path: TreePath) -> int:
    if not path:
        return 1
    step = path[0]
    return sum(
        _tree_path_occurrence_count(child, path[1:])
        for child in node.children
        if (_kind_str(child.kind), child.label or "") == step
    )


def paths_related(
    left: TreePath,
    right: TreePath,
    *,
    ignored_kinds: frozenset[str] = frozenset(),
    special_labels: frozenset[str] = frozenset(),
) -> bool:
    """Return whether two paths identify overlapping or symbolic sibling regions."""

    left = normalize_tree_path_for_relation(left, ignored_kinds=ignored_kinds)
    right = normalize_tree_path_for_relation(right, ignored_kinds=ignored_kinds)
    if left == right:
        return True
    if len(left) <= len(right) and right[: len(left)] == left:
        return True
    if len(right) <= len(left) and left[: len(right)] == right:
        return True
    if not left or not right:
        return False
    left_kind, left_label = left[-1]
    right_kind, right_label = right[-1]
    if left_kind != right_kind:
        return False
    if left[:-1] != right[:-1]:
        return False
    return left_label in special_labels or right_label in special_labels


def _diff_ir_paths(before: IRNode, after: IRNode, path: TreePath) -> list[TreePath]:
    if _node_without_children(before) != _node_without_children(after):
        return [path]
    before_keys = tuple((_kind_str(child.kind), child.label or "") for child in before.children)
    after_keys = tuple((_kind_str(child.kind), child.label or "") for child in after.children)
    if before_keys != after_keys:
        return [path]
    if not _child_identity_keys_are_unique(before_keys):
        if before == after:
            return []
        if not _duplicate_path_keys_have_stable_unique_shapes(before, after):
            if not _duplicate_path_key_groups_are_unchanged(
                before,
                after,
                before_keys,
            ):
                return [path]
            duplicate_keys = {
                key for key, count in Counter(before_keys).items() if count > 1
            }
            out: list[TreePath] = []
            for before_child, after_child, key in zip(
                before.children,
                after.children,
                before_keys,
                strict=True,
            ):
                if key not in duplicate_keys:
                    out.extend(
                        _diff_ir_paths(
                            before_child,
                            after_child,
                            path + (key,),
                        )
                    )
            return out
        duplicate_out = _diff_stably_distinct_duplicate_children(
            before,
            after,
            path,
            recurse=_diff_ir_paths,
        )
        return [path] if duplicate_out is None else duplicate_out
    out: list[TreePath] = []
    for before_child, after_child, key in zip(before.children, after.children, before_keys, strict=True):
        out.extend(_diff_ir_paths(before_child, after_child, path + (key,)))
    return out


def _diff_ir_paths_identity_pruned(before: IRNode, after: IRNode, path: TreePath) -> list[TreePath]:
    if before is after:
        return []
    if _node_without_children(before) != _node_without_children(after):
        return [path]
    before_children = before.children
    after_children = after.children
    if len(before_children) != len(after_children):
        # A child insertion/removal changes the host's shape.  The ordinary
        # key comparison below reaches the same conservative parent path, but
        # the length check avoids allocating two full key tuples first.
        return [path]

    # Persistent replay rebuilds only the ancestor chain around a changed
    # node.  On the common text/attribute replacement shape, every untouched
    # sibling is the exact same IRNode object.  Find those few changed slots by
    # identity before materialising all sibling path keys; then recurse only
    # through the changed, uniquely keyed slots.  This preserves the existing
    # duplicate-path proof by falling through to the original conservative
    # machinery whenever a changed key is duplicated or its key changes.
    changed_indices = [
        index
        for index, (before_child, after_child) in enumerate(
            zip(before_children, after_children, strict=True)
        )
        if before_child is not after_child
    ]
    if not changed_indices:
        return []
    changed_keys: list[TreePathStep] = []
    stable_key_slots = True
    for index in changed_indices:
        before_child = before_children[index]
        after_child = after_children[index]
        before_key = (_kind_str(before_child.kind), before_child.label or "")
        after_key = (_kind_str(after_child.kind), after_child.label or "")
        if before_key != after_key:
            stable_key_slots = False
            break
        changed_keys.append(before_key)
    if stable_key_slots:
        changed_key_set = set(changed_keys)
        seen_changed_keys: set[TreePathStep] = set()
        duplicate_changed_key = False
        for child in before_children:
            key = (_kind_str(child.kind), child.label or "")
            if key not in changed_key_set:
                continue
            if key in seen_changed_keys:
                duplicate_changed_key = True
                break
            seen_changed_keys.add(key)
        if not duplicate_changed_key:
            out: list[TreePath] = []
            for index, key in zip(changed_indices, changed_keys, strict=True):
                out.extend(
                    _diff_ir_paths_identity_pruned(
                        before_children[index],
                        after_children[index],
                        path + (key,),
                    )
                )
            return out

    before_keys = tuple((_kind_str(child.kind), child.label or "") for child in before.children)
    after_keys = tuple((_kind_str(child.kind), child.label or "") for child in after.children)
    if before_keys != after_keys:
        return [path]
    if not _child_identity_keys_are_unique(before_keys):
        if before == after:
            return []
        if not _duplicate_path_keys_have_stable_unique_shapes(before, after):
            if not _duplicate_path_key_groups_are_unchanged(
                before,
                after,
                before_keys,
            ):
                return [path]
            duplicate_keys = {
                key for key, count in Counter(before_keys).items() if count > 1
            }
            out: list[TreePath] = []
            for before_child, after_child, key in zip(
                before.children,
                after.children,
                before_keys,
                strict=True,
            ):
                if key not in duplicate_keys:
                    out.extend(
                        _diff_ir_paths_identity_pruned(
                            before_child,
                            after_child,
                            path + (key,),
                        )
                    )
            return out
        duplicate_out = _diff_stably_distinct_duplicate_children(
            before,
            after,
            path,
            recurse=_diff_ir_paths_identity_pruned,
        )
        return [path] if duplicate_out is None else duplicate_out
    out: list[TreePath] = []
    for before_child, after_child, key in zip(before.children, after.children, before_keys, strict=True):
        out.extend(_diff_ir_paths_identity_pruned(before_child, after_child, path + (key,)))
    return out


def _child_identity_keys_are_unique(
    keys: tuple[TreePathStep, ...],
) -> bool:
    """Whether unordinaled child paths identify exactly one sibling."""

    return len(keys) == len(set(keys))


def _duplicate_path_key_groups_are_unchanged(
    before: IRNode,
    after: IRNode,
    keys: tuple[TreePathStep, ...],
) -> bool:
    """Prove ambiguous sibling groups stayed structurally byte-identical.

    An unrelated group of anonymous headings must not collapse a uniquely
    addressed section change to their common chapter.  We do not attempt to
    pair or identify members of an ambiguous group: every duplicate-key group
    must remain equal in source order.  If any member or ordering differs, the
    conservative parent-path result remains mandatory.
    """

    duplicate_keys = {key for key, count in Counter(keys).items() if count > 1}
    return all(
        tuple(
            child
            for child, child_key in zip(
                before.children,
                keys,
                strict=True,
            )
            if child_key == duplicate_key
        )
        == tuple(
            child
            for child, child_key in zip(
                after.children,
                keys,
                strict=True,
            )
            if child_key == duplicate_key
        )
        for duplicate_key in duplicate_keys
    )


def _duplicate_path_keys_have_stable_unique_shapes(
    before: IRNode,
    after: IRNode,
) -> bool:
    """Prove duplicate path-key children pair without positional identity.

    Some source wrappers share the same ``(kind, label)`` path step while
    carrying distinct stable node metadata (for example, named body and
    conclusions containers).  Independently reconstructed snapshots do not
    preserve Python object identity, so use the full child shape excluding
    descendants only when it is unchanged across the transition and uniquely
    identifies every sibling.  Otherwise the conservative parent-path result
    remains mandatory.
    """

    before_direct = tuple(
        (
            (_kind_str(child.kind), child.label or ""),
            _node_without_children(child),
        )
        for child in before.children
    )
    after_direct = tuple(
        (
            (_kind_str(child.kind), child.label or ""),
            _node_without_children(child),
        )
        for child in after.children
    )
    if before_direct != after_direct:
        return False
    if _identities_are_unique(before_direct):
        # Preserve the cheap, pre-existing direct-shape path for ordinary
        # wrappers.  Descendant traversal is needed only for genuinely
        # indistinguishable direct shapes.
        return True

    duplicate_direct = _repeated_identities(before_direct)
    before_identities = tuple(
        _child_pairing_signature(
            child,
            include_stable_identity=identity in duplicate_direct,
        )
        for child, identity in zip(before.children, before_direct, strict=True)
    )
    after_identities = tuple(
        _child_pairing_signature(
            child,
            include_stable_identity=identity in duplicate_direct,
        )
        for child, identity in zip(after.children, after_direct, strict=True)
    )
    if before_identities != after_identities:
        return False
    return _identities_are_unique(before_identities)


def _identities_are_unique[T](items: tuple[T, ...]) -> bool:
    """True when every item occurs once. Equality-only if an item is unhashable."""

    try:
        return len(items) == len(set(items))
    except TypeError:
        return all(identity not in items[:index] for index, identity in enumerate(items))


def _repeated_identities[T](items: tuple[T, ...]) -> tuple[T, ...]:
    """Items whose value occurs more than once, in source order, repeats kept."""

    try:
        counts = Counter(items)
    except TypeError:
        return tuple(identity for identity in items if items.count(identity) > 1)
    return tuple(identity for identity in items if counts[identity] > 1)


def _child_pairing_signature(
    child: IRNode,
    *,
    include_stable_identity: bool,
) -> _ChildPairingSignature:
    """Return explicit, non-positional pairing evidence for one child.

    Anonymous wrappers in enacted UK XML often have identical direct shape but
    contain a section with a stable ``id``/``eId``.  Carrying that descendant
    identity into the diff signature lets the accounting walk pair the
    wrapper without widening the legal mutation boundary.  If no explicit
    identifier is present, the result remains ``None`` and the caller keeps
    the conservative parent-path finding.
    """

    return _ChildPairingSignature(
        path_key=(_kind_str(child.kind), child.label or ""),
        shape=_node_without_children(child),
        stable_subtree_identity=(
            _stable_subtree_identity(child) if include_stable_identity else None
        ),
    )


def _stable_subtree_identity(
    node: IRNode,
) -> tuple[tuple[str, str], ...] | None:
    """Collect the nearest explicit stable IDs in a subtree, in source order.

    This is intentionally a narrow accounting aid, not a general identity
    inference mechanism: only non-blank string-valued ``id`` and ``eId``
    attributes count.  Missing, malformed, or duplicated evidence is handled
    by the caller as unresolved and therefore remains conservative.  The
    search stops at the first depth that supplies an explicit ID, so deeper
    content cannot widen the pairing claim.
    """

    frontier = (node,)
    while frontier:
        entries: list[tuple[str, str]] = []
        next_frontier: list[IRNode] = []
        for current in frontier:
            for attr_name in ("eId", "id"):
                value = current.attrs.get(attr_name)
                if type(value) is str and value.strip():
                    entries.append((attr_name, value.strip()))
            next_frontier.extend(current.children)
        if entries:
            # The nearest explicit IDs are the narrowest available source
            # discriminator.  Do not scan or fold deeper rendered content into
            # the pairing key once this level has supplied one.
            return tuple(entries)
        frontier = tuple(next_frontier)
    return None


_DiffFunction: TypeAlias = Callable[[IRNode, IRNode, TreePath], list[TreePath]]


def _diff_stably_distinct_duplicate_children(
    before: IRNode,
    after: IRNode,
    path: TreePath,
    *,
    recurse: _DiffFunction,
) -> list[TreePath] | None:
    """Descend only when every emitted suffix identifies one duplicate sibling.

    Stable wrapper metadata can pair child snapshots, but that metadata is not
    carried in ``TreePath``.  A relative changed path is therefore usable only
    when no other sibling with the same emitted path step contains that suffix.
    Returning ``None`` preserves the conservative parent-path finding.
    """

    primary_keys = tuple(
        (_kind_str(child.kind), child.label or "") for child in before.children
    )
    relative_by_index = tuple(
        tuple(recurse(before_child, after_child, ()))
        for before_child, after_child in zip(
            before.children,
            after.children,
            strict=True,
        )
    )
    for index, relative_paths in enumerate(relative_by_index):
        for relative_path in relative_paths:
            if any(
                other_index != index
                and primary_keys[other_index] == primary_keys[index]
                and (
                    _tree_contains_relative_path(
                        before.children[other_index],
                        relative_path,
                    )
                    or _tree_contains_relative_path(
                        after.children[other_index],
                        relative_path,
                    )
                )
                for other_index in range(len(primary_keys))
            ):
                return None
    return [
        path + (primary_keys[index],) + relative_path
        for index, relative_paths in enumerate(relative_by_index)
        for relative_path in relative_paths
    ]


def _tree_contains_relative_path(node: IRNode, path: TreePath) -> bool:
    if not path:
        return True
    step = path[0]
    return any(
        (_kind_str(child.kind), child.label or "") == step
        and _tree_contains_relative_path(child, path[1:])
        for child in node.children
    )


def _node_without_children(node: IRNode) -> NodeShapeSignature:
    return NodeShapeSignature(
        kind=_kind_str(node.kind),
        label=node.label,
        text=node.text,
        attrs=tuple(sorted(dict(node.attrs).items())),
    )


def _parent_tree_path(path: TreePath) -> TreePath:
    if not path:
        return ()
    return path[:-1]


def _replace_payload_changes_target_key(op: LegalOperation) -> bool:
    if op.payload is None or not op.target.path:
        return False
    target_kind, target_label = op.target.path[-1]
    payload_key = (_kind_str(op.payload.kind), op.payload.label or "")
    return payload_key != (str(target_kind), str(target_label))


def dedupe_tree_paths(paths: Iterable[TreePath]) -> TreePaths:
    """Return tree paths in first-seen order after string-normalizing steps."""
    seen: set[TreePath] = set()
    result: list[TreePath] = []
    for path in paths:
        normalized = tuple((str(kind), str(label)) for kind, label in path)
        if normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return tuple(result)


def _validated_tree_paths(paths: Sequence[TreePath], *, field_name: str, dedupe: bool = True) -> TreePaths:
    normalized = dedupe_tree_paths(paths) if dedupe else tuple(
        tuple((str(kind), str(label)) for kind, label in path) for path in paths
    )
    issues = tuple(
        issue
        for path in normalized
        for issue in validate_tree_path(path, field_name=field_name)
    )
    if issues:
        raise ValueError("; ".join(issues))
    return normalized


def _dedupe_tree_paths(paths: Iterable[TreePath]) -> TreePaths:
    return dedupe_tree_paths(paths)
