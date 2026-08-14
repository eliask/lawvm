"""IR lowering and observed-target resolution for Korean replay claims.

This module owns the representation bridge from the Korean observed-state
frontend to LawVM's typed IR and operations.  It deliberately has no CLI or
archive I/O dependency; the replay orchestrator consumes these helpers after
the parser has emitted typed claims.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import replace

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    LegalOperation,
    TextPatchSpec,
    TextSelector,
)
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction, TextPatchKindEnum
from lawvm.core.tree_ops import (
    AmbiguousLookupError,
    MissingPathError,
    resolve_required,
)
from lawvm.korea.replay_parser import (
    KoreanArticleInsertionClaim,
    KoreanArticleInsertionGroupClaim,
    KoreanArticleRepealClaim,
    KoreanArticleReplacementClaim,
    KoreanArticleReplacementGroupClaim,
    KoreanQuotedDeletionClaim,
    KoreanQuotedInsertionClaim,
    KoreanQuotedInsertionGroupClaim,
    KoreanQuotedReplacementClaim,
    KoreanQuotedTarget,
    KoreanReplayClaim,
    KoreanReplayFinding,
    KoreanScopedInsertionClaim,
    KoreanScopedInsertionGroupClaim,
    KoreanScopedRepealClaim,
    KoreanScopedReplacementClaim,
    KoreanScopedReplacementGroupClaim,
    _canonical_label,
    _finding,
    _structured_scoped_payload,
)
from lawvm.korea.observed_state import (
    KoreanIdentityStatus,
    KoreanObservedNode,
    KoreanObservedNodeKind,
    KoreanObservedState,
)
from lawvm.korea.replay_transport import (
    _allows_comma_conjunction_normalization,
    _allows_dot_variant_normalization,
    _allows_form_prefix_normalization,
    _allows_list_separator_normalization,
    _allows_whitespace_normalization,
    _replace_comma_conjunction_variant_text,
    _replace_dot_variant_operation_text,
    _replace_dot_variant_text,
    _replace_form_prefix_variant_text,
    _replace_list_separator_variant_text,
    _replace_quoted_insertion_text,
    _replace_whitespace_variant_text,
)


def _observed_kind_for_ir(kind: KoreanObservedNodeKind) -> IRNodeKind:
    mapping = {
        KoreanObservedNodeKind.ARTICLE: IRNodeKind.SECTION,
        KoreanObservedNodeKind.PARAGRAPH: IRNodeKind.PARAGRAPH,
        KoreanObservedNodeKind.ITEM: IRNodeKind.ITEM,
        KoreanObservedNodeKind.SUBITEM: IRNodeKind.SUBPARAGRAPH,
    }
    if kind not in mapping:
        raise ValueError(f"kr.replay.unmodeled_ir_kind: {kind.value}")
    return mapping[kind]


def _is_implicit_item_container(node: KoreanObservedNode) -> bool:
    """Use the observed parser's typed marker for an unlabeled item wrapper."""

    return any(marker.tag == "implicit_paragraph_container" for marker in node.markers)


def _observed_children_to_ir(node: KoreanObservedNode) -> tuple[IRNode, ...]:
    children: list[IRNode] = []
    for child in node.children:
        if _is_implicit_item_container(child):
            children.extend(_observed_children_to_ir(child))
        else:
            children.append(_observed_to_ir(child))
    return tuple(children)


def _observed_to_ir(node: KoreanObservedNode) -> IRNode:
    return IRNode(
        kind=_observed_kind_for_ir(node.kind),
        label=_canonical_label(node.label),
        text=node.text,
        children=_observed_children_to_ir(node),
    )


def _state_to_ir(state: KoreanObservedState) -> IRNode:
    return IRNode(
        kind=IRNodeKind.BODY,
        label=state.identity.law_id if state.identity else None,
        children=tuple(_observed_to_ir(article) for article in state.articles),
    )


def _observed_to_effective_ir(node: KoreanObservedNode) -> IRNode | None:
    """Project only typed repeal tombstones out of one observed subtree."""

    if any(marker.tag == "repeal_placeholder" for marker in node.markers):
        return None
    children: list[IRNode] = []
    for child in node.children:
        if _is_implicit_item_container(child):
            for nested in child.children:
                effective_nested = _observed_to_effective_ir(nested)
                if effective_nested is not None:
                    children.append(effective_nested)
            continue
        effective_child = _observed_to_effective_ir(child)
        if effective_child is not None:
            children.append(effective_child)
    return IRNode(
        kind=_observed_kind_for_ir(node.kind),
        label=_canonical_label(node.label),
        text=node.text,
        children=tuple(children),
    )


def _state_to_effective_ir(state: KoreanObservedState) -> IRNode:
    """Project typed editorial repeal placeholders out of live state.

    The observed state retains a ``제N조 삭제 <date>`` node as source
    evidence.  A structural repeal operation removes the live article, so a
    replay comparison uses this explicit, marker-owned projection rather than
    reinterpreting the article text at the mutation boundary.
    """

    return IRNode(
        kind=IRNodeKind.BODY,
        label=state.identity.law_id if state.identity else None,
        children=tuple(
            effective
            for article in state.articles
            if (effective := _observed_to_effective_ir(article)) is not None
        ),
    )


def _observed_target(
    state: KoreanObservedState,
    target: KoreanQuotedTarget,
    *,
    allow_implicit_paragraph_projection: bool = False,
) -> tuple[tuple[tuple[str, str], ...], KoreanObservedNode] | KoreanReplayFinding:
    wanted: list[tuple[KoreanObservedNodeKind, str]] = [
        (KoreanObservedNodeKind.ARTICLE, target.article_label)
    ]
    if target.paragraph is not None:
        wanted.append((KoreanObservedNodeKind.PARAGRAPH, target.paragraph))
    if target.item is not None:
        wanted.append((KoreanObservedNodeKind.ITEM, target.item))
    if target.subitem is not None:
        wanted.append((KoreanObservedNodeKind.SUBITEM, target.subitem))
    siblings = state.articles
    path: list[tuple[str, str]] = []
    current: KoreanObservedNode | None = None
    for kind, label in wanted:
        if (
            kind is KoreanObservedNodeKind.PARAGRAPH
            and current is not None
            and current.kind is KoreanObservedNodeKind.ARTICLE
            and _canonical_label(label) == "1"
            and (
                target.item is not None
                or target.subitem is not None
                or allow_implicit_paragraph_projection
            )
        ):
            # Legalize sometimes serializes one unlabeled 항 wrapper around
            # direct 호/목 children.  The observed parser owns that
            # representation marker; when the source names the sole explicit
            # paragraph, skip only that wrapper and retain the article-owned
            # child identity.  A paragraph-only text target may project to the
            # article carrier and then be lowered to one uniquely matching
            # typed descendant; structural claims do not opt into that path.
            implicit_containers = tuple(
                node for node in siblings if _is_implicit_item_container(node)
            )
            if len(implicit_containers) == 1:
                siblings = implicit_containers[0].children
                continue
        candidates = tuple(
            node for node in siblings
            if node.kind is kind and _canonical_label(node.label) == _canonical_label(label)
        )
        if not candidates and current is not None and kind in {
            KoreanObservedNodeKind.ITEM,
            KoreanObservedNodeKind.SUBITEM,
        }:
            # A common Legalize source shape omits the sole paragraph number
            # and stores its direct items under an explicitly marked wrapper.
            # The observed parser owns that marker; this resolver only removes
            # the representation wrapper, never broadens to an arbitrary
            # sibling or invents a label.
            implicit_containers = tuple(
                node for node in siblings if _is_implicit_item_container(node)
            )
            if len(implicit_containers) == 1:
                candidates = tuple(
                    node
                    for node in implicit_containers[0].children
                    if node.kind is kind
                    and _canonical_label(node.label) == _canonical_label(label)
                )
        if len(candidates) != 1:
            return _finding(
                "kr.replay.target_resolution_cardinality",
                f"target level {kind.value}:{label} resolved to {len(candidates)} nodes",
                snippet=state.source_locator,
            )
        current = candidates[0]
        if current.identity.status is not KoreanIdentityStatus.RESOLVED:
            return _finding(
                "kr.replay.target_identity_unresolved",
                f"target level {kind.value}:{label} lacks resolved source identity",
                snippet=current.text,
            )
        path.append((_observed_kind_for_ir(kind).value, _canonical_label(current.label)))
        siblings = current.children
    if current is None:
        return _finding("kr.replay.target_missing", "target path is empty")
    return tuple(path), current


def _map_operations_to_observed_targets(
    claim: KoreanReplayClaim,
    operations: tuple[LegalOperation, ...],
    observed_targets: tuple[
        tuple[tuple[tuple[str, str], ...], KoreanObservedNode], ...
    ],
) -> tuple[LegalOperation, ...]:
    """Carry a typed target through one observed representation wrapper.

    The parser's claim address remains the source witness.  Replay may use a
    different intrinsic path only when ``_observed_target`` resolved the
    claim against the parser-owned implicit-container marker.  Duplicate
    claim addresses are left untouched rather than guessing which target an
    operation belongs to.
    """

    claim_paths = tuple(target.address().path for target in claim.targets)
    unique_mapping: dict[tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]] = {}
    for index, claim_path in enumerate(claim_paths):
        if claim_paths.count(claim_path) == 1:
            unique_mapping[claim_path] = observed_targets[index][0]
    return tuple(
        replace(
            operation,
            target=LegalAddress(path=unique_mapping[operation.target.path]),
        )
        if operation.target.path in unique_mapping
        else operation
        for operation in operations
    )


def _hash_map(node: IRNode, path: tuple[tuple[str, str], ...] = ()) -> dict[str, str]:
    rendered = "/".join(f"{kind}:{label}" for kind, label in path)
    output = {rendered: structural_subtree_hash(node)}
    for child in node.children:
        child_path = path + ((child.kind.value, child.label or ""),)
        output.update(_hash_map(child, child_path))
    return output


def _resolve_optional(root: IRNode, path: tuple[tuple[str, str], ...]) -> IRNode | None:
    """Resolve one replay path, retaining typed absence for repeal comparison."""

    try:
        return resolve_required(root, path)
    except (MissingPathError, AmbiguousLookupError):
        return None


def _repeal_placeholder_reuse_paths(
    state: KoreanObservedState,
    paths: tuple[tuple[tuple[str, str], ...], ...],
) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Return insertion destinations occupied only by typed repeal tombstones."""

    observed = _state_to_ir(state)
    effective = _state_to_effective_ir(state)
    return tuple(
        path
        for path in paths
        if _resolve_optional(observed, path) is not None
        and _resolve_optional(effective, path) is None
    )


def _iter_ir_paths(
    node: IRNode,
    path: tuple[tuple[str, str], ...] = (),
) -> tuple[tuple[tuple[tuple[str, str], ...], IRNode], ...]:
    """Return one immutable, intrinsic path for every node in an IR subtree."""

    rows: list[tuple[tuple[tuple[str, str], ...], IRNode]] = [(path, node)]
    for child in node.children:
        child_path = path + ((child.kind.value, child.label or ""),)
        rows.extend(_iter_ir_paths(child, child_path))
    return tuple(rows)


def _operation_has_text_match(node: IRNode, operation: LegalOperation) -> bool:
    """Report whether one typed text operation has any match in ``node``.

    This is a routing predicate only.  The actual replacement remains in the
    normal typed replay fold, where cardinality and transport findings are
    emitted.  Keeping this helper limited to already-lowered text operations
    prevents raw amendment prose from acquiring replay authority.
    """

    patch = operation.text_patch
    if patch is None:
        return False
    match_text = patch.selector.match_text
    if operation.witness_rule_id in {
        "kr.replay.quoted_insertion.v1",
        "kr.replay.quoted_insertion.group.v1",
    }:
        template = patch.replacement or ""
        starts_with_anchor = template.startswith(match_text)
        ends_with_anchor = template.endswith(match_text)
        if starts_with_anchor == ends_with_anchor:
            return False
        placement = "after" if starts_with_anchor else "before"
        insertion_text = (
            template[len(match_text) :]
            if starts_with_anchor
            else template[: -len(match_text)]
        )
        return _replace_quoted_insertion_text(
            node.text,
            match_text,
            insertion_text,
            placement=placement,
        ) is not None
    if patch.selector.occurrence == -1:
        if node.text.count(match_text) > 0:
            return True
        return (
            _replace_dot_variant_operation_text(
                node.text,
                match_text,
                patch.replacement or "",
                rule_id=operation.witness_rule_id,
                replace_all=True,
            )
            is not None
        )
    if node.text.count(match_text) > 0:
        return True
    if _allows_dot_variant_normalization(operation.witness_rule_id) and (
        _replace_dot_variant_text(node.text, match_text, patch.replacement or "")
        is not None
    ):
        return True
    if _allows_list_separator_normalization(operation.witness_rule_id) and (
        _replace_list_separator_variant_text(node.text, match_text, patch.replacement or "")
        is not None
    ):
        return True
    if _allows_comma_conjunction_normalization(operation.witness_rule_id) and (
        _replace_comma_conjunction_variant_text(
            node.text,
            match_text,
            patch.replacement or "",
        )
        is not None
    ):
        return True
    if _allows_form_prefix_normalization(operation.witness_rule_id) and (
        _replace_form_prefix_variant_text(
            node.text,
            match_text,
            patch.replacement or "",
        )
        is not None
    ):
        return True
    return _allows_whitespace_normalization(operation.witness_rule_id) and (
        _replace_whitespace_variant_text(node.text, match_text, patch.replacement or "")
        is not None
    )


def _lower_unique_descendant_text_targets(
    root: IRNode,
    operations: tuple[LegalOperation, ...],
) -> tuple[tuple[LegalOperation, ...], tuple[KoreanReplayFinding, ...]]:
    """Lower uniquely witnessed child text effects to their exact child path.

    Legalize's observed article/paragraph carrier keeps the parent heading in
    ``text`` and the operative prose in typed descendants.  A quoted text
    operation may therefore name a parent while its old span exists in one
    child.  When the parent has no match and exactly one descendant has a
    typed match, the operation is re-targeted to that descendant and a
    non-blocking evidence finding records the inferred scope.  Zero or
    multiple descendants are left untouched; the ordinary cardinality seam
    then emits the blocking residual instead of guessing.
    """

    lowered: list[LegalOperation] = []
    findings: list[KoreanReplayFinding] = []
    for operation in operations:
        rule_id = operation.witness_rule_id or ""
        if operation.action is not StructuralAction.TEXT_PATCH:
            lowered.append(operation)
            continue
        if not (
            rule_id.startswith("kr.replay.quoted_replacement.")
            or rule_id
            in {
                "kr.replay.quoted_deletion.v1",
                "kr.replay.quoted_insertion.v1",
                "kr.replay.quoted_insertion.group.v1",
            }
        ):
            lowered.append(operation)
            continue
        base = _resolve_optional(root, operation.target.path)
        if base is None or not base.children or _operation_has_text_match(base, operation):
            lowered.append(operation)
            continue
        candidates = tuple(
            (path, node)
            for path, node in _iter_ir_paths(base, operation.target.path)
            if path != operation.target.path and _operation_has_text_match(node, operation)
        )
        if len(candidates) == 1:
            descendant_path, _node = candidates[0]
            lowered.append(replace(operation, target=LegalAddress(path=descendant_path)))
            findings.append(
                _finding(
                    "kr.replay.text_target.descendant_unique.v1",
                    "typed text operation was lowered to one uniquely matching observed descendant",
                    snippet=str(operation.target),
                    blocking=False,
                )
            )
        else:
            lowered.append(operation)
    return tuple(lowered), tuple(findings)


def _date_iso(value: str) -> str:
    if re.fullmatch(r"[0-9]{8}", value):
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return ""


def _make_operations(
    claim: KoreanReplayClaim,
    state: KoreanObservedState,
) -> tuple[LegalOperation, ...]:
    identity = state.identity
    if identity is None:
        return ()
    source = OperationSource(
        statute_id=identity.law_id,
        title=identity.title,
        enacted=_date_iso(identity.promulgation_date),
        effective=_date_iso(identity.effective_date),
        raw_text=state.amendment_text,
    )
    operations: list[LegalOperation] = []
    group_id = f"kr-replay:{identity.law_id}:{identity.promulgation_date}"
    if isinstance(claim, KoreanArticleInsertionGroupClaim):
        for sequence, (target, insertion_text) in enumerate(
            zip(claim.targets, claim.insertion_texts, strict=True)
        ):
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{insertion_text}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.INSERT,
                    target=target.address(),
                    payload=IRNode(
                        kind=IRNodeKind.SECTION,
                        label=target.article_label,
                        text=insertion_text,
                    ),
                    source=source,
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
        return tuple(operations)
    if isinstance(claim, KoreanArticleReplacementGroupClaim):
        for sequence, (target, replacement_text) in enumerate(
            zip(claim.targets, claim.replacement_texts, strict=True)
        ):
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{replacement_text}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.REPLACE,
                    target=target.address(),
                    payload=IRNode(
                        kind=IRNodeKind.SECTION,
                        label=target.article_label,
                        text=replacement_text,
                    ),
                    source=source,
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
        return tuple(operations)
    if isinstance(claim, KoreanArticleInsertionClaim):
        digest = hashlib.sha256(
            f"{state.source_locator}\0{claim.target.address()}\0{claim.insertion_text}".encode()
        ).hexdigest()[:24]
        return (
            LegalOperation(
                op_id=f"kr-{digest}",
                sequence=0,
                action=StructuralAction.INSERT,
                target=claim.target.address(),
                payload=IRNode(
                    kind=IRNodeKind.SECTION,
                    label=claim.target.article_label,
                    text=claim.insertion_text,
                ),
                source=source,
                group_id=group_id,
                witness_rule_id=claim.rule_id,
                raw_text=claim.clause_text,
            ),
        )
    elif isinstance(claim, (KoreanArticleRepealClaim, KoreanScopedRepealClaim)):
        operations = []
        for sequence, target in enumerate(claim.targets):
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0repeal".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.REPEAL,
                    target=target.address(),
                    source=source,
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
        return tuple(operations)
    elif isinstance(claim, KoreanQuotedDeletionClaim):
        operations = []
        for sequence, target in enumerate(claim.targets):
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{claim.deleted_text}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.TEXT_PATCH,
                    target=target.address(),
                    source=source,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.DELETE,
                        selector=TextSelector(match_text=claim.deleted_text, occurrence=0),
                    ),
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
        return tuple(operations)
    elif isinstance(claim, KoreanQuotedInsertionGroupClaim):
        operations = []
        sequence = 0
        for target in claim.targets:
            for insertion in claim.insertions:
                replacement = (
                    f"{insertion.insertion_text}{insertion.anchor_text}"
                    if insertion.placement == "before"
                    else f"{insertion.anchor_text}{insertion.insertion_text}"
                )
                digest = hashlib.sha256(
                    f"{state.source_locator}\0{target.address()}\0{sequence}\0{replacement}".encode()
                ).hexdigest()[:24]
                operations.append(
                    LegalOperation(
                        op_id=f"kr-{digest}",
                        sequence=sequence,
                        action=StructuralAction.TEXT_PATCH,
                        target=target.address(),
                        source=source,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=TextSelector(match_text=insertion.anchor_text, occurrence=0),
                            replacement=replacement,
                        ),
                        group_id=group_id,
                        witness_rule_id=(
                            "kr.replay.quoted_insertion.group.v1"
                            if claim.continuation_replacements
                            else claim.rule_id
                        ),
                        raw_text=claim.clause_text,
                    )
                )
                sequence += 1
            for replacement in claim.continuation_replacements:
                digest = hashlib.sha256(
                    f"{state.source_locator}\0{target.address()}\0{sequence}\0"
                    f"{replacement.old_text}\0{replacement.new_text}".encode()
                ).hexdigest()[:24]
                operations.append(
                    LegalOperation(
                        op_id=f"kr-{digest}",
                        sequence=sequence,
                        action=StructuralAction.TEXT_PATCH,
                        target=target.address(),
                        source=source,
                        text_patch=TextPatchSpec(
                            kind=TextPatchKindEnum.REPLACE,
                            selector=TextSelector(
                                match_text=replacement.old_text,
                                occurrence=0,
                            ),
                            replacement=replacement.new_text,
                        ),
                        group_id=group_id,
                        witness_rule_id="kr.replay.quoted_replacement.mixed_continuation.v1",
                        raw_text=claim.clause_text,
                    )
                )
                sequence += 1
        return tuple(operations)
    elif isinstance(claim, KoreanQuotedInsertionClaim):
        replacement = (
            f"{claim.insertion_text}{claim.anchor_text}"
            if claim.placement == "before"
            else f"{claim.anchor_text}{claim.insertion_text}"
        )
        operations = []
        for sequence, target in enumerate(claim.targets):
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{replacement}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.TEXT_PATCH,
                    target=target.address(),
                    source=source,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=TextSelector(match_text=claim.anchor_text, occurrence=0),
                        replacement=replacement,
                    ),
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
        return tuple(operations)
    elif isinstance(claim, KoreanScopedReplacementGroupClaim):
        operations = []
        for sequence, (target, replacement_text) in enumerate(
            zip(claim.targets, claim.replacement_texts, strict=True)
        ):
            if target.subitem is not None:
                payload_kind = IRNodeKind.SUBPARAGRAPH
                payload_label = target.subitem
            elif target.item is not None:
                payload_kind = IRNodeKind.ITEM
                payload_label = target.item
            elif target.paragraph is not None:
                payload_kind = IRNodeKind.PARAGRAPH
                payload_label = target.paragraph
            else:
                raise ValueError("kr.replay.scoped_replacement.target_child_missing")
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{replacement_text}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.REPLACE,
                    target=target.address(),
                    payload=(
                        _structured_scoped_payload(replacement_text, target)
                        or IRNode(
                            kind=payload_kind,
                            label=_canonical_label(payload_label),
                            text=replacement_text,
                        )
                    ),
                    source=source,
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
        return tuple(operations)
    elif isinstance(claim, KoreanScopedReplacementClaim):
        digest = hashlib.sha256(
            f"{state.source_locator}\0{claim.target.address()}\0{claim.replacement_text}".encode()
        ).hexdigest()[:24]
        if claim.target.subitem is not None:
            payload_kind = IRNodeKind.SUBPARAGRAPH
            payload_label = claim.target.subitem
        elif claim.target.item is not None:
            payload_kind = IRNodeKind.ITEM
            payload_label = claim.target.item
        elif claim.target.paragraph is not None:
            payload_kind = IRNodeKind.PARAGRAPH
            payload_label = claim.target.paragraph
        else:
            raise ValueError("kr.replay.scoped_replacement.target_child_missing")
        return (
            LegalOperation(
                op_id=f"kr-{digest}",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=claim.target.address(),
                payload=(
                    _structured_scoped_payload(claim.replacement_text, claim.target)
                    or IRNode(
                        kind=payload_kind,
                        label=_canonical_label(payload_label),
                        text=claim.replacement_text,
                    )
                ),
                source=source,
                group_id=group_id,
                witness_rule_id=claim.rule_id,
                raw_text=claim.clause_text,
            ),
        )
    elif isinstance(claim, KoreanScopedInsertionGroupClaim):
        operations = []
        for sequence, (target, insertion_text) in enumerate(
            zip(claim.targets, claim.insertion_texts, strict=True)
        ):
            if target.subitem is not None:
                payload_kind = IRNodeKind.SUBPARAGRAPH
                payload_label = target.subitem
            elif target.item is not None:
                payload_kind = IRNodeKind.ITEM
                payload_label = target.item
            elif target.paragraph is not None:
                payload_kind = IRNodeKind.PARAGRAPH
                payload_label = target.paragraph
            else:
                raise ValueError("kr.replay.scoped_insertion.target_child_missing")
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{insertion_text}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.INSERT,
                    target=target.address(),
                    payload=(
                        _structured_scoped_payload(insertion_text, target)
                        or IRNode(
                            kind=payload_kind,
                            label=_canonical_label(payload_label),
                            text=insertion_text,
                        )
                    ),
                    source=source,
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
        return tuple(operations)
    elif isinstance(claim, KoreanScopedInsertionClaim):
        digest = hashlib.sha256(
            f"{state.source_locator}\0{claim.target.address()}\0{claim.insertion_text}".encode()
        ).hexdigest()[:24]
        if claim.target.subitem is not None:
            payload_kind = IRNodeKind.SUBPARAGRAPH
            payload_label = claim.target.subitem
        elif claim.target.item is not None:
            payload_kind = IRNodeKind.ITEM
            payload_label = claim.target.item
        elif claim.target.paragraph is not None:
            payload_kind = IRNodeKind.PARAGRAPH
            payload_label = claim.target.paragraph
        else:
            raise ValueError("kr.replay.scoped_insertion.target_child_missing")
        return (
            LegalOperation(
                op_id=f"kr-{digest}",
                sequence=0,
                action=StructuralAction.INSERT,
                target=claim.target.address(),
                payload=(
                    _structured_scoped_payload(claim.insertion_text, claim.target)
                    or IRNode(
                        kind=payload_kind,
                        label=_canonical_label(payload_label),
                        text=claim.insertion_text,
                    )
                ),
                source=source,
                group_id=group_id,
                witness_rule_id=claim.rule_id,
                raw_text=claim.clause_text,
            ),
        )
    if isinstance(claim, KoreanArticleReplacementClaim):
        digest = hashlib.sha256(
            f"{state.source_locator}\0{claim.target.address()}\0{claim.replacement_text}".encode()
        ).hexdigest()[:24]
        return (
            LegalOperation(
                op_id=f"kr-{digest}",
                sequence=0,
                action=StructuralAction.REPLACE,
                target=claim.target.address(),
                payload=IRNode(
                    kind=IRNodeKind.SECTION,
                    label=claim.target.article_label,
                    text=claim.replacement_text,
                ),
                source=source,
                group_id=group_id,
                witness_rule_id=claim.rule_id,
                raw_text=claim.clause_text,
            ),
        )
    sequence = 0
    for target in claim.targets:
        for replacement in claim.replacements:
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{sequence}\0{replacement.old_text}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.TEXT_PATCH,
                    target=target.address(),
                    source=source,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.REPLACE,
                        selector=TextSelector(
                            match_text=replacement.old_text,
                            occurrence=-1 if claim.replace_all_occurrences else 0,
                        ),
                        replacement=replacement.new_text,
                    ),
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
            sequence += 1
        for deleted_text in claim.continuation_deletions:
            digest = hashlib.sha256(
                f"{state.source_locator}\0{target.address()}\0{sequence}\0{deleted_text}".encode()
            ).hexdigest()[:24]
            operations.append(
                LegalOperation(
                    op_id=f"kr-{digest}",
                    sequence=sequence,
                    action=StructuralAction.TEXT_PATCH,
                    target=target.address(),
                    source=source,
                    text_patch=TextPatchSpec(
                        kind=TextPatchKindEnum.DELETE,
                        selector=TextSelector(match_text=deleted_text, occurrence=0),
                    ),
                    group_id=group_id,
                    witness_rule_id=claim.rule_id,
                    raw_text=claim.clause_text,
                )
            )
            sequence += 1
    if isinstance(claim, KoreanQuotedReplacementClaim) and claim.continuation_renumber is not None:
        renumber = claim.continuation_renumber
        digest = hashlib.sha256(
            f"{state.source_locator}\0{renumber.source.address()}\0"
            f"{renumber.destination.address()}\0{sequence}".encode()
        ).hexdigest()[:24]
        operations.append(
            LegalOperation(
                op_id=f"kr-{digest}",
                sequence=sequence,
                action=StructuralAction.RENUMBER,
                target=renumber.source.address(),
                destination=renumber.destination.address(),
                source=source,
                group_id=group_id,
                witness_rule_id=renumber.rule_id,
                raw_text=claim.clause_text,
            )
        )
    return tuple(operations)
