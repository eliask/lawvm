"""Compartment-aware tree-path projection for :class:`IRStatute` state.

``IRStatute`` is a forest: the main ``body`` tree and the authoritative
``supplements`` tuple are distinct address roots.  Projecting only ``body`` (or
flattening both collections under one anonymous node) makes supplement writes
invisible and permits same-shaped body/supplement paths to collide.  This
module gives the apply/evidence plane one lossless coordinate system:

``(("lawvm_root", "body"), ...)`` and
``(("lawvm_root", "supplements"), ...)``.

The projection is evidence-only.  It never becomes a replay tree and never
authorizes a mutation; replay continues to consume the canonical
``IRStatute``/``LegalAddress`` objects.  Core interprets only its own
``IRStatute.body`` default.  A non-``None`` ``LegalAddress.root`` is carried
verbatim as the compartment label, preserving frontend-local root vocabularies.
"""

from lawvm.core import tree_ops
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    build_legal_operation_for_statute_audit_roots,
)
from lawvm.core.mutation_boundary import (
    TreePath,
    TreePathStep,
    TreePaths,
    dedupe_tree_paths,
    diff_ir_paths_identity_pruned,
)
from lawvm.core.range_migration import RangeMigrationSpec, RangeMigrationStep
from lawvm.core.semantic_types import IRNodeKind

STATUTE_ROOT_PATH_KIND = "lawvm_root"
STATUTE_BODY_ROOT_LABEL = "body"
STATUTE_SUPPLEMENTS_ROOT_LABEL = "supplements"
STATUTE_FOREST_ROOT_LABEL = "forest"
STATUTE_FIELD_PATH_KIND = "lawvm_statute_field"

def statute_root_step(root: str | None) -> TreePathStep:
    """Return the reserved evidence-path step for one address compartment."""

    selected_root = root or STATUTE_BODY_ROOT_LABEL
    if selected_root == STATUTE_FOREST_ROOT_LABEL:
        # ``forest`` is the synthetic subject used for a whole-statute receipt;
        # accepting it as an ordinary compartment would make
        # ``root_statute_tree_path((), root="forest")`` collide with
        # ``statute_forest_root_path()`` and let a malformed address masquerade
        # as a whole-statute coordinate.  Keep the evidence namespace
        # injective and fail at the projection waist instead of silently
        # choosing one meaning.
        raise ValueError(
            "statute compartment root 'forest' is reserved for the synthetic "
            "whole-statute evidence path"
        )
    return (STATUTE_ROOT_PATH_KIND, selected_root)


def statute_forest_root_path() -> TreePath:
    """Return the evidence-only path naming the complete statute forest."""

    return ((STATUTE_ROOT_PATH_KIND, STATUTE_FOREST_ROOT_LABEL),)


def root_statute_tree_path(path: TreePath, *, root: str | None) -> TreePath:
    """Place a compartment-relative path in the canonical statute frame."""

    return (statute_root_step(root), *path)


def rooted_tree_path_from_legal_address(address: LegalAddress) -> TreePath:
    """Project a legal address into the canonical statute evidence frame."""

    if str(address.special or "") == "whole_act":
        return statute_forest_root_path()

    return root_statute_tree_path(
        tuple((str(kind), str(label or "")) for kind, label in address.path),
        root=address.root,
    )


def rooted_legal_address(address: LegalAddress) -> LegalAddress:
    """Return an audit-only address whose path includes its compartment root.

    Sparse ordinal indices are shifted by one because the evidence-only root
    step is prepended.  The original address is never mutated or replaced on
    the replay operation.
    """

    return LegalAddress(
        path=rooted_tree_path_from_legal_address(address),
        special=address.special,
        ordinals=tuple((index + 1, ordinal) for index, ordinal in address.ordinals),
        root=None,
    )


def rooted_operation_for_statute_audit(op: LegalOperation) -> LegalOperation:
    """Project the address fields used by core storage-boundary accounting."""

    rooted_range_migration = (
        RangeMigrationSpec(
            steps=tuple(
                RangeMigrationStep(
                    source=rooted_legal_address(step.source),
                    destination=rooted_legal_address(step.destination),
                )
                for step in op.range_migration.steps
            )
        )
        if op.range_migration is not None
        else None
    )
    return build_legal_operation_for_statute_audit_roots(
        op,
        target=rooted_legal_address(op.target),
        destination=(
            rooted_legal_address(op.destination)
            if op.destination is not None
            else None
        ),
        range_migration=rooted_range_migration,
    )


def _supplements_projection(statute: IRStatute) -> IRNode:
    """Build a proof-only root whose children retain supplement identities."""

    return IRNode(
        kind=IRNodeKind.BODY,
        label=STATUTE_SUPPLEMENTS_ROOT_LABEL,
        children=statute.supplements,
    )


def diff_ir_statute_paths_identity_pruned(
    before: IRStatute,
    after: IRStatute,
) -> TreePaths:
    """Return every changed ``IRStatute`` path in a collision-free root frame."""

    if type(before) is not IRStatute or type(after) is not IRStatute:
        raise TypeError("before and after must be exactly IRStatute")
    if before is after:
        return ()

    body_paths = (
        ()
        if before.body is after.body
        else tuple(
            root_statute_tree_path(path, root=None)
            for path in diff_ir_paths_identity_pruned(before.body, after.body)
        )
    )
    # Persistent IRStatute writes preserve the untouched supplements tuple by
    # identity.  Avoid constructing two proof-only projection roots for those
    # body-local writes; when the tuple identity differs, retain the existing
    # collision-free supplement diff and all duplicate-path proofs.
    supplement_paths = (
        ()
        if before.supplements is after.supplements
        else tuple(
            root_statute_tree_path(path, root=STATUTE_SUPPLEMENTS_ROOT_LABEL)
            for path in diff_ir_paths_identity_pruned(
                _supplements_projection(before),
                _supplements_projection(after),
            )
        )
    )
    field_paths: list[TreePath] = []
    for field_name, before_value, after_value in (
        ("statute_id", before.statute_id, after.statute_id),
        ("title", before.title, after.title),
        ("metadata", before.metadata, after.metadata),
    ):
        if before_value != after_value:
            field_paths.append(((STATUTE_FIELD_PATH_KIND, field_name),))
    return dedupe_tree_paths((*body_paths, *supplement_paths, *field_paths))


def resolve_ir_statute_tree_path(
    statute: IRStatute,
    path: TreePath,
) -> IRNode | None:
    """Resolve one canonical rooted evidence path against an ``IRStatute``.

    The single-segment recursive fallback matches the established receipt
    resolver: UK and other frontends may carry transparent structural wrappers
    between a legal address and its physical node.  Ambiguous recursive matches
    remain unresolved because ``tree_ops.find`` owns that conservative choice.
    """

    if type(statute) is not IRStatute:
        raise TypeError("statute must be exactly IRStatute")
    if not path or path[0][0] != STATUTE_ROOT_PATH_KIND:
        return None
    root_label = path[0][1]
    relative = path[1:]
    if root_label == STATUTE_BODY_ROOT_LABEL:
        root = statute.body
    elif root_label == STATUTE_SUPPLEMENTS_ROOT_LABEL:
        root = _supplements_projection(statute)
    else:
        # ``IRStatute`` currently stores exactly body + supplements.  Unknown
        # frontend-local roots stay visible in addresses but cannot be guessed
        # onto either physical compartment.
        return None
    if not relative:
        return root
    node = tree_ops.resolve(root, list(relative))
    if node is None and len(relative) == 1:
        kind, label = relative[0]
        if label:
            found = tree_ops.find(root, kind, label)
            if found is not None:
                node = tree_ops.resolve(root, list(found))
    return node


__all__ = [
    "STATUTE_BODY_ROOT_LABEL",
    "STATUTE_FIELD_PATH_KIND",
    "STATUTE_FOREST_ROOT_LABEL",
    "STATUTE_ROOT_PATH_KIND",
    "STATUTE_SUPPLEMENTS_ROOT_LABEL",
    "diff_ir_statute_paths_identity_pruned",
    "resolve_ir_statute_tree_path",
    "root_statute_tree_path",
    "statute_forest_root_path",
    "rooted_legal_address",
    "rooted_operation_for_statute_audit",
    "rooted_tree_path_from_legal_address",
    "statute_root_step",
]
