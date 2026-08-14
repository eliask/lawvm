"""Expression-local payload ownership for the Swiss surface waist."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.tree_ops import insert_sorted_required, remove_at_required, replace_at_required
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.source_tree import CHSourceDocument, CHSourceUnit, CHSourceUnitKind
from lawvm.switzerland.source_units import CHAddressResolutionStatus, CHSourceUnitIndex


class CHPayloadShape(StrEnum):
    WHOLE_ARTICLE = "whole_article"
    WHOLE_SECTION = "whole_section"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class CHPayloadMigrationWitness:
    """Typed source-bound identity continuity carried by a payload.

    The Swiss source can quote a short ``former article`` witness while the
    consolidated tree carries the old article's body under a new label.  The
    payload owns the copied body; this carrier keeps the corresponding core
    migration event attached to the same source proof for the local timeline
    seam.  It is evidence, not a portable replay permit.
    """

    event: MigrationEvent
    rule_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.event, MigrationEvent):
            raise TypeError("payload migration witness requires MigrationEvent")
        if not self.rule_id.strip():
            raise ValueError("payload migration witness rule is required")


@dataclass(frozen=True, slots=True)
class CHSectionRebirthSource:
    """Adjacent source rows that prove a same-label section rebirth.

    Fedlex can encode a new article under a newly inserted section as three
    source events: an old article is moved, the section heading is inserted,
    and a new article with the old label is quoted.  The three rows are kept
    as one typed source witness; no after-state text participates in proving
    the construction.
    """

    migration_modification_unit_id: str
    migration_quoted_structure_unit_id: str
    placement_modification_unit_id: str
    placement_quoted_structure_unit_id: str
    article_modification_unit_id: str
    article_quoted_structure_unit_id: str
    migration_source_label: str
    article_label: str
    section_label: str
    heading_text: str
    rule_id: str = "ch.parser.section_rebirth.adjacent_source_rows.v1"

    def __post_init__(self) -> None:
        for field_name in (
            "migration_modification_unit_id",
            "migration_quoted_structure_unit_id",
            "placement_modification_unit_id",
            "placement_quoted_structure_unit_id",
            "article_modification_unit_id",
            "article_quoted_structure_unit_id",
            "migration_source_label",
            "article_label",
            "section_label",
            "heading_text",
            "rule_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"section rebirth source field is required: {field_name}")
        if self.migration_source_label != self.article_label:
            raise ValueError("section rebirth source must prove a same-label rebirth")


@dataclass(frozen=True, slots=True)
class CHPayloadSurface:
    payload_id: str
    owner_unit_id: str
    shape: CHPayloadShape
    label: str
    source_text: str
    source_span: str
    structure_hash: str
    source_child_ids: tuple[str, ...] = ()
    context_source_unit_ids: tuple[str, ...] = ()
    normalization_rule_ids: tuple[str, ...] = ()
    migration_witnesses: tuple[CHPayloadMigrationWitness, ...] = ()
    # A compound section-rebirth payload is semantically selected as an
    # article target, but its write occurs at the newly inserted parent
    # section.  Keeping that write address on the payload makes the target
    # override explicit at the lowering seam instead of smuggling it through
    # a late replay fallback.
    write_target: LegalAddress | None = None
    _ir_node: IRNode | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.payload_id.strip() or not self.owner_unit_id.strip():
            raise ValueError("payload identity is required")
        if not self.label.strip():
            raise ValueError("payload label is required")
        if not self.source_text.strip():
            raise ValueError("payload source text is required")
        if not self.source_span.strip() or not self.structure_hash.strip():
            raise ValueError("payload witness fields are required")
        if not isinstance(self.shape, CHPayloadShape):
            raise TypeError("shape must be CHPayloadShape")
        if len(set(self.source_child_ids)) != len(self.source_child_ids):
            raise ValueError("payload source child IDs must be unique")
        if len(set(self.context_source_unit_ids)) != len(self.context_source_unit_ids):
            raise ValueError("payload context source IDs must be unique")
        if len(set(self.normalization_rule_ids)) != len(self.normalization_rule_ids):
            raise ValueError("payload normalization rules must be unique")
        if any(not isinstance(item, CHPayloadMigrationWitness) for item in self.migration_witnesses):
            raise TypeError("payload migration witnesses must be typed")
        if self.write_target is not None and not isinstance(self.write_target, LegalAddress):
            raise TypeError("payload write_target must be LegalAddress or None")
        event_ids = tuple(item.event.event_id for item in self.migration_witnesses)
        if len(set(event_ids)) != len(event_ids):
            raise ValueError("payload migration witness event IDs must be unique")

    def ir_node(self) -> IRNode:
        if self._ir_node is None:
            raise ValueError("payload has no owned IR node")
        return self._ir_node


def payload_from_source_unit(document: CHSourceDocument, unit_id: str) -> CHPayloadSurface:
    """Build a payload only from the exact owning source unit."""

    unit = document.unit(unit_id)
    if unit.kind not in {CHSourceUnitKind.SECTION, CHSourceUnitKind.SUBSECTION}:
        raise ValueError(f"ch.payload.unsupported_owner_kind:{unit.kind.value}")
    if unit.label is None:
        raise ValueError("ch.payload.owner_missing_label")
    span = f"{unit.span.start}:{unit.span.end}" if unit.span else f"unit:{unit.unit_id}"
    source_text = unit.full_text.strip()
    structure_hash = leaf_hash(
        "ch_payload_structure",
        {
            "unit_id": unit.unit_id,
            "kind": unit.kind.value,
            "label": unit.label,
            "child_ids": list(unit.child_ids),
        },
    )
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload", {"artifact_id": document.artifact.artifact_id, "unit_id": unit.unit_id}
        ),
        owner_unit_id=unit.unit_id,
        shape=CHPayloadShape.WHOLE_ARTICLE if unit.local_name == "article" else CHPayloadShape.WHOLE_SECTION,
        label=unit.label,
        source_text=source_text,
        source_span=span,
        structure_hash=structure_hash,
        source_child_ids=unit.child_ids,
        _ir_node=document.to_ir_node_for(unit.unit_id),
    )


def payload_from_modification(
    document: CHSourceDocument,
    modification_unit_id: str,
    *,
    label: str,
    before_document: CHSourceDocument | None = None,
    insertion: bool = False,
    heading_text: str | None = None,
    placement_rule_id: str | None = None,
) -> CHPayloadSurface:
    """Own a quoted AKN modification structure as one article payload.

    The conversion is deliberately named and structural: the source ``mod``
    plus its sole ``quotedStructure`` is wrapped in a section-shaped IR node.
    It never searches a sibling article or derives payload text from a rendered
    projection.
    """

    if not label.strip():
        raise ValueError("ch.payload.modification_label_missing")
    if insertion and before_document is None:
        raise ValueError("ch.payload.whole_article_insert.before_document_missing")
    if placement_rule_id is not None and not placement_rule_id.strip():
        raise ValueError("ch.payload.modification.placement_rule_missing")
    modification = document.unit(modification_unit_id)
    if modification.local_name != "mod":
        raise ValueError("ch.payload.modification_owner_not_mod")
    quoted_ids = tuple(
        child_id
        for child_id in modification.child_ids
        if document.unit(child_id).local_name == "quotedStructure"
    )
    if len(quoted_ids) != 1:
        raise ValueError("ch.payload.modification_quoted_structure_ambiguous")
    quoted_id = quoted_ids[0]
    quoted = document.unit(quoted_id)
    quoted_ir = document.to_ir_node_for(quoted_id)
    context_children: list[IRNode] = []
    context_rule_ids: list[str] = []
    context_source_unit_ids: list[str] = []
    if before_document is not None:
        before_resolution = CHSourceUnitIndex.build(before_document).unique_address_for_label(
            kind=CHSourceUnitKind.SECTION,
            label=label,
        )
        if (
            before_resolution.status is CHAddressResolutionStatus.RESOLVED
            and before_resolution.unit_id
        ):
            before_section = before_document.to_ir_node_for(before_resolution.unit_id)
            before_section_unit = before_document.unit(before_resolution.unit_id)
            before_num = next(
                (child for child in before_section.children if child.kind is IRNodeKind.NUM),
                None,
            )
            if before_num is not None:
                context_children.append(before_num)
                context_source_unit_ids.append(
                    next(
                        child_id
                        for child_id in before_section_unit.child_ids
                        if before_document.unit(child_id).kind is CHSourceUnitKind.NUM
                    )
                )
                context_rule_ids.append("ch.payload.modification.carry_num_context.v1")
            if heading_text is None:
                before_heading = next(
                    (
                        child
                        for child in before_section.children
                        if child.kind is IRNodeKind.HEADING
                    ),
                    None,
                )
                if before_heading is not None:
                    context_children.append(before_heading)
                    context_source_unit_ids.append(
                        next(
                            child_id
                            for child_id in before_section_unit.child_ids
                            if before_document.unit(child_id).kind is CHSourceUnitKind.HEADING
                        )
                    )
                    context_rule_ids.append("ch.payload.modification.carry_heading_context.v1")
        else:
            context_rule_ids.append("ch.payload.modification.before_context_unresolved.v1")
    if insertion:
        context_rule_ids.append("ch.payload.whole_article_insert.quoted_article.v1")
    if placement_rule_id is not None:
        context_rule_ids.append(placement_rule_id)
    if heading_text is not None:
        context_children.append(
            IRNode(
                IRNodeKind.HEADING,
                text=" ".join(heading_text.split()),
                attrs={"ch.payload_rule_id": "ch.payload.modification.reference_heading.v1"},
            )
        )
        context_rule_ids.append("ch.payload.modification.reference_heading.v1")
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label=label,
        # The section wrapper owns structure, not an aggregate rendering of
        # its descendants.  Keep the exact quoted text in ``source_text``;
        # putting it on the wrapper would create a replay-only text node that
        # cannot agree with the classified AKN tree.
        text="",
        attrs={
            "ch.payload_rule_id": "ch.payload.modification_quoted_structure_to_article.v1",
            "ch.source_modification_unit_id": modification.unit_id,
            "ch.source_quoted_structure_unit_id": quoted_id,
            "ch.payload_context_rule_ids": ",".join(sorted(set(context_rule_ids))),
            "ch.payload_context_source_unit_ids": ",".join(context_source_unit_ids),
        },
        children=tuple((*context_children, *quoted_ir.children)),
    )
    span = f"{modification.span.start}:{modification.span.end}" if modification.span else f"unit:{modification.unit_id}"
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload",
            {
                "artifact_id": document.artifact.artifact_id,
                "modification_unit_id": modification.unit_id,
                "quoted_structure_unit_id": quoted_id,
                "label": label,
                "context_rule_ids": sorted(set(context_rule_ids)),
                "context_source_unit_ids": context_source_unit_ids,
                "before_artifact_id": (
                    before_document.artifact.artifact_id if before_document is not None else None
                ),
            },
        ),
        owner_unit_id=quoted_id,
        shape=CHPayloadShape.WHOLE_ARTICLE,
        label=label,
        source_text=quoted.full_text.strip(),
        source_span=span,
        structure_hash=leaf_hash(
            "ch_payload_structure",
            {
                "modification_unit_id": modification.unit_id,
                "quoted_structure_unit_id": quoted_id,
                "label": label,
                "child_ids": list(quoted.child_ids),
            },
        ),
        source_child_ids=quoted.child_ids,
        context_source_unit_ids=tuple(context_source_unit_ids),
        normalization_rule_ids=tuple(sorted(set(context_rule_ids))),
        _ir_node=section,
    )


def payload_from_section_rebirth_modification(
    source_document: CHSourceDocument,
    before_document: CHSourceDocument,
    witness: CHSectionRebirthSource,
) -> CHPayloadSurface:
    """Build the compound payload for a same-label article rebirth.

    The source witness owns three adjacent events: a former article label is
    moved, a new section heading is inserted, and a new article carrying the
    former label is quoted.  Replay inserts the complete section wrapper at
    ``write_target``; the candidate remains semantically scoped to the quoted
    article label so multilingual alignment still compares the same legal
    subject in all languages.
    """

    if not isinstance(witness, CHSectionRebirthSource):
        raise TypeError("section rebirth payload requires a typed source witness")
    migration = source_document.unit(witness.migration_modification_unit_id)
    placement = source_document.unit(witness.placement_modification_unit_id)
    article = source_document.unit(witness.article_modification_unit_id)
    if migration.local_name != "mod" or placement.local_name != "mod" or article.local_name != "mod":
        raise ValueError("ch.payload.section_rebirth.modification_owner_not_mod")

    def owned_quoted(modification: CHSourceUnit, quoted_id: str) -> CHSourceUnit:
        if quoted_id not in modification.child_ids:
            raise ValueError("ch.payload.section_rebirth.quoted_structure_not_owned")
        quoted = source_document.unit(quoted_id)
        if quoted.local_name != "quotedStructure":
            raise ValueError("ch.payload.section_rebirth.quoted_structure_kind_invalid")
        return quoted

    migration_quote = owned_quoted(migration, witness.migration_quoted_structure_unit_id)
    placement_quote = owned_quoted(placement, witness.placement_quoted_structure_unit_id)
    article_quote = owned_quoted(article, witness.article_quoted_structure_unit_id)
    normalized_migration_text = " ".join(migration_quote.full_text.split()).casefold()
    if witness.migration_source_label.casefold() not in normalized_migration_text:
        raise ValueError("ch.payload.section_rebirth.migration_label_witness_missing")

    placement_children = tuple(source_document.unit(child_id) for child_id in placement_quote.child_ids)
    if len(placement_children) != 1 or placement_children[0].kind is not CHSourceUnitKind.PARAGRAPH:
        raise ValueError("ch.payload.section_rebirth.placement_quote_shape_unowned")
    normalized_placement_text = " ".join(placement_quote.full_text.split()).casefold()
    normalized_section_label = witness.section_label.casefold()
    if "abschnitt" in normalized_section_label:
        normalized_section_label = normalized_section_label.replace(". abschnitt", ".abschnitt")
    if normalized_section_label not in normalized_placement_text:
        raise ValueError("ch.payload.section_rebirth.section_label_witness_missing")

    article_children = tuple(source_document.unit(child_id) for child_id in article_quote.child_ids)
    if not article_children or any(
        child.kind is not CHSourceUnitKind.PARAGRAPH or child.label is None
        for child in article_children
    ):
        raise ValueError("ch.payload.section_rebirth.article_quote_children_unowned")
    article_labels = tuple(child.label for child in article_children if child.label is not None)
    if len(set(article_labels)) != len(article_labels):
        raise ValueError("ch.payload.section_rebirth.article_quote_labels_ambiguous")

    before_resolution = CHSourceUnitIndex.build(before_document).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label=witness.migration_source_label,
    )
    if (
        before_resolution.status is not CHAddressResolutionStatus.RESOLVED
        or before_resolution.address is None
        or before_resolution.unit_id is None
    ):
        raise ValueError(
            f"ch.payload.section_rebirth.before_source_{before_resolution.status.value}"
        )
    before_path = before_resolution.address.path
    if len(before_path) < 2 or before_path[-1][0] != "section":
        raise ValueError("ch.payload.section_rebirth.before_article_parent_unowned")
    write_parent_path = before_path[:-2]
    if not write_parent_path:
        raise ValueError("ch.payload.section_rebirth.write_parent_missing")
    write_target = LegalAddress((*write_parent_path, ("section", witness.section_label)))

    quoted_ir = source_document.to_ir_node_for(article_quote.unit_id)
    article_ir = IRNode(
        kind=IRNodeKind.SECTION,
        label=witness.article_label,
        text="",
        attrs={
            "ch.payload_rule_id": "ch.payload.section_rebirth.article_quote.v1",
            "ch.source_modification_unit_id": article.unit_id,
            "ch.source_quoted_structure_unit_id": article_quote.unit_id,
        },
        children=tuple(quoted_ir.children),
    )
    num_ir = IRNode(
        kind=IRNodeKind.NUM,
        text=witness.section_label,
        attrs={
            "ch.payload_rule_id": "ch.payload.section_rebirth.section_num.v1",
            "ch.source_quoted_structure_unit_id": placement_quote.unit_id,
        },
    )
    heading_ir = IRNode(
        kind=IRNodeKind.HEADING,
        text=" ".join(witness.heading_text.split()),
        attrs={
            "ch.payload_rule_id": "ch.payload.section_rebirth.section_heading.v1",
            "ch.source_quoted_structure_unit_id": placement_quote.unit_id,
        },
    )
    wrapper = IRNode(
        kind=IRNodeKind.SECTION,
        label=witness.section_label,
        text="",
        attrs={
            "ch.payload_rule_id": "ch.payload.section_rebirth.compound_insert.v1",
            "ch.source_migration_modification_unit_id": migration.unit_id,
            "ch.source_placement_modification_unit_id": placement.unit_id,
            "ch.source_article_modification_unit_id": article.unit_id,
            "ch.source_migration_quoted_structure_unit_id": migration_quote.unit_id,
            "ch.source_placement_quoted_structure_unit_id": placement_quote.unit_id,
            "ch.source_article_quoted_structure_unit_id": article_quote.unit_id,
        },
        children=(num_ir, heading_ir, article_ir),
    )
    context_ids = (
        migration.unit_id,
        migration_quote.unit_id,
        placement.unit_id,
        placement_quote.unit_id,
        article.unit_id,
        article_quote.unit_id,
    )
    rule_ids = (
        "ch.payload.section_rebirth.compound_insert.v1",
        "ch.payload.section_rebirth.same_label_reborn.v1",
    )
    span = f"{article.span.start}:{article.span.end}" if article.span else f"unit:{article.unit_id}"
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload_section_rebirth",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "witness": {
                    "migration_modification_unit_id": migration.unit_id,
                    "migration_quoted_structure_unit_id": migration_quote.unit_id,
                    "placement_modification_unit_id": placement.unit_id,
                    "placement_quoted_structure_unit_id": placement_quote.unit_id,
                    "article_modification_unit_id": article.unit_id,
                    "article_quoted_structure_unit_id": article_quote.unit_id,
                    "migration_source_label": witness.migration_source_label,
                    "article_label": witness.article_label,
                    "section_label": witness.section_label,
                    "heading_text": witness.heading_text,
                },
                "write_target": list(write_target.path),
            },
        ),
        owner_unit_id=article_quote.unit_id,
        shape=CHPayloadShape.WHOLE_SECTION,
        label=witness.article_label,
        source_text=article_quote.full_text.strip(),
        source_span=span,
        structure_hash=leaf_hash(
            "ch_payload_section_rebirth_structure",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "article_child_ids": list(article_quote.child_ids),
                "context_source_unit_ids": list(context_ids),
                "section_label": witness.section_label,
                "heading_text": witness.heading_text,
                "write_target": list(write_target.path),
            },
        ),
        source_child_ids=article_quote.child_ids,
        context_source_unit_ids=context_ids,
        normalization_rule_ids=rule_ids,
        write_target=write_target,
        _ir_node=wrapper,
    )


def payload_from_article_migration(
    source_document: CHSourceDocument,
    before_document: CHSourceDocument,
    modification_unit_id: str,
    *,
    source_article_label: str,
    target_article_label: str,
) -> CHPayloadSurface:
    """Carry a witnessed former article body to a new article label.

    This owns the narrow Swiss ``former article`` construction (``Bisheriger
    Art. 59`` / ``Ex-art. 59`` / ``Ex art. 59``).  The quoted structure is
    checked as a single unlabeled paragraph witness; the legal body itself is
    copied only from the uniquely resolved before-state article, then its
    section label is changed under a named renumber migration event.  No
    rendered or after-state text participates in the payload.
    """

    if not source_article_label.strip() or not target_article_label.strip():
        raise ValueError("ch.payload.article_migration.labels_missing")
    if source_article_label == target_article_label:
        raise ValueError("ch.payload.article_migration.labels_must_change")
    modification = source_document.unit(modification_unit_id)
    if modification.local_name != "mod":
        raise ValueError("ch.payload.article_migration.owner_not_mod")
    quoted_ids = tuple(
        child_id
        for child_id in modification.child_ids
        if source_document.unit(child_id).local_name == "quotedStructure"
    )
    if len(quoted_ids) != 1:
        raise ValueError("ch.payload.article_migration.quoted_structure_ambiguous")
    quoted = source_document.unit(quoted_ids[0])
    quoted_children = tuple(source_document.unit(child_id) for child_id in quoted.child_ids)
    if len(quoted_children) != 1 or quoted_children[0].kind is not CHSourceUnitKind.PARAGRAPH:
        raise ValueError("ch.payload.article_migration.witness_shape_unowned")
    quoted_ir = source_document.to_ir_node_for(quoted_children[0].unit_id)
    quoted_content = tuple(child for child in quoted_ir.children if child.kind is IRNodeKind.CONTENT)
    if len(quoted_content) != 1 or len(quoted_content[0].children) != 1:
        raise ValueError("ch.payload.article_migration.witness_content_unowned")
    witness_text = quoted.full_text.casefold()
    if source_article_label.casefold() not in witness_text:
        raise ValueError("ch.payload.article_migration.witness_source_label_missing")

    before_resolution = CHSourceUnitIndex.build(before_document).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label=source_article_label,
    )
    if (
        before_resolution.status is not CHAddressResolutionStatus.RESOLVED
        or before_resolution.unit_id is None
        or before_resolution.address is None
    ):
        raise ValueError(
            f"ch.payload.article_migration.before_source_{before_resolution.status.value}"
        )
    before_section = before_document.to_ir_node_for(before_resolution.unit_id)

    def relabel_section(node: IRNode) -> IRNode:
        return replace(
            node,
            label=(target_article_label if node.kind is IRNodeKind.SECTION else node.label),
            children=tuple(relabel_section(child) for child in node.children),
        )

    migrated_section = relabel_section(before_section)
    from_address = before_resolution.address
    to_address = LegalAddress(
        (*from_address.path[:-1], (from_address.path[-1][0], target_article_label))
    )
    event = MigrationEvent(
        event_id=leaf_hash(
            "ch_payload_article_migration_event",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "from_address": list(from_address.path),
                "to_address": list(to_address.path),
            },
        ),
        kind="renumber",
        from_address=from_address,
        to_address=to_address,
        source_statute=source_document.artifact.work_uri,
        witness=quoted.full_text.strip(),
    )
    migration_rule = "ch.payload.article_migration.renumber_existing_article.v1"
    rules = (migration_rule,)
    span = (
        f"{modification.span.start}:{modification.span.end}"
        if modification.span
        else f"unit:{modification.unit_id}"
    )
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload_article_migration",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "source_article_label": source_article_label,
                "target_article_label": target_article_label,
            },
        ),
        owner_unit_id=quoted_ids[0],
        shape=CHPayloadShape.WHOLE_ARTICLE,
        label=target_article_label,
        source_text=quoted.full_text.strip(),
        source_span=span,
        structure_hash=leaf_hash(
            "ch_payload_article_migration_structure",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "source_article_label": source_article_label,
                "target_article_label": target_article_label,
                "before_unit_id": before_resolution.unit_id,
            },
        ),
        source_child_ids=tuple(child.unit_id for child in quoted_children),
        context_source_unit_ids=(before_resolution.unit_id,),
        normalization_rule_ids=rules,
        migration_witnesses=(CHPayloadMigrationWitness(event=event, rule_id=migration_rule),),
        _ir_node=migrated_section,
    )


def payload_from_partial_article_modification(
    source_document: CHSourceDocument,
    before_document: CHSourceDocument,
    modification_unit_id: str,
    *,
    article_label: str,
    paragraph_labels: tuple[str, ...],
    language_local_paragraph_labels: tuple[str, ...] = (),
    merge_intro_only: bool = False,
) -> CHPayloadSurface:
    """Merge explicitly quoted paragraphs into one witnessed before-article.

    Swiss amendments often name an article plus a finite paragraph list while
    quoting only those paragraphs.  The elaboration is deliberately narrow:
    every quoted child must be a labelled paragraph and every paragraph label
    must resolve in the before article.  Unnamed siblings are carried from the
    before source tree; no rendered/after text is consulted to invent them.
    A language-local label is retained from that witnessed before article, and
    ``merge_intro_only`` is admitted only for a source-explicit introductory
    sentence, preserving the before paragraph's owned list siblings.
    """

    if not article_label.strip() or not paragraph_labels:
        raise ValueError("ch.payload.partial_article.subject_missing")
    if len(set(paragraph_labels)) != len(paragraph_labels):
        raise ValueError("ch.payload.partial_article.paragraph_labels_ambiguous")
    if len(set(language_local_paragraph_labels)) != len(language_local_paragraph_labels):
        raise ValueError("ch.payload.partial_article.language_local_labels_ambiguous")
    if not set(language_local_paragraph_labels).issubset(set(paragraph_labels)):
        raise ValueError("ch.payload.partial_article.language_local_label_unowned")
    modification = source_document.unit(modification_unit_id)
    if modification.local_name != "mod":
        raise ValueError("ch.payload.partial_article.owner_not_mod")
    quoted_ids = tuple(
        child_id
        for child_id in modification.child_ids
        if source_document.unit(child_id).local_name == "quotedStructure"
    )
    if len(quoted_ids) != 1:
        raise ValueError("ch.payload.partial_article.quoted_structure_ambiguous")
    quoted = source_document.unit(quoted_ids[0])
    quoted_children = tuple(source_document.unit(child_id) for child_id in quoted.child_ids)
    if any(
        child.kind is not CHSourceUnitKind.PARAGRAPH or child.label is None
        for child in quoted_children
    ):
        raise ValueError("ch.payload.partial_article.quoted_child_not_labelled_paragraph")
    quoted_by_label = {child.label: child for child in quoted_children if child.label is not None}
    if set(quoted_by_label) != set(paragraph_labels):
        raise ValueError("ch.payload.partial_article.paragraph_coverage_mismatch")
    before_resolution = CHSourceUnitIndex.build(before_document).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label=article_label,
    )
    if (
        before_resolution.status is not CHAddressResolutionStatus.RESOLVED
        or not before_resolution.unit_id
    ):
        raise ValueError(
            f"ch.payload.partial_article.before_target_{before_resolution.status.value}"
        )
    merged = before_document.to_ir_node_for(before_resolution.unit_id)
    before_section = before_document.unit(before_resolution.unit_id)
    before_paragraph_labels = {
        child.label
        for child_id in before_section.child_ids
        if (child := before_document.unit(child_id)).kind is CHSourceUnitKind.PARAGRAPH
        and child.label is not None
    }
    normalization_rule_ids: list[str] = []
    for paragraph_label in paragraph_labels:
        if paragraph_label in language_local_paragraph_labels:
            if paragraph_label not in before_paragraph_labels:
                raise ValueError(
                    f"ch.payload.partial_article.language_local_before_paragraph_missing:{paragraph_label}"
                )
            # The source marker is an explicit scope witness: this language's
            # paragraph is not changed by the article-level operation.  Keep
            # the exact before-state child in the merged payload rather than
            # replaying the marker as legal text.
            normalization_rule_ids.append(
                "ch.payload.partial_article.language_local_paragraph_preserved.v1"
            )
            continue
        replacement = source_document.to_ir_node_for(quoted_by_label[paragraph_label].unit_id)
        if paragraph_label in before_paragraph_labels:
            # A quoted paragraph can own only a changed introductory
            # sentence while the prior article carries an explicit list of
            # unchanged items.  Admit this shape only when the source quote
            # is exactly one ``p`` and the witnessed before paragraph is an
            # ``intro`` followed by siblings; otherwise retain the historical
            # whole-paragraph replacement semantics.
            quoted_content = tuple(
                child for child in replacement.children if child.kind is IRNodeKind.CONTENT
            )
            quoted_ps = (
                tuple(quoted_content[0].children)
                if len(quoted_content) == 1
                else ()
            )
            before_paragraph = next(
                child
                for child in merged.children
                if child.kind is IRNodeKind.PARAGRAPH and child.label == paragraph_label
            )
            before_content = tuple(
                child for child in before_paragraph.children if child.kind is IRNodeKind.CONTENT
            )
            before_blocks = (
                tuple(before_content[0].children)
                if len(before_content) == 1
                else ()
            )
            if (
                merge_intro_only
                and len(quoted_ps) == 1
                and quoted_ps[0].kind is IRNodeKind.P
                and len(before_blocks) == 1
                and before_blocks[0].kind is IRNodeKind.BLOCK
                and len(before_blocks[0].children) >= 2
                and before_blocks[0].children[0].kind is IRNodeKind.INTRO
            ):
                intro = before_blocks[0].children[0]
                replacement_intro = replace(
                    intro,
                    text=quoted_ps[0].text,
                    children=quoted_ps[0].children,
                )
                merged = replace_at_required(
                    merged,
                    (
                        (IRNodeKind.PARAGRAPH.value, paragraph_label),
                        (IRNodeKind.CONTENT.value, ""),
                        (IRNodeKind.BLOCK.value, ""),
                        (IRNodeKind.INTRO.value, ""),
                    ),
                    replacement_intro,
                )
                normalization_rule_ids.append(
                    "ch.payload.partial_article.merge_intro_preserve_siblings.v1"
                )
            else:
                merged = replace_at_required(
                    merged,
                    ((IRNodeKind.PARAGRAPH.value, paragraph_label),),
                    replacement,
                )
        else:
            # An article-level impact may quote a newly inserted paragraph
            # (for example ``Abs. 1bis``) that is absent from the prior
            # version.  The source explicitly owns the paragraph label and
            # payload, so insert that exact child into the witnessed prior
            # article; never synthesize a sibling or choose a URL/order
            # fallback.  The named rule remains visible on the payload.
            merged = insert_sorted_required(merged, (), replacement)
            normalization_rule_ids.append(
                "ch.payload.partial_article.insert_missing_paragraph.v1"
            )
    span = (
        f"{modification.span.start}:{modification.span.end}"
        if modification.span
        else f"unit:{modification.unit_id}"
    )
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload_partial_article",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_labels": list(paragraph_labels),
                "language_local_paragraph_labels": list(language_local_paragraph_labels),
                "merge_intro_only": merge_intro_only,
                "normalization_rule_ids": sorted(set(normalization_rule_ids)),
            },
        ),
        owner_unit_id=quoted_ids[0],
        shape=CHPayloadShape.WHOLE_ARTICLE,
        label=article_label,
        source_text=quoted.full_text.strip(),
        source_span=span,
        structure_hash=leaf_hash(
            "ch_payload_partial_article_structure",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_labels": list(paragraph_labels),
                "quoted_child_ids": [child.unit_id for child in quoted_children],
                "language_local_paragraph_labels": list(language_local_paragraph_labels),
                "merge_intro_only": merge_intro_only,
                "normalization_rule_ids": sorted(set(normalization_rule_ids)),
            },
        ),
        source_child_ids=tuple(child.unit_id for child in quoted_children),
        normalization_rule_ids=tuple(sorted(set(normalization_rule_ids))),
        _ir_node=merged,
    )


def payload_from_partial_article_item_modification(
    source_document: CHSourceDocument,
    before_document: CHSourceDocument,
    modification_unit_id: str,
    *,
    article_label: str,
    paragraph_label: str,
    item_labels: tuple[str, ...],
) -> CHPayloadSurface:
    """Merge explicitly quoted items into one witnessed before article.

    Swiss amendment acts can name one paragraph and a finite item set while
    quoting only those items (for example ``Art. 61 Abs. 1 Bst. h und i``).
    The source quote owns the replacement items; every other article and list
    sibling is carried from the exact before document.  No item is inserted,
    deleted, or inferred by text equality.
    """

    if not article_label.strip() or not paragraph_label.strip() or not item_labels:
        raise ValueError("ch.payload.partial_article_item.subject_missing")
    def item_key(label: str) -> str:
        return label.strip().split(maxsplit=1)[0].rstrip(".")

    normalized_requested = tuple(item_key(label) for label in item_labels)
    if any(not label for label in normalized_requested):
        raise ValueError("ch.payload.partial_article_item.item_label_missing")
    if len(set(normalized_requested)) != len(normalized_requested):
        raise ValueError("ch.payload.partial_article_item.item_labels_ambiguous")
    modification = source_document.unit(modification_unit_id)
    if modification.local_name != "mod":
        raise ValueError("ch.payload.partial_article_item.owner_not_mod")
    quoted_ids = tuple(
        child_id
        for child_id in modification.child_ids
        if source_document.unit(child_id).local_name == "quotedStructure"
    )
    if len(quoted_ids) != 1:
        raise ValueError("ch.payload.partial_article_item.quoted_structure_ambiguous")
    quoted = source_document.unit(quoted_ids[0])
    quoted_children = tuple(source_document.unit(child_id) for child_id in quoted.child_ids)
    if (
        len(quoted_children) != 1
        or quoted_children[0].kind is not CHSourceUnitKind.PARAGRAPH
        or quoted_children[0].label != paragraph_label
    ):
        raise ValueError("ch.payload.partial_article_item.quoted_paragraph_shape_unowned")

    quoted_paragraph = source_document.to_ir_node_for(quoted_children[0].unit_id)
    quoted_content = tuple(
        child for child in quoted_paragraph.children if child.kind is IRNodeKind.CONTENT
    )
    if len(quoted_content) != 1:
        raise ValueError("ch.payload.partial_article_item.quoted_content_unowned")
    quoted_blocks = tuple(
        child for child in quoted_content[0].children if child.kind is IRNodeKind.BLOCK
    )
    if len(quoted_blocks) != 1:
        raise ValueError("ch.payload.partial_article_item.quoted_item_list_unowned")
    quoted_items = tuple(
        child for child in quoted_blocks[0].children if child.kind is IRNodeKind.ITEM
    )
    quoted_by_label = {
        item_key(child.label or ""): child for child in quoted_items
    }
    if len(quoted_by_label) != len(quoted_items) or set(quoted_by_label) != set(normalized_requested):
        raise ValueError("ch.payload.partial_article_item.item_quote_coverage_mismatch")

    before_resolution = CHSourceUnitIndex.build(before_document).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label=article_label,
    )
    if (
        before_resolution.status is not CHAddressResolutionStatus.RESOLVED
        or not before_resolution.unit_id
    ):
        raise ValueError(
            f"ch.payload.partial_article_item.before_target_{before_resolution.status.value}"
        )
    merged = before_document.to_ir_node_for(before_resolution.unit_id)
    before_paragraph = next(
        (
            child
            for child in merged.children
            if child.kind is IRNodeKind.PARAGRAPH and child.label == paragraph_label
        ),
        None,
    )
    if before_paragraph is None:
        raise ValueError("ch.payload.partial_article_item.before_paragraph_missing")
    before_content = tuple(
        child for child in before_paragraph.children if child.kind is IRNodeKind.CONTENT
    )
    if len(before_content) != 1:
        raise ValueError("ch.payload.partial_article_item.before_content_unowned")
    before_blocks = tuple(
        child for child in before_content[0].children if child.kind is IRNodeKind.BLOCK
    )
    if len(before_blocks) != 1:
        raise ValueError("ch.payload.partial_article_item.before_item_list_unowned")
    before_items = tuple(
        child for child in before_blocks[0].children if child.kind is IRNodeKind.ITEM
    )
    before_by_label = {
        item_key(child.label or ""): child for child in before_items
    }
    if len(before_by_label) != len(before_items):
        raise ValueError("ch.payload.partial_article_item.before_item_labels_ambiguous")
    if not set(normalized_requested).issubset(before_by_label):
        raise ValueError("ch.payload.partial_article_item.before_item_missing")

    normalization_rule_ids = [
        "ch.payload.partial_article_item.quote_exact.v1",
        "ch.payload.partial_article_item.replace_items.v1",
    ]
    for item_label in normalized_requested:
        before_item = before_by_label[item_label]
        merged = replace_at_required(
            merged,
            (
                (IRNodeKind.PARAGRAPH.value, paragraph_label),
                (IRNodeKind.CONTENT.value, ""),
                (IRNodeKind.BLOCK.value, ""),
                (IRNodeKind.ITEM.value, before_item.label or ""),
            ),
            quoted_by_label[item_label],
        )
    span = (
        f"{modification.span.start}:{modification.span.end}"
        if modification.span
        else f"unit:{modification.unit_id}"
    )
    rules = tuple(sorted(set(normalization_rule_ids)))
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload_partial_article_item",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_label": paragraph_label,
                "item_labels": list(normalized_requested),
                "normalization_rule_ids": list(rules),
            },
        ),
        owner_unit_id=quoted_ids[0],
        shape=CHPayloadShape.WHOLE_ARTICLE,
        label=article_label,
        source_text=quoted.full_text.strip(),
        source_span=span,
        structure_hash=leaf_hash(
            "ch_payload_partial_article_item_structure",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_label": paragraph_label,
                "item_labels": list(normalized_requested),
                "quoted_child_ids": [child.unit_id for child in quoted_children],
                "normalization_rule_ids": list(rules),
            },
        ),
        source_child_ids=tuple(child.unit_id for child in quoted_children),
        context_source_unit_ids=(before_resolution.unit_id,),
        normalization_rule_ids=rules,
        _ir_node=merged,
    )


def payload_rebased_to_current_article(
    payload: CHPayloadSurface,
    current_article: IRNode,
    source_document: CHSourceDocument,
    *,
    paragraph_label: str,
) -> CHPayloadSurface:
    """Rebase a source-owned item quote onto the current sequential state.

    A same-date transition may quote item ``h`` and then item ``i`` in two
    ordered source events.  Each item quote is still represented as a full
    article payload for the ordinary one-impact lane; before the later write,
    this named normalization carries the current article siblings forward and
    replaces only the items owned by the quoted paragraph.  The source quote,
    owner, and item coverage remain unchanged and are retained as witnesses.
    """

    if current_article.kind is not IRNodeKind.SECTION or current_article.label != payload.label:
        raise ValueError("ch.payload.partial_article_item.rebase_target_mismatch")
    if not paragraph_label.strip():
        raise ValueError("ch.payload.partial_article_item.rebase_paragraph_missing")
    quoted = source_document.to_ir_node_for(payload.owner_unit_id)
    quoted_paragraphs = tuple(
        child for child in quoted.children if child.kind is IRNodeKind.PARAGRAPH
    )
    if len(quoted_paragraphs) != 1 or quoted_paragraphs[0].label != paragraph_label:
        raise ValueError("ch.payload.partial_article_item.rebase_quote_shape_unowned")
    quoted_content = tuple(
        child for child in quoted_paragraphs[0].children if child.kind is IRNodeKind.CONTENT
    )
    if len(quoted_content) != 1:
        raise ValueError("ch.payload.partial_article_item.rebase_quote_content_unowned")
    quoted_blocks = tuple(
        child for child in quoted_content[0].children if child.kind is IRNodeKind.BLOCK
    )
    if len(quoted_blocks) != 1:
        raise ValueError("ch.payload.partial_article_item.rebase_quote_list_unowned")
    quoted_items = tuple(
        child for child in quoted_blocks[0].children if child.kind is IRNodeKind.ITEM
    )
    if not quoted_items:
        raise ValueError("ch.payload.partial_article_item.rebase_quote_items_missing")

    def item_key(label: str) -> str:
        return label.strip().split(maxsplit=1)[0].rstrip(".")

    quoted_by_key = {item_key(item.label or ""): item for item in quoted_items}
    if len(quoted_by_key) != len(quoted_items) or any(not key for key in quoted_by_key):
        raise ValueError("ch.payload.partial_article_item.rebase_quote_labels_ambiguous")
    current_paragraph = next(
        (
            child
            for child in current_article.children
            if child.kind is IRNodeKind.PARAGRAPH and child.label == paragraph_label
        ),
        None,
    )
    if current_paragraph is None:
        raise ValueError("ch.payload.partial_article_item.rebase_before_paragraph_missing")
    current_content = tuple(
        child for child in current_paragraph.children if child.kind is IRNodeKind.CONTENT
    )
    if len(current_content) != 1:
        raise ValueError("ch.payload.partial_article_item.rebase_before_content_unowned")
    current_blocks = tuple(
        child for child in current_content[0].children if child.kind is IRNodeKind.BLOCK
    )
    if len(current_blocks) != 1:
        raise ValueError("ch.payload.partial_article_item.rebase_before_list_unowned")
    current_items = tuple(
        child for child in current_blocks[0].children if child.kind is IRNodeKind.ITEM
    )
    current_by_key = {item_key(item.label or ""): item for item in current_items}
    if len(current_by_key) != len(current_items) or any(
        key not in current_by_key for key in quoted_by_key
    ):
        raise ValueError("ch.payload.partial_article_item.rebase_before_items_unowned")

    rebased = current_article
    for key, quoted_item in quoted_by_key.items():
        current_item = current_by_key[key]
        rebased = replace_at_required(
            rebased,
            (
                (IRNodeKind.PARAGRAPH.value, paragraph_label),
                (IRNodeKind.CONTENT.value, ""),
                (IRNodeKind.BLOCK.value, ""),
                (IRNodeKind.ITEM.value, current_item.label or ""),
            ),
            quoted_item,
        )
    rules = tuple(
        sorted(
            set(payload.normalization_rule_ids)
            | {"ch.payload.partial_article_item.rebase_current_state.v1"}
        )
    )
    return replace(
        payload,
        structure_hash=leaf_hash(
            "ch_payload_partial_article_item_rebased_structure",
            {
                "article_label": payload.label,
                "paragraph_label": paragraph_label,
                "item_labels": sorted(quoted_by_key),
                "current_item_labels": sorted(current_by_key),
                "current_item_texts": [
                    current_by_key[key].text for key in sorted(quoted_by_key)
                ],
            },
        ),
        normalization_rule_ids=rules,
        _ir_node=rebased,
    )


def payload_from_article_selector_modification(
    source_document: CHSourceDocument,
    before_document: CHSourceDocument,
    modification_unit_id: str,
    *,
    article_label: str,
    paragraph_label: str,
    item_label: str,
    inserted_paragraph_label: str,
) -> CHPayloadSurface:
    """Merge one heading/item/paragraph selector into a prior article.

    The Swiss selector family quotes exactly three owned pieces: an unlabeled
    paragraph carrying the new heading, one item inside an existing paragraph,
    and a complete paragraph that may be new.  The helper proves that shape,
    resolves the witnessed prior article, and changes only those named paths;
    every other article child is carried from the before source tree.
    """

    if not article_label.strip() or not paragraph_label.strip() or not item_label.strip():
        raise ValueError("ch.payload.article_selector.subject_missing")
    if not inserted_paragraph_label.strip():
        raise ValueError("ch.payload.article_selector.inserted_paragraph_missing")
    modification = source_document.unit(modification_unit_id)
    if modification.local_name != "mod":
        raise ValueError("ch.payload.article_selector.owner_not_mod")
    quoted_ids = tuple(
        child_id
        for child_id in modification.child_ids
        if source_document.unit(child_id).local_name == "quotedStructure"
    )
    if len(quoted_ids) != 1:
        raise ValueError("ch.payload.article_selector.quoted_structure_ambiguous")
    quoted = source_document.unit(quoted_ids[0])
    quoted_children = tuple(source_document.unit(child_id) for child_id in quoted.child_ids)
    if any(child.kind is not CHSourceUnitKind.PARAGRAPH for child in quoted_children):
        raise ValueError("ch.payload.article_selector.quoted_child_not_paragraph")
    heading_children = tuple(child for child in quoted_children if child.label is None)
    paragraph_children = {
        child.label: child
        for child in quoted_children
        if child.label is not None
    }
    if (
        len(heading_children) != 1
        or set(paragraph_children) != {paragraph_label, inserted_paragraph_label}
    ):
        raise ValueError("ch.payload.article_selector.paragraph_coverage_mismatch")

    heading_ir = source_document.to_ir_node_for(heading_children[0].unit_id)
    heading_content = tuple(child for child in heading_ir.children if child.kind is IRNodeKind.CONTENT)
    if len(heading_content) != 1:
        raise ValueError("ch.payload.article_selector.heading_content_unowned")
    heading_paragraphs = tuple(child for child in heading_content[0].children if child.kind is IRNodeKind.P)
    if len(heading_paragraphs) != 1 or not heading_paragraphs[0].text.strip():
        raise ValueError("ch.payload.article_selector.heading_text_unowned")
    heading = IRNode(
        kind=IRNodeKind.HEADING,
        text=heading_paragraphs[0].text,
        attrs={
            **heading_paragraphs[0].attrs,
            "ch.payload_rule_id": "ch.payload.article_selector.heading_from_quoted.v1",
        },
        children=heading_paragraphs[0].children,
    )

    quoted_paragraph = source_document.to_ir_node_for(paragraph_children[paragraph_label].unit_id)
    quoted_content = tuple(child for child in quoted_paragraph.children if child.kind is IRNodeKind.CONTENT)
    if len(quoted_content) != 1:
        raise ValueError("ch.payload.article_selector.item_content_unowned")
    quoted_lists = tuple(child for child in quoted_content[0].children if child.kind is IRNodeKind.BLOCK)
    if len(quoted_lists) != 1:
        raise ValueError("ch.payload.article_selector.item_list_unowned")
    quoted_items = tuple(
        child for child in quoted_lists[0].children
        if child.kind is IRNodeKind.ITEM and child.label == item_label
    )
    if len(quoted_items) != 1:
        raise ValueError("ch.payload.article_selector.item_witness_unowned")

    before_resolution = CHSourceUnitIndex.build(before_document).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label=article_label,
    )
    if (
        before_resolution.status is not CHAddressResolutionStatus.RESOLVED
        or not before_resolution.unit_id
    ):
        raise ValueError(f"ch.payload.article_selector.before_target_{before_resolution.status.value}")
    merged = before_document.to_ir_node_for(before_resolution.unit_id)
    before_paragraph = next(
        (
            child
            for child in merged.children
            if child.kind is IRNodeKind.PARAGRAPH and child.label == paragraph_label
        ),
        None,
    )
    if before_paragraph is None:
        raise ValueError("ch.payload.article_selector.before_paragraph_missing")
    before_content = tuple(child for child in before_paragraph.children if child.kind is IRNodeKind.CONTENT)
    if len(before_content) != 1:
        raise ValueError("ch.payload.article_selector.before_item_content_unowned")
    before_lists = tuple(child for child in before_content[0].children if child.kind is IRNodeKind.BLOCK)
    if len(before_lists) != 1:
        raise ValueError("ch.payload.article_selector.before_item_list_unowned")
    before_items = tuple(
        child for child in before_lists[0].children
        if child.kind is IRNodeKind.ITEM and child.label == item_label
    )
    if len(before_items) != 1:
        raise ValueError("ch.payload.article_selector.before_item_missing_or_ambiguous")

    merged = replace_at_required(
        merged,
        ((IRNodeKind.HEADING.value, ""),),
        heading,
    )
    merged = replace_at_required(
        merged,
        (
            (IRNodeKind.PARAGRAPH.value, paragraph_label),
            (IRNodeKind.CONTENT.value, ""),
            (IRNodeKind.BLOCK.value, ""),
            (IRNodeKind.ITEM.value, item_label),
        ),
        quoted_items[0],
    )
    inserted_paragraph = source_document.to_ir_node_for(
        paragraph_children[inserted_paragraph_label].unit_id
    )
    before_inserted = tuple(
        child
        for child in merged.children
        if child.kind is IRNodeKind.PARAGRAPH and child.label == inserted_paragraph_label
    )
    normalization_rule_ids = [
        "ch.payload.article_selector.heading_from_quoted.v1",
        "ch.payload.article_selector.item_replace.v1",
    ]
    if before_inserted:
        if len(before_inserted) != 1:
            raise ValueError("ch.payload.article_selector.before_inserted_paragraph_ambiguous")
        merged = replace_at_required(
            merged,
            ((IRNodeKind.PARAGRAPH.value, inserted_paragraph_label),),
            inserted_paragraph,
        )
        normalization_rule_ids.append("ch.payload.article_selector.paragraph_replace.v1")
    else:
        merged = insert_sorted_required(merged, (), inserted_paragraph)
        normalization_rule_ids.append("ch.payload.article_selector.paragraph_insert.v1")

    span = (
        f"{modification.span.start}:{modification.span.end}"
        if modification.span
        else f"unit:{modification.unit_id}"
    )
    rules = tuple(sorted(set(normalization_rule_ids)))
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload_article_selector",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_label": paragraph_label,
                "item_label": item_label,
                "inserted_paragraph_label": inserted_paragraph_label,
                "normalization_rule_ids": list(rules),
            },
        ),
        owner_unit_id=quoted_ids[0],
        shape=CHPayloadShape.WHOLE_ARTICLE,
        label=article_label,
        source_text=quoted.full_text.strip(),
        source_span=span,
        structure_hash=leaf_hash(
            "ch_payload_article_selector_structure",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_label": paragraph_label,
                "item_label": item_label,
                "inserted_paragraph_label": inserted_paragraph_label,
                "quoted_child_ids": [child.unit_id for child in quoted_children],
                "normalization_rule_ids": list(rules),
            },
        ),
        source_child_ids=tuple(child.unit_id for child in quoted_children),
        context_source_unit_ids=(before_resolution.unit_id,),
        normalization_rule_ids=rules,
        _ir_node=merged,
    )


def payload_from_partial_article_repeal(
    source_document: CHSourceDocument,
    before_document: CHSourceDocument,
    modification_unit_id: str,
    *,
    article_label: str,
    paragraph_labels: tuple[str, ...],
) -> CHPayloadSurface:
    """Remove one explicitly named paragraph range from a prior article.

    The OC clause owns a finite range while its quoted structure carries only
    the source's repeal marker.  This helper therefore admits exactly one
    unlabeled quoted paragraph as the marker witness, resolves the prior
    article uniquely, and removes only the named direct paragraph children.
    Every other article child (heading, metadata, and unnamed paragraphs) is
    retained from the witnessed prior source tree.
    """

    if not article_label.strip() or not paragraph_labels:
        raise ValueError("ch.payload.partial_article_repeal.subject_missing")
    if len(set(paragraph_labels)) != len(paragraph_labels):
        raise ValueError("ch.payload.partial_article_repeal.paragraph_labels_ambiguous")
    modification = source_document.unit(modification_unit_id)
    if modification.local_name != "mod":
        raise ValueError("ch.payload.partial_article_repeal.owner_not_mod")
    quoted_ids = tuple(
        child_id
        for child_id in modification.child_ids
        if source_document.unit(child_id).local_name == "quotedStructure"
    )
    if len(quoted_ids) != 1:
        raise ValueError("ch.payload.partial_article_repeal.quoted_structure_ambiguous")
    quoted = source_document.unit(quoted_ids[0])
    quoted_children = tuple(source_document.unit(child_id) for child_id in quoted.child_ids)
    if (
        len(quoted_children) != 1
        or quoted_children[0].kind is not CHSourceUnitKind.PARAGRAPH
        or quoted_children[0].label is not None
        or not quoted_children[0].full_text.strip()
    ):
        raise ValueError("ch.payload.partial_article_repeal.marker_shape_unowned")
    before_resolution = CHSourceUnitIndex.build(before_document).unique_address_for_label(
        kind=CHSourceUnitKind.SECTION,
        label=article_label,
    )
    if (
        before_resolution.status is not CHAddressResolutionStatus.RESOLVED
        or not before_resolution.unit_id
    ):
        raise ValueError(
            f"ch.payload.partial_article_repeal.before_target_{before_resolution.status.value}"
        )
    before_section = before_document.unit(before_resolution.unit_id)
    paragraph_children = tuple(
        before_document.unit(child_id)
        for child_id in before_section.child_ids
        if before_document.unit(child_id).kind is CHSourceUnitKind.PARAGRAPH
    )
    paragraph_by_label: dict[str, CHSourceUnit] = {}
    for child in paragraph_children:
        if child.label is None:
            continue
        if child.label in paragraph_by_label:
            raise ValueError(
                f"ch.payload.partial_article_repeal.before_paragraph_ambiguous:{child.label}"
            )
        paragraph_by_label[child.label] = child
    if any(label not in paragraph_by_label for label in paragraph_labels):
        missing = tuple(label for label in paragraph_labels if label not in paragraph_by_label)
        raise ValueError(
            f"ch.payload.partial_article_repeal.before_paragraph_missing:{','.join(missing)}"
        )
    merged = before_document.to_ir_node_for(before_resolution.unit_id)
    for paragraph_label in paragraph_labels:
        merged = remove_at_required(
            merged,
            ((IRNodeKind.PARAGRAPH.value, paragraph_label),),
        )
    normalization_rule_ids = (
        "ch.payload.partial_article_repeal.remove_repealed_paragraphs.v1",
    )
    span = (
        f"{modification.span.start}:{modification.span.end}"
        if modification.span
        else f"unit:{modification.unit_id}"
    )
    return CHPayloadSurface(
        payload_id=leaf_hash(
            "ch_payload_partial_article_repeal",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_labels": list(paragraph_labels),
                "normalization_rule_ids": list(normalization_rule_ids),
            },
        ),
        owner_unit_id=quoted_ids[0],
        shape=CHPayloadShape.WHOLE_ARTICLE,
        label=article_label,
        source_text=quoted.full_text.strip(),
        source_span=span,
        structure_hash=leaf_hash(
            "ch_payload_partial_article_repeal_structure",
            {
                "source_artifact_id": source_document.artifact.artifact_id,
                "before_artifact_id": before_document.artifact.artifact_id,
                "modification_unit_id": modification_unit_id,
                "article_label": article_label,
                "paragraph_labels": list(paragraph_labels),
                "quoted_child_ids": [child.unit_id for child in quoted_children],
                "normalization_rule_ids": list(normalization_rule_ids),
            },
        ),
        source_child_ids=tuple(child.unit_id for child in quoted_children),
        context_source_unit_ids=(before_resolution.unit_id,),
        normalization_rule_ids=normalization_rule_ids,
        _ir_node=merged,
    )
__all__ = [
    "CHPayloadShape",
    "CHPayloadMigrationWitness",
    "CHSectionRebirthSource",
    "CHPayloadSurface",
    "payload_from_article_migration",
    "payload_from_modification",
    "payload_from_section_rebirth_modification",
    "payload_from_article_selector_modification",
    "payload_from_partial_article_item_modification",
    "payload_rebased_to_current_article",
    "payload_from_partial_article_modification",
    "payload_from_partial_article_repeal",
    "payload_from_source_unit",
]
