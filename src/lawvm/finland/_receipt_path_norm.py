"""Finland-local receipt-side path canonicalization (Wave N3a PR1).

Single source of truth for two pure-form canonicalizations the op-level
``WriteReceipt.bound_target_path`` needs to reconcile with the IR-diff
``landed_primary_path`` under the receipt's tuple-equality divergence check
(``WriteReceipt.divergence_explained``):

1. Wrapper-root strip — drop a single leading ``("hcontainer", "")`` body-root
   wrapper step that the FI replay IR carries (constructed by
   ``replay_products._ensure_body_hcontainer``) but op-nominal
   ``LegalAddress`` target paths do not. Mirrors
   ``core.mutation_accounting._WRAPPER_ROOT_STEP`` / ``_strip_wrapper_root``;
   the receipt-side host keeps its own copy so the receipt-boundary arm
   does not couple to the undeclared-touch cross-check module.
2. Kind-alias reconciliation — rewrite legal-address vocabulary kinds
   (``item`` / ``subitem`` for kohta / alakohta) to the IR-kind vocabulary
   the diff emits (``paragraph`` / ``subparagraph``). A kohta is stored as
   :data:`IRNodeKind.PARAGRAPH` in the FI IR (witness:
   ``apply_ir_ops._relabel_item_ir``). A subitem is
   :data:`IRNodeKind.SUBPARAGRAPH`. The legal-address path uses ``item`` /
   ``subitem``; the IR diff path uses ``paragraph`` / ``subparagraph`` for
   the same nodes — Pattern C per ``BOUND_TARGET_PATH_NORMALIZATION_DESIGN``
   §1.3.

Both canonicalizations are pure-form aliasing — no new authority relation is
minted, no information is lost (the label of every path step is preserved;
only the kind label is rewritten to the IR vocabulary). They exist so
``bound_target_path`` threaded from a rop's ``resolved_target_address`` (per
``BOUND_TARGET_PATH_NORMALIZATION_DESIGN`` §3 PR1) clears the 29 Pattern-C
kind-label-mismatch false-positives on the green corpus ``1997/1339`` (count
115 → 86). The 71+15 Pattern-A/B prefix-count cases (86) remain surfaced as
false-positives pending PR2's prefix-equivalence rule.

Cross-jurisdiction note (§2.3): the alias map is Finland-local — ``item`` ↔
``IRNodeKind.PARAGRAPH`` is a finland IR convention; a globally-canonical
kind vocabulary is explicitly deferred per AGENTS.md §2.3. This module hosts
the FI-local alias fact; ``payload_realization_audit._TARGET_NODE_KINDS``
re-imports the shared map, and the receipt, timeline-lineage, and
prefix-equivalence consumers reuse the same canonical direction (rule-of-three
per §2.6: the representation map must not be copied at each seam).
"""

from collections.abc import Iterable, Mapping

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.mutation_boundary import TreePath, TreePaths
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import normalized_label_key, resolve

# The FI replay IR is rooted under an unlabeled ``("hcontainer", "")`` wrapper
# (constructed by ``replay_products._ensure_body_hcontainer``). Tree-diff paths
# carry this leading step while op-nominal ``LegalAddress`` target paths do
# not. Mirrors ``core.mutation_accounting._WRAPPER_ROOT_STEP``; the receipt
# host keeps its own copy so the receipt-boundary arm stays decoupled from
# the undeclared-touch cross-check module (both must agree on the wrapper shape).
_FI_RECEIPT_WRAPPER_ROOT_STEP: TreePath = (("hcontainer", ""),)

# Finland-local legal-address-vocabulary → IR-kind-vocabulary equivalence map.
# A kohta (legal-address ``item``) is stored in the FI IR as EITHER
# :data:`IRNodeKind.ITEM` (the generic name) OR — the production convention —
# :data:`IRNodeKind.PARAGRAPH` (the FI kohta carrier, per
# ``apply_ir_ops._relabel_item_ir``). The receipt-side canonicalization picks
# the canonical IR form via :data:`_FI_KIND_ALIAS_CANONICAL_IR_STR` below; this
# map is the equivalence relation (used by :func:`_reconcile_kind_alias`).
#
# Single source of truth — ``payload_realization_audit._TARGET_NODE_KINDS``
# imports from this constant rather than keeping its own copy, so the alias
# fact lives in exactly one place (rule-of-three per §2.6).
_FI_KIND_ALIAS_TO_IR: Mapping[str, frozenset[IRNodeKind]] = {
    "part": frozenset({IRNodeKind.PART}),
    "chapter": frozenset({IRNodeKind.CHAPTER}),
    "section": frozenset({IRNodeKind.SECTION}),
    "subsection": frozenset({IRNodeKind.SUBSECTION}),
    "item": frozenset({IRNodeKind.ITEM, IRNodeKind.PARAGRAPH}),
    "subitem": frozenset({IRNodeKind.SUBPARAGRAPH}),
}


# Canonical IR-kind string for each legal-address-vocabulary kind. The FI IR
# convention (witness: ``apply_ir_ops._relabel_item_ir`` documents "An ``item``
# (kohta) is a :data:`IRNodeKind.PARAGRAPH` node carrying a visible ``N)``
# marker") picks :data:`IRNodeKind.PARAGRAPH` for kohta and
# :data:`IRNodeKind.SUBPARAGRAPH` for alakohta. Used by
# :func:`_normalize_receipt_path_for_comparison` to rewrite the bound path
# (from the rop's legal-address vocabulary) into the IR-kind vocabulary the
# diff's ``landed_primary_path`` already uses, so the tuple-equality
# divergence check compares canonical-form paths. Used symmetrically on the
# landed side (a no-op there — the diff already emits IR-kind vocabulary).
_FI_KIND_ALIAS_CANONICAL_IR_STR: Mapping[str, str] = {
    "part": IRNodeKind.PART.value,
    "chapter": IRNodeKind.CHAPTER.value,
    "section": IRNodeKind.SECTION.value,
    "subsection": IRNodeKind.SUBSECTION.value,
    "item": IRNodeKind.PARAGRAPH.value,
    "subitem": IRNodeKind.SUBPARAGRAPH.value,
}


def _strip_wrapper_root(path: TreePath) -> TreePath:
    """Drop leading unlabeled body-root ``hcontainer`` wrapper steps.

    Mirrors ``core.mutation_accounting._strip_wrapper_root``. The receipt-side
    host keeps its own copy so the receipt-boundary arm does not couple to the
    undeclared-touch cross-check module. A NAMED ``("hcontainer", "<label>")``
    step used by some provisions-wrapper subtrees is preserved — only
    unlabeled body-root wrappers are stripped. Resolver-equivalent empty
    labels (``""``, ``" "``, ``"."``, … via ``normalized_label_key``) count
    as the unlabeled body wrapper, matching ``tree_ops.resolve``. Strip every
    leading empty-normalized wrapper so duplicated body-root spellings cannot
    evade no-touch; named wrappers stay intact.
    """
    wrapper_kind, _wrapper_label = _FI_RECEIPT_WRAPPER_ROOT_STEP[0]
    out = path
    while out:
        kind, label = out[0]
        if kind != wrapper_kind or normalized_label_key(label):
            break
        out = out[1:]
    return out


def fi_leading_body_wrapper_prefix(path: TreePath) -> TreePath:
    """Exact leading prefix of consecutive empty-normalized body ``hcontainer`` steps."""

    wrapper_kind, _ = _FI_RECEIPT_WRAPPER_ROOT_STEP[0]
    prefix: list[tuple[str, str]] = []
    for kind, label in path:
        if kind != wrapper_kind or normalized_label_key(label):
            break
        prefix.append((kind, label))
    return tuple(prefix)


def fi_longest_leading_body_wrapper_prefix(paths: TreePaths) -> TreePath:
    """Longest :func:`fi_leading_body_wrapper_prefix` among ``paths``."""

    longest: TreePath = ()
    for path in paths:
        candidate = fi_leading_body_wrapper_prefix(path)
        if len(candidate) > len(longest):
            longest = candidate
    return longest


def fi_resolve_mutation_boundary_strip_prefix(paths: TreePaths) -> TreePath:
    """Expand FI ``strip_root_prefix`` to match receipt-side wrapper stripping.

    Serialized promotion subjects still bind one logical body wrapper step.
    Tree-diff and event paths may carry duplicate empty-normalized leading
    ``hcontainer`` spellings; project through every such step so observed
    paths align with :func:`_normalize_receipt_path_for_comparison`.
    """

    longest = fi_longest_leading_body_wrapper_prefix(paths)
    return longest if longest else _FI_RECEIPT_WRAPPER_ROOT_STEP


def fi_mutation_boundary_strip_prefix_for_ir_diff(
    before: IRNode,
    after: IRNode,
    *,
    observed_paths: TreePaths | None = None,
) -> TreePath:
    """Resolve ``strip_root_prefix`` for one before/after IR diff."""

    if observed_paths is None:
        from lawvm.core.tree_ops import diff_ir_paths_identity_pruned

        observed_paths = diff_ir_paths_identity_pruned(before, after)
    return fi_resolve_mutation_boundary_strip_prefix(observed_paths)


def fi_mutation_boundary_strip_prefix_for_event_paths(
    paths: Iterable[TreePath],
) -> TreePath:
    """Resolve ``strip_root_prefix`` from mutation-event touched paths."""

    return fi_resolve_mutation_boundary_strip_prefix(tuple(paths))


def _reconcile_kind_alias(kind: str) -> frozenset[IRNodeKind]:
    """Return the IR-kind equivalence set for a legal-address-vocabulary kind.

    A single-element frozenset for kinds whose legal-address name matches the
    IR kind name exactly (``part`` / ``chapter`` / ``section`` /
    ``subsection``). For ``item`` (kohta) the set is ``{ITEM, PARAGRAPH}``
    because the legal-address vocabulary uses ``item`` for both, while the FI
    IR concretely stores the kohta as :data:`IRNodeKind.PARAGRAPH`. An empty
    frozenset for kinds not in the alias map (``hcontainer`` / ``heading`` /
    ``content`` / etc., which are already in IR-kind vocabulary).

    Used by the receipt-side comparison to recognize that two path steps with
    kind labels in the same equivalence set identify the same node (the
    canonical-direction rewrite picks one canonical form via
    :data:`_FI_KIND_ALIAS_CANONICAL_IR_STR`).
    """
    return _FI_KIND_ALIAS_TO_IR[kind] if kind in _FI_KIND_ALIAS_TO_IR else frozenset()


def _reconcile_path_step_kind(kind: str) -> str:
    """Return the canonical IR-kind string for a path step's kind label.

    No-op for kinds already in IR-kind vocabulary (``paragraph`` / ``section``
    / ``hcontainer`` etc., which are not keys in the legal-address alias map).
    For ``item`` / ``subitem`` returns ``paragraph`` / ``subparagraph``
    respectively (the FI IR's actual storage kind for kohta / alakohta).

    This is the canonical-direction step (the rewrite that aligns rop-bound
    paths with the IR-kind-vocabulary paths the diff emits); paired with
    :func:`_reconcile_kind_alias` which exposes the equivalence relation.
    """
    return _FI_KIND_ALIAS_CANONICAL_IR_STR.get(kind, kind)


def _project_fi_semantic_address_to_ir_storage(
    address: LegalAddress,
) -> LegalAddress:
    """Project one FI semantic address into the concrete IR path vocabulary.

    ``LegalAddress`` values emitted by the FI semantic/apply seam call a
    numbered kohta an ``item``.  The FI IR and timeline owners store that same
    leaf as a ``paragraph`` (and an alakohta as ``subparagraph``).  This is a
    representation projection for a consumer whose keys are IR storage
    addresses; it does not rewrite the semantic address carried by an
    operation, receipt, or public migration ledger.

    The projection is deliberately one-way.  An IR ``paragraph`` is not
    guessed to be a semantic ``item`` because a paragraph can also be a
    jurisdiction-local non-item carrier outside the proven FI kohta seam.
    """
    if type(address) is not LegalAddress:
        raise TypeError(
            "_project_fi_semantic_address_to_ir_storage requires an exact "
            "LegalAddress"
        )
    projected_path = tuple(
        (_reconcile_path_step_kind(kind), label) for kind, label in address.path
    )
    if projected_path == address.path:
        return address
    return LegalAddress(
        path=projected_path,
        special=address.special,
        ordinals=address.ordinals,
        root=address.root,
    )


def _normalize_receipt_path_for_comparison(path: TreePath) -> TreePath:
    """Apply the receipt-side canonical form: wrapper-strip + kind-alias rewrite.

    Used by ``apply_resolved_op._collect_op_write_receipt`` on BOTH the
    bound-side path (rop's ``resolved_target_address.path``) AND the
    landed-side path (the IR-diff's first observed path) so the receipt's
    tuple-equality ``divergence_explained`` check compares canonical-form
    paths. Both transformations are pure-form aliasing — no information is
    lost (the label of every step is preserved; only the kind label is
    rewritten to the IR vocabulary and a single leading unlabeled body-root
    wrapper step is stripped).

    Order (per ``BOUND_TARGET_PATH_NORMALIZATION_DESIGN`` §2): wrapper-strip
    first (the leading ``("hcontainer", "")`` step's kind is not in the
    alias map, so the kind-alias rewrite is a no-op for it either way — the
    two transformations commute, but the design doc names wrapper-strip
    first).
    """
    stripped = _strip_wrapper_root(path)
    return tuple(
        (_reconcile_path_step_kind(kind), label) for kind, label in stripped
    )


def _resolve_canonical_receipt_path(
    ir: IRNode,
    path: TreePath,
) -> IRNode | None:
    """Resolve one FI receipt path across the optional body wrapper."""

    if not path:
        wrapper = resolve(ir, _FI_RECEIPT_WRAPPER_ROOT_STEP)
        return wrapper if wrapper is not None else ir
    direct = resolve(ir, path)
    wrapped = resolve(ir, _FI_RECEIPT_WRAPPER_ROOT_STEP + path)
    if direct is not None and wrapped is not None:
        return None
    return direct if direct is not None else wrapped


def _qualify_canonical_receipt_storage_path(
    ir: IRNode,
    path: TreePath,
) -> TreePath | None:
    """Return the unique concrete FI storage path for a canonical receipt path.

    Receipt paths deliberately omit the optional body ``hcontainer`` wrapper,
    while core tree operations require the concrete path present in ``ir``.
    This is the path-valued companion to
    :func:`_resolve_canonical_receipt_path`: direct and wrapped matches are
    accepted only when exactly one exists.  The empty canonical path denotes
    the legal body root, which is the wrapper when present and the supplied IR
    root otherwise.
    """

    if not path:
        wrapper = resolve(ir, _FI_RECEIPT_WRAPPER_ROOT_STEP)
        return _FI_RECEIPT_WRAPPER_ROOT_STEP if wrapper is not None else ()
    wrapped_path = _FI_RECEIPT_WRAPPER_ROOT_STEP + path
    direct_count = _receipt_path_occurrence_count(ir, path)
    wrapped_count = _receipt_path_occurrence_count(ir, wrapped_path)
    if direct_count + wrapped_count != 1:
        return None
    return path if direct_count == 1 else wrapped_path


def _receipt_path_occurrence_count(
    node: IRNode,
    path: TreePath,
) -> int:
    """Count exact kind+label path occurrences without first-match fallback."""

    if not path:
        return 1
    kind, label = path[0]
    label_key = normalized_label_key(label)
    return sum(
        _receipt_path_occurrence_count(child, path[1:])
        for child in node.children
        if child.kind.value == kind
        and normalized_label_key(child.label) == label_key
    )
