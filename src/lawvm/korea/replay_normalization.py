"""Typed transport and normalization helpers for Korean replay.

These helpers operate only on typed claims, IR payloads, and typed operations.
They may emit findings describing bounded source transport normalization, but
they never resolve raw amendment prose or grant replay authority.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, replace

from lawvm.core.ir import IRNode, LegalOperation
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.korea.replay_lowering import _resolve_optional
from lawvm.korea.replay_parser import (
    KoreanArticleInsertionClaim,
    KoreanArticleInsertionGroupClaim,
    KoreanArticleReplacementClaim,
    KoreanArticleReplacementGroupClaim,
    KoreanQuotedTarget,
    KoreanReplayClaim,
    KoreanReplayFinding,
    KoreanScopedInsertionClaim,
    KoreanScopedInsertionGroupClaim,
    KoreanScopedReplacementClaim,
    KoreanScopedReplacementGroupClaim,
    _child_body_opener_end,
    _finding,
    _has_nested_child_marker,
    _structured_article_payload,
    _structured_scoped_payload,
)
from lawvm.korea.replay_transport import (
    _article_heading_space_variant,
    _article_heading_transport_variant,
    _article_payload_transport_variant,
    _replace_dot_variant_text,
    _replace_whitespace_variant_text,
)


_HEADING_EDITORIAL_AMENDMENT_MARKER_RE = compile_classifier_regex(
    r"<개정[^>]{0,200}>",
    classifier_id="kr.replay.heading_replacement.editorial_marker.v1",
)

def _batch_target_children_unowned(
    claim: KoreanReplayClaim,
    pre_ir: IRNode,
    post_ir: IRNode,
) -> KoreanReplayFinding | None:
    """Reject flat structural payloads that would hide active descendants."""

    if isinstance(
        claim,
        (KoreanArticleReplacementClaim, KoreanArticleReplacementGroupClaim),
    ):
        paths = tuple(target.address().path for target in claim.targets)
        pairs = tuple(
            (_resolve_optional(pre_ir, path), _resolve_optional(post_ir, path))
            for path in paths
        )
        replacement_texts = (
            claim.replacement_texts
            if isinstance(claim, KoreanArticleReplacementGroupClaim)
            else (claim.replacement_text,)
        )
        findings = tuple(
            _article_replacement_structured_finding(
                claim,
                claim.targets[index],
                pre_target,
                post_target,
                replacement_texts[index],
            )
            for index, (pre_target, post_target) in enumerate(pairs)
            if (pre_target is not None and pre_target.children)
            or (post_target is not None and post_target.children)
            or _structured_article_payload(
                replacement_texts[index], claim.targets[index]
            )
            is not None
        )
        if findings:
            return next((finding for finding in findings if finding.blocking), findings[0])
    elif isinstance(
        claim,
        (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim),
    ):
        insertion_texts = (
            claim.insertion_texts
            if isinstance(claim, KoreanArticleInsertionGroupClaim)
            else (claim.insertion_text,)
        )
        findings = tuple(
            _article_insertion_structured_finding(
                claim,
                claim.targets[index],
                post_target,
                insertion_texts[index],
            )
            for index, target_ref in enumerate(claim.targets)
            if (post_target := _resolve_optional(post_ir, target_ref.address().path))
            is not None
            and (
                post_target.children
                or _structured_article_payload(
                    insertion_texts[index], claim.targets[index]
                )
                is not None
            )
        )
        if findings:
            return next((finding for finding in findings if finding.blocking), findings[0])
    elif isinstance(
        claim,
        (KoreanScopedReplacementClaim, KoreanScopedReplacementGroupClaim),
    ):
        replacement_texts = (
            claim.replacement_texts
            if isinstance(claim, KoreanScopedReplacementGroupClaim)
            else (claim.replacement_text,)
        )
        findings_list: list[KoreanReplayFinding] = []
        for index, target_ref in enumerate(claim.targets):
            pre_target = _resolve_optional(pre_ir, target_ref.address().path)
            post_target = _resolve_optional(post_ir, target_ref.address().path)
            if not (
                (pre_target is not None and pre_target.children)
                or (post_target is not None and post_target.children)
                or _structured_scoped_payload(replacement_texts[index], target_ref) is not None
            ):
                continue
            findings_list.append(
                _scoped_replacement_structured_finding(
                    claim,
                    target_ref,
                    pre_target,
                    post_target,
                    replacement_texts[index],
                )
            )
        if findings_list:
            return next((finding for finding in findings_list if finding.blocking), findings_list[0])
    elif isinstance(
        claim,
        (KoreanScopedInsertionClaim, KoreanScopedInsertionGroupClaim),
    ):
        insertion_texts = (
            claim.insertion_texts
            if isinstance(claim, KoreanScopedInsertionGroupClaim)
            else (claim.insertion_text,)
        )
        findings_list = []
        for index, target_ref in enumerate(claim.targets):
            post_target = _resolve_optional(post_ir, target_ref.address().path)
            if not (
                (post_target is not None and post_target.children)
                or _structured_scoped_payload(insertion_texts[index], target_ref) is not None
            ):
                continue
            findings_list.append(
                _scoped_insertion_structured_finding(
                    claim,
                    target_ref,
                    post_target,
                    insertion_texts[index],
                )
            )
        if findings_list:
            return next((finding for finding in findings_list if finding.blocking), findings_list[0])
    return None


def _article_replacement_structured_finding(
    claim: KoreanArticleReplacementClaim | KoreanArticleReplacementGroupClaim,
    target: KoreanQuotedTarget,
    pre_target: IRNode | None,
    post_target: IRNode | None,
    replacement_text: str,
) -> KoreanReplayFinding:
    """Classify one whole-article replacement against descendant structure."""

    structured_payload = _structured_article_payload(replacement_text, target)
    if (
        structured_payload is not None
        and post_target is not None
        and not post_target.children
    ):
        return _finding(
            "kr.replay.article_replacement.structured_children_unowned",
            "typed paragraph-bearing article replacement has no observed paragraph descendants",
            snippet=claim.clause_text,
        )
    if (
        structured_payload is not None
        and post_target is not None
        and post_target.children
        and _typed_node_shape(structured_payload)
        == _typed_node_shape(post_target)
    ):
        return _finding(
            "kr.replay.article_replacement.structured_body_typed.v1",
            "whole-article replacement body was parsed into typed paragraph descendants",
            snippet=claim.clause_text,
            blocking=False,
        )
    if (
        pre_target is not None
        and pre_target.children
        and (post_target is None or not post_target.children)
        and not _has_nested_child_marker(replacement_text)
    ):
        return _finding(
            "kr.replay.article_replacement.flat_replaces_structured.v1",
            "explicit whole-article replacement carries one flat body and removes prior typed descendants",
            snippet=claim.clause_text,
            blocking=False,
        )
    return _finding(
        "kr.replay.article_replacement.structured_children_unowned",
        "flat whole-article replacement cannot authorize an article with structured descendants",
        snippet=claim.clause_text,
    )


def _article_insertion_structured_finding(
    claim: KoreanArticleInsertionClaim | KoreanArticleInsertionGroupClaim,
    target: KoreanQuotedTarget,
    post_target: IRNode | None,
    insertion_text: str,
) -> KoreanReplayFinding:
    """Classify one whole-article insertion against descendant structure."""

    structured_payload = _structured_article_payload(insertion_text, target)
    if (
        structured_payload is not None
        and post_target is not None
        and post_target.children
        and _typed_node_shape(structured_payload)
        == _typed_node_shape(post_target)
    ):
        return _finding(
            "kr.replay.article_insertion.structured_body_typed.v1",
            "whole-article insertion body was parsed into typed paragraph descendants",
            snippet=claim.clause_text,
            blocking=False,
        )
    if structured_payload is not None:
        return _finding(
            "kr.replay.article_insertion.structured_children_unowned",
            "typed paragraph-bearing article insertion does not match observed paragraph descendants",
            snippet=claim.clause_text,
        )
    if post_target is not None and post_target.children:
        return _finding(
            "kr.replay.article_insertion.structured_children_unowned",
            "flat whole-article insertion cannot authorize an article with structured descendants",
            snippet=claim.clause_text,
        )
    return _finding(
        "kr.replay.article_insertion.structured_children_unowned",
        "whole-article insertion target structure is not owned by the flat payload",
        snippet=claim.clause_text,
    )


def _scoped_replacement_structured_finding(
    claim: KoreanScopedReplacementClaim | KoreanScopedReplacementGroupClaim,
    target: KoreanQuotedTarget,
    pre_target: IRNode | None,
    post_target: IRNode | None,
    replacement_text: str,
) -> KoreanReplayFinding:
    """Classify one scoped replacement against owned child descendants."""

    structured_payload = _structured_scoped_payload(replacement_text, target)
    opener_end = _child_body_opener_end(replacement_text, target)
    has_nested_descendant_marker = _has_nested_child_marker(
        replacement_text[opener_end:] if opener_end is not None else replacement_text
    )
    if (
        structured_payload is not None
        and post_target is not None
        and post_target.children
        and _typed_node_shape(structured_payload) == _typed_node_shape(post_target)
    ):
        return _finding(
            "kr.replay.scoped_replacement.structured_body_typed.v1",
            "scoped replacement body was parsed into typed child descendants",
            snippet=claim.clause_text,
            blocking=False,
        )
    if structured_payload is not None and post_target is not None and not post_target.children:
        return _finding(
            "kr.replay.scoped_replacement.structured_children_unowned",
            "typed scoped replacement has no observed child descendants",
            snippet=claim.clause_text,
        )
    if (
        pre_target is not None
        and pre_target.children
        and (post_target is None or not post_target.children)
        and not has_nested_descendant_marker
    ):
        return _finding(
            "kr.replay.scoped_replacement.flat_replaces_structured.v1",
            "explicit scoped replacement carries one flat body and removes prior typed descendants",
            snippet=claim.clause_text,
            blocking=False,
        )
    return _finding(
        "kr.replay.scoped_replacement.structured_children_unowned",
        "scoped replacement cannot authorize a child with unmatched structured descendants",
        snippet=claim.clause_text,
    )


def _scoped_insertion_structured_finding(
    claim: KoreanScopedInsertionClaim | KoreanScopedInsertionGroupClaim,
    target: KoreanQuotedTarget,
    post_target: IRNode | None,
    insertion_text: str,
) -> KoreanReplayFinding:
    """Classify one scoped insertion against owned child descendants."""

    structured_payload = _structured_scoped_payload(insertion_text, target)
    if (
        structured_payload is not None
        and post_target is not None
        and post_target.children
        and _typed_node_shape(structured_payload) == _typed_node_shape(post_target)
    ):
        return _finding(
            "kr.replay.scoped_insertion.structured_body_typed.v1",
            "scoped insertion body was parsed into typed child descendants",
            snippet=claim.clause_text,
            blocking=False,
        )
    if structured_payload is not None:
        return _finding(
            "kr.replay.scoped_insertion.structured_children_unowned",
            "typed scoped insertion does not match observed child descendants",
            snippet=claim.clause_text,
        )
    if post_target is not None and post_target.children:
        return _finding(
            "kr.replay.scoped_insertion.structured_children_unowned",
            "scoped insertion cannot authorize a child with unmatched structured descendants",
            snippet=claim.clause_text,
        )
    return _finding(
        "kr.replay.scoped_insertion.structured_children_unowned",
        "scoped insertion payload is not a typed child structure",
        snippet=claim.clause_text,
    )
def _typed_node_shape(node: IRNode) -> tuple[object, str | None, tuple[object, ...]]:
    """Return a recursive kind/label shape for one already-typed subtree."""

    return (
        node.kind,
        node.label,
        tuple(_typed_node_shape(child) for child in node.children),
    )


def _normalize_structured_node_transport(
    payload: IRNode,
    observed: IRNode,
    *,
    namespace: str,
) -> tuple[IRNode, tuple[str, ...]] | None:
    """Normalize one corresponding typed node and all owned descendants."""

    if (payload.kind, payload.label) != (observed.kind, observed.label):
        return None
    normalized_text = payload.text
    rule_ids: list[str] = []
    if payload.text != observed.text:
        dot_variant = (
            _replace_dot_variant_text(payload.text, payload.text, observed.text)
            if {"·", "ㆍ"} & set(payload.text)
            else None
        )
        if dot_variant is not None and dot_variant[0] == observed.text:
            normalized_text = observed.text
            rule_ids.append(
                f"kr.replay.article_{namespace}.structured_dot_transport.v1"
            )
        else:
            whitespace_variant = _replace_whitespace_variant_text(
                payload.text,
                payload.text,
                observed.text,
            )
            if whitespace_variant is not None and whitespace_variant[0] == observed.text:
                normalized_text = observed.text
                rule_ids.append(
                    f"kr.replay.article_{namespace}.structured_whitespace_transport.v1"
                )
            else:
                return None
    if len(payload.children) != len(observed.children):
        return None
    normalized_children: list[IRNode] = []
    for child, observed_child in zip(payload.children, observed.children, strict=True):
        normalized = _normalize_structured_node_transport(
            child,
            observed_child,
            namespace=namespace,
        )
        if normalized is None:
            return None
        normalized_child, child_rules = normalized
        normalized_children.append(normalized_child)
        rule_ids.extend(child_rules)
    return replace(payload, text=normalized_text, children=tuple(normalized_children)), tuple(
        rule_ids
    )


def _normalize_structured_article_transport(
    payload: IRNode,
    post_target: IRNode,
    *,
    namespace: str = "replacement",
) -> tuple[IRNode, tuple[str, ...]] | None:
    """Normalize typed paragraph/item text against one exact article.

    The paragraph and item parser owns every descendant identity.  This helper
    admits only middle-dot or whitespace transport variants inside those exact
    corresponding nodes; it never searches for a target or invents a child.
    """

    if (payload.kind, payload.label) != (post_target.kind, post_target.label):
        return None
    if len(payload.children) != len(post_target.children):
        return None
    normalized_children: list[IRNode] = []
    rule_ids: list[str] = []
    for child, observed in zip(payload.children, post_target.children, strict=True):
        normalized = _normalize_structured_node_transport(
            child,
            observed,
            namespace=namespace,
        )
        if normalized is None:
            return None
        normalized_child, child_rules = normalized
        normalized_children.append(normalized_child)
        rule_ids.extend(child_rules)
    return replace(payload, children=tuple(normalized_children)), tuple(rule_ids)


def _normalize_article_replacement_operations(
    claim: KoreanReplayClaim,
    post_ir: IRNode,
    operations: tuple[LegalOperation, ...],
) -> tuple[tuple[LegalOperation, ...], tuple[KoreanReplayFinding, ...]]:
    """Apply only the witnessed article-heading transport variant to payloads."""

    if not isinstance(claim, (KoreanArticleReplacementClaim, KoreanArticleReplacementGroupClaim)):
        return operations, ()
    lowered: list[LegalOperation] = []
    findings: list[KoreanReplayFinding] = []
    for target, operation in zip(claim.targets, operations, strict=True):
        payload = operation.payload
        post_target = _resolve_optional(post_ir, operation.target.path)
        if payload is None or post_target is None:
            lowered.append(operation)
            continue
        structured_payload = _structured_article_payload(payload.text, target)
        if not post_target.children:
            full_transport = _article_payload_transport_variant(
                payload.text,
                post_target.text,
            )
            if full_transport is not None:
                candidate, transport_kind = full_transport
                lowered.append(replace(operation, payload=replace(payload, text=candidate)))
                findings.append(
                    _finding(
                        "kr.replay.article_replacement.full_text_dot_transport.v1"
                        if transport_kind == "dot"
                        else "kr.replay.article_replacement.full_text_whitespace_transport.v1",
                        "flat whole-article payload matched the observed article after a bounded full-text transport normalization",
                        snippet=payload.text,
                        blocking=False,
                    )
                )
                if (
                    transport_kind == "whitespace"
                    and _article_heading_space_variant(
                        payload.text,
                        target,
                        post_target.text,
                    )
                    is not None
                ):
                    findings.append(
                        _finding(
                            "kr.replay.article_replacement.heading_space_transport.v1",
                            "flat whole-article payload matched the observed article-heading transport variant",
                            snippet=payload.text,
                            blocking=False,
                        )
                    )
                continue
        if (
            structured_payload is not None
            and post_target.children
            and _typed_node_shape(structured_payload)
            == _typed_node_shape(post_target)
        ):
            structured_transport = _normalize_structured_article_transport(
                structured_payload,
                post_target,
            )
            if structured_transport is None:
                lowered.append(operation)
                continue
            structured_payload, transport_rules = structured_transport
            for rule_id in transport_rules:
                findings.append(
                    _finding(
                        rule_id,
                        "typed paragraph text matched the observed article after a bounded transport normalization",
                        snippet=payload.text,
                        blocking=False,
                    )
                )
            heading_transport = _article_heading_transport_variant(
                structured_payload.text,
                target,
                post_target.text,
            )
            if heading_transport is not None:
                candidate, heading_rules = heading_transport
                structured_payload = replace(structured_payload, text=candidate)
                for heading_rule in heading_rules:
                    rule_id = (
                        "kr.replay.article_replacement.heading_space_transport.v1"
                        if heading_rule == "heading_space"
                        else "kr.replay.article_replacement.heading_whitespace_transport.v1"
                        if heading_rule == "heading_whitespace"
                        else "kr.replay.article_replacement.structured_heading_dot_transport.v1"
                    )
                    findings.append(
                        _finding(
                            rule_id,
                            "structured whole-article payload matched the observed article-heading transport variant",
                            snippet=payload.text,
                            blocking=False,
                        )
                    )
            lowered.append(replace(operation, payload=structured_payload))
            continue
        heading_transport = _article_heading_transport_variant(
            payload.text,
            target,
            post_target.text,
        )
        if heading_transport is None:
            lowered.append(operation)
            continue
        candidate, heading_rules = heading_transport
        lowered.append(replace(operation, payload=replace(payload, text=candidate)))
        for heading_rule in heading_rules:
            rule_id = (
                "kr.replay.article_replacement.heading_space_transport.v1"
                if heading_rule == "heading_space"
                else "kr.replay.article_replacement.structured_heading_dot_transport.v1"
            )
            findings.append(
                _finding(
                    rule_id,
                    "flat whole-article payload matched the observed article-heading transport variant",
                    snippet=payload.text,
                    blocking=False,
                )
            )
    return tuple(lowered), tuple(findings)


def _normalize_article_insertion_operations(
    claim: KoreanReplayClaim,
    post_ir: IRNode,
    operations: tuple[LegalOperation, ...],
) -> tuple[tuple[LegalOperation, ...], tuple[KoreanReplayFinding, ...]]:
    """Lower paragraph-only article insertion payloads through typed IR nodes."""

    if not isinstance(claim, (KoreanArticleInsertionClaim, KoreanArticleInsertionGroupClaim)):
        return operations, ()
    lowered: list[LegalOperation] = []
    findings: list[KoreanReplayFinding] = []
    for target, operation in zip(claim.targets, operations, strict=True):
        payload = operation.payload
        post_target = _resolve_optional(post_ir, operation.target.path)
        if payload is None or post_target is None:
            lowered.append(operation)
            continue
        structured_payload = _structured_article_payload(payload.text, target)
        if not post_target.children:
            full_transport = _article_payload_transport_variant(
                payload.text,
                post_target.text,
            )
            if full_transport is not None:
                candidate, transport_kind = full_transport
                lowered.append(replace(operation, payload=replace(payload, text=candidate)))
                findings.append(
                    _finding(
                        "kr.replay.article_insertion.full_text_dot_transport.v1"
                        if transport_kind == "dot"
                        else "kr.replay.article_insertion.full_text_whitespace_transport.v1",
                        "flat whole-article insertion matched the observed article after a bounded full-text transport normalization",
                        snippet=payload.text,
                        blocking=False,
                    )
                )
                if (
                    transport_kind == "whitespace"
                    and _article_heading_space_variant(
                        payload.text,
                        target,
                        post_target.text,
                    )
                    is not None
                ):
                    findings.append(
                        _finding(
                            "kr.replay.article_insertion.heading_space_transport.v1",
                            "flat whole-article insertion matched the observed article-heading transport variant",
                            snippet=payload.text,
                            blocking=False,
                        )
                    )
                continue
        if structured_payload is None or not post_target.children:
            lowered.append(operation)
            continue
        if _typed_node_shape(structured_payload) != _typed_node_shape(post_target):
            lowered.append(operation)
            continue
        structured_transport = _normalize_structured_article_transport(
            structured_payload,
            post_target,
            namespace="insertion",
        )
        if structured_transport is None:
            lowered.append(operation)
            continue
        structured_payload, transport_rules = structured_transport
        for rule_id in transport_rules:
            findings.append(
                _finding(
                    rule_id.replace(
                        "article_replacement", "article_insertion"
                    ),
                    "typed inserted paragraph text matched the observed article after a bounded transport normalization",
                    snippet=payload.text,
                    blocking=False,
                )
            )
        heading_transport = _article_heading_transport_variant(
            structured_payload.text,
            target,
            post_target.text,
        )
        if heading_transport is not None:
            candidate, heading_rules = heading_transport
            structured_payload = replace(structured_payload, text=candidate)
            for heading_rule in heading_rules:
                rule_id = (
                    "kr.replay.article_insertion.heading_space_transport.v1"
                    if heading_rule == "heading_space"
                    else "kr.replay.article_insertion.heading_whitespace_transport.v1"
                    if heading_rule == "heading_whitespace"
                    else "kr.replay.article_insertion.structured_heading_dot_transport.v1"
                )
                findings.append(
                    _finding(
                        rule_id,
                        "structured whole-article insertion matched the observed article-heading transport variant",
                        snippet=payload.text,
                        blocking=False,
                    )
                )
        lowered.append(replace(operation, payload=structured_payload))
    return tuple(lowered), tuple(findings)


def _normalize_scoped_operations(
    claim: KoreanReplayClaim,
    post_ir: IRNode,
    operations: tuple[LegalOperation, ...],
) -> tuple[tuple[LegalOperation, ...], tuple[KoreanReplayFinding, ...]]:
    """Normalize typed scoped child payloads against exact observed nodes."""

    if not isinstance(
        claim,
        (
            KoreanScopedReplacementClaim,
            KoreanScopedReplacementGroupClaim,
            KoreanScopedInsertionClaim,
            KoreanScopedInsertionGroupClaim,
        ),
    ):
        return operations, ()
    namespace = (
        "replacement"
        if isinstance(claim, (KoreanScopedReplacementClaim, KoreanScopedReplacementGroupClaim))
        else "insertion"
    )
    lowered: list[LegalOperation] = []
    findings: list[KoreanReplayFinding] = []
    for target, operation in zip(claim.targets, operations, strict=True):
        payload = operation.payload
        observed = _resolve_optional(post_ir, operation.target.path)
        if payload is None or observed is None:
            lowered.append(operation)
            continue
        # ``_make_operations`` has already parsed the source body into a
        # typed payload.  Re-scanning raw amendment prose here would violate
        # the representation firewall.  The same typed normalizer handles
        # both structured descendants and leaf-item transport variants.
        if (payload.children or observed.children) and (
            _typed_node_shape(payload) != _typed_node_shape(observed)
        ):
            lowered.append(operation)
            continue
        normalized = _normalize_structured_node_transport(
            payload,
            observed,
            namespace=f"scoped_{namespace}",
        )
        if normalized is None:
            lowered.append(operation)
            continue
        normalized_payload, rule_ids = normalized
        for rule_id in rule_ids:
            findings.append(
                _finding(
                    rule_id,
                    "typed scoped child text matched the observed node after a bounded transport normalization",
                    snippet=payload.text,
                    blocking=False,
                )
            )
        if normalized_payload != payload:
            lowered.append(replace(operation, payload=normalized_payload))
        else:
            lowered.append(operation)
    return tuple(lowered), tuple(findings)


def _continuation_deletion_text(
    text: str,
    deleted_text: str,
) -> tuple[str, bool]:
    """Delete one typed span and preserve a single adjacent list separator.

    Korean enumerations commonly use ``ㆍ`` between names.  When a quoted
    continuation deletes a middle name, the source-faithful post text retains
    one separator rather than the doubled ``ㆍㆍ`` produced by deleting only
    the quoted lexeme.  The cleanup is deliberately narrow: it requires one
    exact deletion and both immediate neighbours to be the same list
    separator.  All other punctuation and whitespace remain untouched.
    """

    start = text.find(deleted_text)
    if start < 0 or text.count(deleted_text) != 1:
        raise ValueError("kr.replay.continuation_deletion.text_cardinality")
    end = start + len(deleted_text)
    new_text = text[:start] + text[end:]
    if (
        start > 0
        and end < len(text)
        and text[start - 1] == "ㆍ"
        and text[end] == "ㆍ"
    ):
        return text[:start] + text[end + 1 :], True
    return new_text, False


_KOREAN_BOUNDARY_PARTICLE_PREFIXES = (
    "으로부터",
    "에서부터",
    "에게서",
    "한테서",
    "으로서",
    "으로써",
    "에까지",
    "까지",
    "부터",
    "에서",
    "에게",
    "한테",
    "으로",
    "로서",
    "로써",
    "처럼",
    "보다",
    "마다",
    "만큼",
    "대로",
    "로",
    "와",
    "과",
    "의",
    "에",
    "을",
    "를",
    "이",
    "가",
    "은",
    "는",
    "도",
    "만",
)
_SURFACE_TRANSPORT_BOUNDARY_CHARS = frozenset({"·", "ㆍ"})


def _surface_edge_char_is_word(character: str) -> bool:
    """Treat middle-dot list transport as punctuation, not a word edge."""

    return (
        unicodedata.category(character) in {"Lu", "Ll", "Lt", "Lm", "Lo", "Nd", "Nl"}
        and character not in _SURFACE_TRANSPORT_BOUNDARY_CHARS
    )


def _surface_left_edge_is_joined(text: str, start: int) -> bool:
    """Keep Korean postposed source text from becoming a false miss."""

    if start <= 0 or not _surface_edge_char_is_word(text[start - 1]):
        return False
    previous = text[start - 1]
    return not ("가" <= previous <= "힣")


def _surface_right_edge_is_joined(text: str, end: int) -> bool:
    """Return whether a candidate's right edge is a lexical continuation."""

    if end >= len(text) or not _surface_edge_char_is_word(text[end]):
        return False
    suffix = text[end:]
    if text[end] >= "가" and text[end] <= "힣":
        return not any(suffix.startswith(prefix) for prefix in _KOREAN_BOUNDARY_PARTICLE_PREFIXES)
    return True


def _surface_occurrence_spans(text: str, needle: str) -> tuple[tuple[int, int], ...]:
    """Resolve exact quoted spans with conservative token boundaries.

    Korean amendment quotes commonly name a standalone term that is also a
    prefix of a longer legal word (``특허청`` versus ``특허청장``).  Plain
    substring counting would make that typed operation ambiguous.  A span is
    eligible only when an alphanumeric quote edge is not joined to another
    alphanumeric source character; punctuation and whitespace remain part of
    the source witness and are not normalized here.
    """

    if not needle:
        return ()
    spans: list[tuple[int, int]] = []
    cursor = 0
    first_is_alnum = _surface_edge_char_is_word(needle[0])
    last_is_alnum = _surface_edge_char_is_word(needle[-1])
    while True:
        start = text.find(needle, cursor)
        if start < 0:
            break
        end = start + len(needle)
        left_joined = first_is_alnum and _surface_left_edge_is_joined(text, start)
        right_joined = last_is_alnum and _surface_right_edge_is_joined(text, end)
        if not left_joined and not right_joined:
            spans.append((start, end))
        cursor = start + max(len(needle), 1)
    return tuple(spans)


def _surface_occurrence_count(text: str, needle: str) -> int:
    """Count a typed span, disambiguating only multiple raw candidates.

    A unique raw source hit retains the incumbent transport semantics.  The
    boundary rule is needed when a short quoted term has both a standalone
    occurrence and a lexical-prefix occurrence; applying it to every unique
    hit would turn benign source transport into a new replay residual.
    """

    raw_count = text.count(needle)
    if raw_count <= 1 or not any("가" <= char <= "힣" for char in needle):
        return raw_count
    return len(_surface_occurrence_spans(text, needle))


def _replace_surface_occurrences(
    text: str,
    old_text: str,
    new_text: str,
    *,
    replace_all: bool,
) -> str:
    """Replace one or all boundary-resolved typed spans."""

    raw_count = text.count(old_text)
    if replace_all or raw_count <= 1 or not any("가" <= char <= "힣" for char in old_text):
        if raw_count < 1:
            raise ValueError("kr.replay.surface_occurrence_cardinality")
        return text.replace(old_text, new_text) if replace_all else text.replace(old_text, new_text, 1)
    spans = _surface_occurrence_spans(text, old_text)
    if not spans or (not replace_all and len(spans) != 1):
        raise ValueError("kr.replay.surface_occurrence_cardinality")
    selected = spans if replace_all else spans[:1]
    output = text
    for start, end in reversed(selected):
        output = output[:start] + new_text + output[end:]
    return output


@dataclass(frozen=True, slots=True)
class _HeadingFacetReplacement:
    """Typed result for one bounded title-facet replacement."""

    text: str
    dot_variant: bool = False
    whitespace_variant: bool = False


def _replace_heading_facet_text(
    text: str,
    old_text: str,
    new_text: str,
) -> _HeadingFacetReplacement | None:
    """Replace one typed title span, never a body occurrence.

    The observed article carrier begins with ``제N조(...)`` and may repeat a
    title word in the article body.  A ``제목`` claim owns only the first
    parenthesized heading facet.  The boundary is structural and bounded; if
    it cannot resolve to exactly one old span, the claim remains a typed
    cardinality residual.
    """

    heading_end = text.find(")")
    if heading_end < 0:
        return None
    heading = text[: heading_end + 1]
    if heading.count(old_text) == 1:
        start = heading.index(old_text)
        return _HeadingFacetReplacement(
            text=text[:start] + new_text + text[start + len(old_text) :]
        )
    variant = _replace_dot_variant_text(heading, old_text, new_text)
    if variant is not None:
        replacement, _ = variant
        return _HeadingFacetReplacement(
            text=replacement + text[heading_end + 1 :],
            dot_variant=True,
        )
    whitespace_variant = _replace_whitespace_variant_text(heading, old_text, new_text)
    if whitespace_variant is None:
        return None
    replacement, _ = whitespace_variant
    return _HeadingFacetReplacement(
        text=replacement + text[heading_end + 1 :],
        whitespace_variant=True,
    )


def _heading_facet_text(text: str) -> str | None:
    """Return the complete article heading carrier, excluding its body."""

    heading_end = text.find(")")
    return text[: heading_end + 1] if heading_end >= 0 else None


def _heading_facet_projection_text(text: str) -> str | None:
    """Return the owned heading facet with one known editorial marker projected out.

    Legalize's consolidated carrier can place a bounded ``<개정 ...>`` note
    inside the parenthesized heading.  The note is an observed editorial
    projection, not part of the typed ``제목`` replacement span.  Removing
    only this explicitly-shaped marker is therefore an account-time
    presentation projection; it never changes replay state or target
    resolution.
    """

    heading = _heading_facet_text(text)
    return (
        _HEADING_EDITORIAL_AMENDMENT_MARKER_RE.sub("", heading)
        if heading is not None
        else None
    )


def _heading_facet_has_editorial_marker(text: str) -> bool:
    """Report whether the bounded editorial heading marker is present."""

    heading = _heading_facet_text(text)
    return heading is not None and _HEADING_EDITORIAL_AMENDMENT_MARKER_RE.search(heading) is not None
