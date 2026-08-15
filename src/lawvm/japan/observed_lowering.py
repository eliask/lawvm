"""Observed Japanese Law XML to the portable IR.

The first Japanese lowering is deliberately an observation lane.  It preserves
the source tag/path on every emitted node, keeps unknown tags in the tree, and
reports them as blocking residuals.  Nothing in this module creates a legal
operation or grants replay authority; it only makes the acquired source
inspectable at the core IR waist.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.core.stage_result import (
    AuthoritySurface,
    CoverageCertificate,
    EvidenceBundle,
    Residual,
    StageResult,
)
from lawvm.japan.amendment_ast import _parse_japanese_number
from lawvm.japan.law_xml import JPLawDocument, JPXmlNode


class JapanObservedLoweringError(ValueError):
    """Observed XML could not be lowered without dropping source structure."""

    def __init__(self, *, source_locator: str, reason: str, source_excerpt: str) -> None:
        self.source_locator = source_locator
        self.reason = reason
        self.source_excerpt = source_excerpt[:400]
        super().__init__(
            "JAPAN_OBSERVED_LOWERING_UNRESOLVED: "
            f"{reason}; source={source_locator}; excerpt={self.source_excerpt!r}"
        )


@dataclass(frozen=True, slots=True)
class _LoweringAccount:
    total: int = 0
    owned: int = 0
    residual: int = 0


# This mapping is jurisdiction-local.  In particular, Japanese ``Article``
# has no dedicated portable IR kind yet, so it is represented as a section
# while retaining ``jp_source_role=article`` and the original tag in attrs.
_ROLE_TO_KIND: dict[str, IRNodeKind] = {
    "law_num": IRNodeKind.NUM,
    "law_title": IRNodeKind.HEADING,
    "enact_statement": IRNodeKind.PREAMBLE,
    "toc": IRNodeKind.HCONTAINER,
    "preamble": IRNodeKind.PREAMBLE,
    "main_provision": IRNodeKind.HCONTAINER,
    "supplementary_provision": IRNodeKind.APPENDIX,
    "part": IRNodeKind.PART,
    "chapter": IRNodeKind.CHAPTER,
    "section": IRNodeKind.SECTION,
    "subsection": IRNodeKind.SUBSECTION,
    "article": IRNodeKind.SECTION,
    "paragraph": IRNodeKind.SUBSECTION,
    "item": IRNodeKind.ITEM,
    "subitem": IRNodeKind.SUBPARAGRAPH,
    "sentence": IRNodeKind.SENTENCE,
    "article_title": IRNodeKind.HEADING,
    "article_caption": IRNodeKind.HEADING,
    "paragraph_num": IRNodeKind.NUM,
    "paragraph_sentence": IRNodeKind.CONTENT,
    "item_title": IRNodeKind.HEADING,
    "item_sentence": IRNodeKind.CONTENT,
    "table": IRNodeKind.TABLE,
    "table_row": IRNodeKind.ROW,
    "table_header_row": IRNodeKind.ROW,
    "table_column": IRNodeKind.CELL,
    "table_header_column": IRNodeKind.HEADER_CELL,
    "figure": IRNodeKind.APPENDIX,
    "figure_struct": IRNodeKind.HCONTAINER,
    "appendix": IRNodeKind.APPENDIX,
    "appendix_table": IRNodeKind.TABLE,
    "appendix_note": IRNodeKind.APPENDIX,
    "appendix_style": IRNodeKind.APPENDIX,
    "appendix_figure": IRNodeKind.APPENDIX,
    "appendix_format": IRNodeKind.APPENDIX,
    "supplementary_provision_label": IRNodeKind.HEADING,
    "supplementary_provision_title": IRNodeKind.HEADING,
    "amend_provision": IRNodeKind.APPENDIX,
    "amend_provision_sentence": IRNodeKind.CONTENT,
    "new_provision": IRNodeKind.APPENDIX,
    "ruby": IRNodeKind.CONTENT,
    "ruby_text": IRNodeKind.CONTENT,
    "list": IRNodeKind.HCONTAINER,
    "list_sentence": IRNodeKind.CONTENT,
    "subitem_title": IRNodeKind.HEADING,
    "subitem_sentence": IRNodeKind.CONTENT,
    "article_range": IRNodeKind.HCONTAINER,
    "section_title": IRNodeKind.HEADING,
    "chapter_title": IRNodeKind.HEADING,
    "subsection_title": IRNodeKind.HEADING,
    "toc_section": IRNodeKind.HCONTAINER,
    "toc_chapter": IRNodeKind.HCONTAINER,
    "toc_subsection": IRNodeKind.HCONTAINER,
    "paragraph_caption": IRNodeKind.HEADING,
    "part_title": IRNodeKind.HEADING,
    "toc_division": IRNodeKind.HCONTAINER,
    "division_title": IRNodeKind.HEADING,
    "division": IRNodeKind.HCONTAINER,
    "sublist": IRNodeKind.HCONTAINER,
    "sublist_sentence": IRNodeKind.CONTENT,
    "toc_part": IRNodeKind.HCONTAINER,
    "related_article_num": IRNodeKind.NUM,
    "subordinate_text": IRNodeKind.CONTENT,
    "formula": IRNodeKind.CONTENT,
    "formula_number": IRNodeKind.NUM,
    "class": IRNodeKind.HCONTAINER,
    "class_sentence": IRNodeKind.CONTENT,
    "class_title": IRNodeKind.HEADING,
    "line": IRNodeKind.CONTENT,
    "appendix_table_title": IRNodeKind.HEADING,
    "remarks": IRNodeKind.APPENDIX,
    "remarks_label": IRNodeKind.HEADING,
    "format_struct": IRNodeKind.HCONTAINER,
    "format": IRNodeKind.CONTENT,
    "appendix_format_title": IRNodeKind.HEADING,
    "toc_label": IRNodeKind.HEADING,
    "style_struct": IRNodeKind.HCONTAINER,
    "style": IRNodeKind.CONTENT,
    "style_struct_title": IRNodeKind.HEADING,
    "appendix_style_title": IRNodeKind.HEADING,
    "supplementary_appendix_table": IRNodeKind.TABLE,
    "supplementary_appendix_table_title": IRNodeKind.HEADING,
    "toc_supplementary_provision": IRNodeKind.HCONTAINER,
    "figure_struct_title": IRNodeKind.HEADING,
    "superscript": IRNodeKind.CONTENT,
    "appendix_note_title": IRNodeKind.HEADING,
    "note_struct": IRNodeKind.APPENDIX,
    "note": IRNodeKind.CONTENT,
    "format_struct_title": IRNodeKind.HEADING,
    "appendix_figure_title": IRNodeKind.HEADING,
    "note_struct_title": IRNodeKind.HEADING,
    "quote_struct": IRNodeKind.HCONTAINER,
    "table_struct_title": IRNodeKind.HEADING,
    "supplementary_note": IRNodeKind.APPENDIX,
    "supplementary_appendix": IRNodeKind.APPENDIX,
    "supplementary_appendix_style": IRNodeKind.APPENDIX,
    "supplementary_appendix_style_title": IRNodeKind.HEADING,
    "toc_appendix_table_label": IRNodeKind.HEADING,
    "toc_article": IRNodeKind.HCONTAINER,
    "toc_preamble_label": IRNodeKind.HEADING,
}

_TEXT_ROLES = frozenset(
    {
        "law_num",
        "law_title",
        "enact_statement",
        "preamble",
        "sentence",
        "article_title",
        "article_caption",
        "paragraph_num",
        "paragraph_sentence",
        "item_title",
        "item_sentence",
        "supplementary_provision_label",
        "supplementary_provision_title",
        "amend_provision_sentence",
        "ruby",
        "ruby_text",
        "list_sentence",
        "subitem_sentence",
        "paragraph_caption",
        "related_article_num",
        "subordinate_text",
        "formula",
        "formula_number",
        "class_title",
        "class_sentence",
        "line",
        "format",
        "style",
        "style_struct_title",
        "sublist_sentence",
        "note",
        "superscript",
        "supplementary_appendix_style_title",
        "toc_appendix_table_label",
        "toc_preamble_label",
    }
)

_APPENDIX_LABEL_RE = re.compile(
    r"(?:別表|附表|別図|別紙)\s*(?:第\s*)?"
    r"(?P<number>[0-9０-９一二三四五六七八九十百千万億]+)"
)


def lower_japanese_law_document(
    document: JPLawDocument,
) -> StageResult[IRStatute]:
    """Lower one parsed e-Gov revision into an observed :class:`IRStatute`.

    Unknown source tags remain visible as ``hcontainer`` nodes and become
    blocking ``Residual`` records.  The result is therefore useful for census
    and parser development while ``authority.is_neutral`` remains true.
    """
    law_bodies = tuple(
        child for child in document.root.children if child.role == "law_body"
    )
    law_body = law_bodies[0] if law_bodies else None
    if law_body is None:
        raise JapanObservedLoweringError(
            source_locator=document.source_locator,
            reason="parsed document has no direct LawBody node",
            source_excerpt=document.root.surface_text,
        )

    # The LawBody container is represented by the emitted BODY node but is
    # still counted as an owned source node.  The document root is added to the
    # certificate below after all LawBody descendants have been visited.
    account = _LoweringAccount(total=1, owned=1)
    residuals: list[Residual] = []
    if len(law_bodies) > 1:
        residuals.append(
            Residual(
                kind="japan_xml_law_body_multiple",
                reason=(
                    "Law root contains multiple LawBody containers; observed "
                    "lowering keeps the first and refuses to choose a competing "
                    "legal-state container"
                ),
                scope=document.law_id,
                source_unit_id=document.source_locator,
                text=" ".join(node.surface_text for node in law_bodies[1:])[:400],
                blocking=True,
            )
        )

    def lower(node: JPXmlNode) -> IRNode:
        nonlocal account
        account = _LoweringAccount(
            total=account.total + 1,
            owned=account.owned + (0 if node.role == "unknown" else 1),
            residual=account.residual + (1 if node.role == "unknown" else 0),
        )
        if node.role == "unknown":
            residuals.append(
                Residual(
                    kind="japan_xml_unknown_source_tag",
                    reason=(
                        "Japanese Law XML tag has no named frontend role; "
                        "node is retained as an observation container"
                    ),
                    scope=document.law_id,
                    source_unit_id=document.source_locator,
                    text=node.surface_text,
                    blocking=True,
                )
            )
        kind = _ROLE_TO_KIND.get(node.role, IRNodeKind.HCONTAINER)
        children = tuple(lower(child) for child in node.children)
        text = node.surface_text if node.role in _TEXT_ROLES else node.direct_text
        attrs: dict[str, object] = {
            "jp_source_tag": node.source_tag,
            "jp_source_role": node.role,
            "jp_source_path": node.source_path,
            "jp_source_attributes": node.attributes,
        }
        if node.role == "unknown":
            attrs["jp_surface_text"] = node.surface_text
        label = node.label
        attrs_label_rule = ""
        if label is None and node.role in {
            "appendix_table",
            "supplementary_appendix_table",
            "appendix",
            "appendix_figure",
        }:
            title = next(
                (
                    child.surface_text
                    for child in node.children
                    if child.role
                    in {
                        "appendix_table_title",
                        "supplementary_appendix_table_title",
                        "appendix_figure_title",
                        "appendix_format_title",
                    }
                ),
                "",
            )
            matches = tuple(_APPENDIX_LABEL_RE.finditer(title))
            if len(matches) == 1:
                match = matches[0]
                label = str(_parse_japanese_number(match.group("number")))
                attrs_label_rule = "japan.observed.appendix_title_label.v1"
            elif len(matches) > 1:
                residuals.append(
                    Residual(
                        kind="japan_observed_appendix_label_ambiguous",
                        reason=(
                            "appendix title contains multiple numbered appendix "
                            "references; observed lowering refuses to choose an "
                            "identity"
                        ),
                        scope=document.law_id,
                        source_unit_id=document.source_locator,
                        text=title[:400],
                        blocking=True,
                    )
                )
        if attrs_label_rule:
            attrs["jp_label_derivation_rule"] = attrs_label_rule
        return IRNode(
            kind=kind,
            label=label,
            text=text,
            attrs=attrs,
            children=children,
        )

    body_children: list[IRNode] = []
    supplements: list[IRNode] = []
    main_provisions = tuple(
        child for child in law_body.children if child.role == "main_provision"
    )
    main_provision_residual_count = max(0, len(main_provisions) - 1)
    if len(main_provisions) > 1:
        residuals.append(
            Residual(
                kind="japan_xml_main_provision_multiple",
                reason=(
                    "LawBody contains multiple MainProvision containers; the "
                    "observed projection refuses to choose an ordering"
                ),
                scope=document.law_id,
                source_unit_id=document.source_locator,
                text=" ".join(node.surface_text for node in main_provisions)[:400],
                blocking=True,
            )
        )
    # Root-level metadata such as LawNum is represented in the statute
    # metadata rather than as a legal-state child, but it is still a source
    # node and must be conserved in the lowering account.  Walk it explicitly
    # so the coverage certificate cannot claim totality while silently
    # dropping a root child.
    for child in document.root.children:
        if child is not law_body:
            account = _account_unemitted_subtree(
                account, child, document=document, residuals=residuals
            )
    for child in law_body.children:
        if child.role == "supplementary_provision":
            supplements.append(lower(child))
        elif child.role == "main_provision":
            if len(main_provisions) == 1:
                # A single MainProvision is a source container, not a second
                # legal body, so its children are flattened through the named
                # observation projection rule.
                body_children.extend(
                    lower(grandchild) for grandchild in child.children
                )
                account = _add_account_for_container(account, child)
            else:
                # Competing MainProvision containers must not be selected by
                # publisher order.  Preserve each container and its subtree
                # as an explicit observation node; the blocking residual above
                # keeps this projection out of any clean/legal-state claim.
                body_children.append(lower(child))
        else:
            body_children.append(lower(child))

    body = IRNode(
        kind=IRNodeKind.BODY,
        attrs={
            "jp_source_tag": "LawBody",
            "jp_source_role": "law_body",
            "jp_source_path": law_body.source_path,
            "jp_projection_rule": "japan.observed.law_body_container.v1",
            "jp_main_provision_projection_rule": (
                "japan.observed.main_provision_flatten.v1"
                if main_provisions
                else "not_applicable"
            ),
        },
        children=tuple(body_children),
    )
    statute = IRStatute(
        statute_id=document.law_id,
        title=document.title,
        body=body,
        supplements=tuple(supplements),
        metadata={
            "jurisdiction": "JP",
            "law_num": document.law_num,
            "law_type": document.law_type,
            "language": document.language,
            "era": document.era,
            "year": document.year,
            "revision_id": document.revision_id.raw,
            "effective_date": document.revision_id.effective_date.isoformat(),
            "source_locator": document.source_locator,
            "source_sha256": document.source_sha256,
            "observed_lowering": True,
        },
    )
    evidence = EvidenceBundle(
        witnesses=(
            SourceWitness(
                source_role="egov_observed_revision_xml",
                artifact_id=document.law_id,
                source_unit_id=document.source_locator,
                locator=document.source_locator,
                version_id=document.revision_id.raw,
                source_lane="egov_revision_xml",
                digest=DigestWitness(
                    digest_algorithm="sha256",
                    digest=document.source_sha256,
                ),
                metadata={
                    "law_num": document.law_num,
                    "effective_date": document.revision_id.effective_date.isoformat(),
                    "phase": "observed_lowering",
                },
            ),
        )
    )
    # Drive the source-path audit through the production lowering path.  The
    # standalone projection module remains available for re-projection, but a
    # future container omission must not be invisible merely because callers
    # forgot to invoke the audit separately.
    from lawvm.japan.observed_projection import audit_observed_projection

    projection_audit = audit_observed_projection(document, statute)
    residuals.extend(projection_audit.residuals)
    coverage = CoverageCertificate(
        unit="japan_xml_nodes",
        total=account.total + 1,  # Law root itself is an accounted source node.
        owned=max(0, account.owned + 1 - main_provision_residual_count),
        residual=account.residual + main_provision_residual_count + len(projection_audit.residuals),
        totality_claimed=True,
    )
    return StageResult(
        value=statute,
        evidence=evidence,
        residuals=tuple(residuals),
        coverage=coverage,
        authority=AuthoritySurface(),
    )


def _add_account_for_container(
    account: _LoweringAccount, node: JPXmlNode
) -> _LoweringAccount:
    """Account the flattened MainProvision container without emitting it."""
    return _LoweringAccount(
        total=account.total + 1,
        owned=account.owned + (0 if node.role == "unknown" else 1),
        residual=account.residual + (1 if node.role == "unknown" else 0),
    )


def _account_unemitted_subtree(
    account: _LoweringAccount,
    node: JPXmlNode,
    *,
    document: JPLawDocument,
    residuals: list[Residual],
) -> _LoweringAccount:
    """Conserve a source subtree represented only by metadata/evidence.

    The observed IR intentionally does not put document-level metadata such as
    ``LawNum`` into the legal body.  This helper keeps that projection choice
    explicit: every source node is counted, and an unmapped root node still
    receives the same blocking residual as an emitted unknown node.
    """

    account = _LoweringAccount(
        total=account.total + 1,
        owned=account.owned + (0 if node.role == "unknown" else 1),
        residual=account.residual + (1 if node.role == "unknown" else 0),
    )
    if node.role == "unknown":
        residuals.append(
            Residual(
                kind="japan_xml_unknown_source_tag",
                reason=(
                    "Japanese Law XML root-level tag has no named frontend role; "
                    "node is retained as an observation residual"
                ),
                scope=document.law_id,
                source_unit_id=document.source_locator,
                text=node.surface_text,
                blocking=True,
            )
        )
    for child in node.children:
        account = _account_unemitted_subtree(
            account, child, document=document, residuals=residuals
        )
    return account


__all__ = ["JapanObservedLoweringError", "lower_japanese_law_document"]
