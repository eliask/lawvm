"""Structured U.S. source state and the first tree-ops execution seam.

This module is the Stage 2 vertical slice.  It converts the existing typed
``UscSourceDocument``/USLM parser output into the shared immutable ``IRNode``
tree, then applies a deliberately small set of already-typed operations through
core ``tree_ops``.  It does not mutate XML, re-parse raw amendment prose, or
create a second U.S.-local tree kernel.

The annual/string dry-run remains available as an observation-only comparator;
this structured seam is the only owner of the structured pilot state.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace as dataclass_replace
from enum import StrEnum
from typing import Mapping, Sequence

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.mutation_boundary import TreePath
from lawvm.core.tree_ops import (
    MissingPathError,
    WriteOutcome,
    insert_relative_witnessed,
    insert_sorted_witnessed,
    move_at_witnessed,
    remove_at_witnessed,
    replace_at_witnessed,
    resolve,
    resolve_required,
)
from lawvm.core.write_receipt import WriteReceipt
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.substrate.canonical_json import JsonValue
from lawvm.us_federal.release_points import ReleasePointCoordinate
from lawvm.us_federal.clause_ast import ClauseAST
from lawvm.us_federal.source_tree import (
    UscSection,
    UscSourceDocument,
    UscSubsectionNode,
    parse_uslm_title_document,
    split_statutory_subsections,
    split_uslm_subsections,
)
from lawvm.us_federal.sources import UsArchiveReader


STRUCTURED_IR_CONVERSION_RULE_ID = "us_structured_state_ir_conversion"
STRUCTURED_SOURCE_DIGEST_RULE_ID = "us_structured_state_source_digest_mismatch"
STRUCTURED_SOURCE_UNAVAILABLE_RULE_ID = "us_structured_state_source_unavailable"
STRUCTURED_TARGET_TITLE_RULE_ID = "us_structured_state_target_title_mismatch"
STRUCTURED_TARGET_MISSING_RULE_ID = "us_structured_state_target_missing"
STRUCTURED_UNSUPPORTED_ACTION_RULE_ID = "us_structured_state_action_not_supported"
STRUCTURED_TEXT_SELECTOR_RULE_ID = "us_structured_state_text_selector_unresolved"
STRUCTURED_OCCUPIED_DESTINATION_RULE_ID = "us_structured_state_occupied_destination"
STRUCTURED_MIGRATION_RULE_ID = "us_structured_state_relabel_migration"
STRUCTURED_MOVE_RULE_ID = "us_structured_state_move_destination"
STRUCTURED_DEPENDENCY_RULE_ID = "us_structured_state_dependency_unresolved"


class StructuredApplyStatus(StrEnum):
    """Closed status of one structured operation attempt."""

    APPLIED = "applied"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class StructuredFinding:
    """Typed source/structured-state residual."""

    rule_id: str
    message: str
    section_key: str = ""
    detail: Mapping[str, str] = field(default_factory=dict)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "message": self.message,
            "section_key": self.section_key,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True, slots=True)
class UscStructuredState:
    """Structured state plus its source document and non-authoritative findings."""

    statute: IRStatute
    source_document: UscSourceDocument
    source_digest: str
    findings: tuple[StructuredFinding, ...] = ()

    @property
    def root(self) -> IRNode:
        return self.statute.body

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "statute": self.statute.to_jsonable_dict(),
            "source_digest": self.source_digest,
            "findings": [finding.to_jsonable() for finding in self.findings],
        }


@dataclass(frozen=True, slots=True)
class StructuredApplyResult:
    """Structured apply result: value and landed receipt stay inseparable."""

    state: IRNode
    status: StructuredApplyStatus
    receipt: WriteReceipt | None = None
    audit_status: str = ""
    finding: StructuredFinding | None = None

    @property
    def applied(self) -> bool:
        return self.status is StructuredApplyStatus.APPLIED

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "status": self.status.value,
            "receipt": _receipt_to_jsonable(self.receipt),
            "audit_status": self.audit_status,
            "finding": self.finding.to_jsonable() if self.finding is not None else None,
        }


@dataclass(frozen=True, slots=True)
class StructuredDependency:
    """A proved predecessor edge supplied by source elaboration."""

    predecessor_op_id: str
    successor_op_id: str
    rule_id: str = STRUCTURED_DEPENDENCY_RULE_ID


@dataclass(frozen=True, slots=True)
class StructuredBatchResult:
    """Ordered structural apply account for a dependency-checked batch."""

    state: IRNode
    results: tuple[StructuredApplyResult, ...]
    dependencies: tuple[StructuredDependency, ...]

    @property
    def applied_count(self) -> int:
        return sum(result.applied for result in self.results)

    @property
    def refused_count(self) -> int:
        return len(self.results) - self.applied_count

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "results": [result.to_jsonable() for result in self.results],
            "dependencies": [
                {
                    "predecessor_op_id": dependency.predecessor_op_id,
                    "successor_op_id": dependency.successor_op_id,
                    "rule_id": dependency.rule_id,
                }
                for dependency in self.dependencies
            ],
            "applied_count": self.applied_count,
            "refused_count": self.refused_count,
        }


def structured_dependencies_from_ast(ast: ClauseAST) -> tuple[StructuredDependency, ...]:
    """Project ClauseAST predecessor edges into the execution seam.

    Only operation nodes with explicit operation IDs cross this projection.  A
    malformed edge remains a typed dependency error instead of inventing an ID
    from a node ordinal.
    """

    by_id = ast.node_by_id
    dependencies: list[StructuredDependency] = []
    for edge in ast.dependencies:
        predecessor = by_id.get(edge.predecessor_id)
        successor = by_id.get(edge.successor_id)
        if predecessor is None or successor is None:
            raise ValueError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: ClauseAST edge names an absent node"
            )
        if not predecessor.operation_id or not successor.operation_id:
            raise ValueError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: ClauseAST edge lacks typed operation IDs"
            )
        dependencies.append(
            StructuredDependency(
                predecessor_op_id=predecessor.operation_id,
                successor_op_id=successor.operation_id,
                rule_id=edge.rule_id,
            )
        )
    return tuple(dependencies)


def _path_to_jsonable(path: TreePath | None) -> list[list[str]] | None:
    return [list(step) for step in path] if path is not None else None


def _receipt_to_jsonable(receipt: WriteReceipt | None) -> dict[str, JsonValue] | None:
    if receipt is None:
        return None
    return {
        "op_id": receipt.op_id,
        "helper": receipt.helper,
        "action": receipt.action,
        "bound_target_path": _path_to_jsonable(receipt.bound_target_path),
        "landed_primary_path": _path_to_jsonable(receipt.landed_primary_path),
        "created_paths": [[list(step) for step in path] for path in receipt.created_paths],
        "replaced_paths": [[list(step) for step in path] for path in receipt.replaced_paths],
        "removed_paths": [[list(step) for step in path] for path in receipt.removed_paths],
        "pre_hashes": dict(receipt.pre_hashes),
        "post_hashes": dict(receipt.post_hashes),
        "named_rule_ids": list(receipt.named_rule_ids),
    }


_SOURCE_KIND_TO_IR: dict[str, IRNodeKind] = {
    "subsection": IRNodeKind.SUBSECTION,
    "paragraph": IRNodeKind.PARAGRAPH,
    "subparagraph": IRNodeKind.SUBPARAGRAPH,
    "clause": IRNodeKind.BLOCK,
    "subclause": IRNodeKind.BLOCK,
    "item": IRNodeKind.ITEM,
    "sub-item": IRNodeKind.ITEM,
}


def _source_kind_to_ir(kind: str) -> IRNodeKind:
    try:
        return _SOURCE_KIND_TO_IR[kind]
    except KeyError as exc:
        raise ValueError(
            f"{STRUCTURED_IR_CONVERSION_RULE_ID}: unsupported US source kind {kind!r}"
        ) from exc


def _section_attrs(section: UscSection, *, locator: str, source_digest: str) -> dict[str, str | bool]:
    return {
        "title": str(section.title),
        "section": section.section,
        "heading": section.heading,
        "source_credit": section.source_credit_raw,
        "repealed": section.repealed,
        "chapter": section.chapter,
        "subchapter": section.subchapter,
        "source_locator": locator,
        "source_digest": source_digest,
        "source_kind": "section",
    }


def _structural_node(
    source: UscSubsectionNode,
    *,
    children: tuple[IRNode, ...] = (),
) -> IRNode:
    return IRNode(
        kind=_source_kind_to_ir(source.kind),
        label=source.label or None,
        text=source.text,
        attrs={
            "source_kind": source.kind,
            "source_address": str(source.address),
            "indent_depth": source.indent_depth,
        },
        children=children,
    )


def _build_structural_children(
    section: UscSection,
    nodes: Sequence[UscSubsectionNode],
) -> tuple[IRNode, ...]:
    """Build a pre-order USLM/annual split into an immutable hierarchy.

    The splitter emits nodes in source order.  Parent lookup is therefore made
    against the latest previously emitted exact prefix; no label broadening or
    sibling absorption occurs.  Duplicate exact paths remain duplicate sibling
    nodes, preserving the source shape for a later ordinal resolver.
    """

    base_depth = len(section.address.path)
    roots: list[IRNode] = []
    entries: list[tuple[tuple[tuple[str, str], ...], int, UscSubsectionNode]] = []
    for source in nodes:
        path = source.address.path[base_depth:]
        if not path:
            continue
        entries.append((path, len(entries), source))

    built: list[tuple[tuple[tuple[str, str], ...], int, IRNode]] = []
    for path, ordinal, source in entries:
        node = _structural_node(source)
        parent_path = path[:-1]
        if not parent_path:
            roots.append(node)
            built.append((path, ordinal, node))
            continue
        parent_index = next(
            (
                index
                for index in range(len(built) - 1, -1, -1)
                if built[index][0] == parent_path
            ),
            None,
        )
        if parent_index is None:
            # The source splitter should emit parents first.  Preserve the
            # orphan as a root and leave the anomaly visible through the source
            # parser's own finding rather than inventing a parent.
            roots.append(node)
            built.append((path, ordinal, node))
            continue
        parent_path_existing, parent_ordinal, parent = built[parent_index]
        rebuilt = IRNode(
            kind=parent.kind,
            label=parent.label,
            text=parent.text,
            attrs=parent.attrs,
            children=(*parent.children, node),
        )
        built[parent_index] = (parent_path_existing, parent_ordinal, rebuilt)
        # Rebuild all descendants that point at the replaced parent.  This is a
        # conversion-only copy-on-write operation; legal-state mutation remains
        # owned by core tree_ops below.
        for index in range(parent_index + 1, len(built)):
            child_path, child_ordinal, child = built[index]
            if child_path[: len(parent_path)] == parent_path:
                built[index] = (child_path, child_ordinal, child)

        # The local tree is tiny relative to the archive; reconstructing the
        # parent chain by path keeps identity semantics explicit and avoids a
        # mutable semantic tree crossing the waist.
        def rebuild(
            current: tuple[IRNode, ...],
            target_path: tuple[tuple[str, str], ...],
            prefix: tuple[tuple[str, str], ...] = (),
            *,
            _parent_path: tuple[tuple[str, str], ...] = parent_path,
            _rebuilt: IRNode = rebuilt,
        ) -> tuple[IRNode, ...]:
            out: list[IRNode] = []
            for candidate in current:
                candidate_path = prefix + ((candidate.attrs.get("source_kind", ""), candidate.label or ""),)
                if candidate_path == _parent_path:
                    out.append(_rebuilt)
                elif target_path[: len(candidate_path)] == candidate_path and candidate.children:
                    out.append(
                        IRNode(
                            kind=candidate.kind,
                            label=candidate.label,
                            text=candidate.text,
                            attrs=candidate.attrs,
                            children=rebuild(candidate.children, target_path, candidate_path),
                        )
                    )
                else:
                    out.append(candidate)
            return tuple(out)

        roots = list(rebuild(tuple(roots), parent_path))
    return tuple(roots)


def source_document_to_ir(
    document: UscSourceDocument,
    *,
    structural_nodes_by_section: Mapping[str, Sequence[UscSubsectionNode]] | None = None,
    source_digest: str = "",
) -> UscStructuredState:
    """Convert an existing typed USC document to the shared ``IRNode`` tree."""

    findings: list[StructuredFinding] = []
    section_nodes: list[IRNode] = []
    for section in document.sections:
        supplied = (
            structural_nodes_by_section.get(section.section)
            if structural_nodes_by_section is not None
            else None
        )
        if supplied is None:
            split_nodes, split_findings = split_statutory_subsections(section)
            nodes = split_nodes
            findings.extend(
                StructuredFinding(
                    rule_id=str(finding.get("rule_id", STRUCTURED_IR_CONVERSION_RULE_ID)),
                    message=str(finding.get("reason", "US subsection split finding")),
                    section_key=f"{document.title}:{section.section}",
                    detail={key: value for key, value in finding.items() if key != "reason"},
                )
                for finding in split_findings
            )
        else:
            nodes = tuple(supplied)
        children = _build_structural_children(section, nodes)
        section_nodes.append(
            IRNode(
                kind=IRNodeKind.SECTION,
                label=section.section,
                text=section.statutory_text,
                attrs=_section_attrs(
                    section, locator=document.locator, source_digest=source_digest
                ),
                children=children,
            )
        )

    body = IRNode(
        kind=IRNodeKind.BODY,
        label=str(document.title),
        attrs={
            "title": str(document.title),
            "year": document.year,
            "source_locator": document.locator,
            "source_digest": source_digest,
            "source_kind": "body",
        },
        children=tuple(section_nodes),
    )
    statute = IRStatute(
        statute_id=f"us-title-{document.title}",
        title=f"Title {document.title}",
        body=body,
        metadata={
            "jurisdiction": "us_federal",
            "source_locator": document.locator,
            "source_digest": source_digest,
            "source_year": document.year,
        },
    )
    return UscStructuredState(
        statute=statute,
        source_document=document,
        source_digest=source_digest,
        findings=tuple(findings),
    )


def uslm_bytes_to_structured_state(
    uslm_bytes: bytes,
    *,
    title: int,
    coordinate: ReleasePointCoordinate,
) -> UscStructuredState:
    """Parse one release-point USLM title and convert it to structured state."""

    digest = "sha256:" + hashlib.sha256(uslm_bytes).hexdigest()
    if digest != coordinate.digest:
        raise ValueError(
            f"{STRUCTURED_SOURCE_DIGEST_RULE_ID}: coordinate digest {coordinate.digest} "
            f"does not match bytes {digest}"
        )
    document = parse_uslm_title_document(
        uslm_bytes,
        title=title,
        year=coordinate.release_label,
        locator=coordinate.source_locator,
    )
    structural: dict[str, tuple[UscSubsectionNode, ...]] = {}
    findings: list[StructuredFinding] = []
    for section in document.sections:
        nodes, raw_findings = split_uslm_subsections(section, uslm_bytes)
        structural[section.section] = nodes
        findings.extend(
            StructuredFinding(
                rule_id=str(finding.get("rule_id", STRUCTURED_IR_CONVERSION_RULE_ID)),
                message=str(finding.get("reason", "USLM structural finding")),
                section_key=f"{title}:{section.section}",
                detail={key: value for key, value in finding.items() if key != "reason"},
            )
            for finding in raw_findings
        )
    state = source_document_to_ir(
        document,
        structural_nodes_by_section=structural,
        source_digest=digest,
    )
    return UscStructuredState(
        statute=state.statute,
        source_document=state.source_document,
        source_digest=state.source_digest,
        findings=(*state.findings, *findings),
    )


def structured_state_from_archive(
    archive: UsArchiveReader,
    *,
    coordinate: ReleasePointCoordinate,
    title: int,
) -> UscStructuredState:
    """Read a coordinate's exact bytes and convert them to structured state."""

    data = archive.get(coordinate.source_locator)
    if data is None:
        raise ValueError(
            f"{STRUCTURED_SOURCE_UNAVAILABLE_RULE_ID}: {coordinate.source_locator}"
        )
    return uslm_bytes_to_structured_state(data, title=title, coordinate=coordinate)


def _tree_path_for_address(state: IRNode, address: LegalAddress) -> TreePath:
    if len(address.path) < 2 or address.path[0][0] != "title":
        raise ValueError(
            f"{STRUCTURED_TARGET_TITLE_RULE_ID}: US structured target must carry "
            "an explicit title/section address"
        )
    if address.path[0][1] != (state.label or ""):
        raise ValueError(
            f"{STRUCTURED_TARGET_TITLE_RULE_ID}: target title {address.path[0][1]!r} "
            f"does not match state title {state.label!r}"
        )
    return tuple((kind, label) for kind, label in address.path[1:])


def _replace_text(node: IRNode, text: str) -> IRNode:
    return IRNode(kind=node.kind, label=node.label, text=text, attrs=node.attrs, children=node.children)


def _apply_text_patch(node: IRNode, operation: LegalOperation) -> IRNode:
    patch = operation.text_patch
    if patch is None:
        raise ValueError(f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: text patch carrier is absent")
    selector = patch.selector
    if selector.end_match_text:
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: bounded end selectors are not in "
            "the Stage 2 pilot"
        )
    replacement = patch.replacement or ""
    text = node.text
    positions: list[int] = []
    start = 0
    while True:
        found = text.find(selector.match_text, start)
        if found < 0:
            break
        positions.append(found)
        start = found + len(selector.match_text)
    if not positions:
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: match text is absent from target node"
        )
    if selector.occurrence_mode == "Last":
        selected = positions[-1]
        return _replace_text(
            node,
            text[:selected] + replacement + text[selected + len(selector.match_text) :],
        )
    if selector.occurrence == -1:
        return _replace_text(node, text.replace(selector.match_text, replacement))
    occurrence = selector.occurrence
    if occurrence >= len(positions):
        raise ValueError(
            f"{STRUCTURED_TEXT_SELECTOR_RULE_ID}: occurrence {occurrence} is absent "
            f"from {len(positions)} matches"
        )
    selected = positions[occurrence]
    return _replace_text(
        node,
        text[:selected] + replacement + text[selected + len(selector.match_text) :],
    )


def _outcome_result(
    outcome: WriteOutcome,
    *,
    migration_rule_ids: tuple[str, ...] = (),
    recovery_rule_ids: tuple[str, ...] = (),
    landed_primary_path: TreePath | None = None,
) -> StructuredApplyResult:
    receipt = outcome.receipt
    if migration_rule_ids or recovery_rule_ids or landed_primary_path is not None:
        receipt = dataclass_replace(
            receipt,
            migration_rule_ids=(*receipt.migration_rule_ids, *migration_rule_ids),
            recovery_rule_ids=(*receipt.recovery_rule_ids, *recovery_rule_ids),
            landed_primary_path=landed_primary_path or receipt.landed_primary_path,
        )
    return StructuredApplyResult(
        state=outcome.tree,
        status=StructuredApplyStatus.APPLIED,
        receipt=receipt,
        audit_status=outcome.audit.audit_status,
    )


def _refused(state: IRNode, rule_id: str, message: str, *, section_key: str = "") -> StructuredApplyResult:
    return StructuredApplyResult(
        state=state,
        status=StructuredApplyStatus.REFUSED,
        finding=StructuredFinding(rule_id=rule_id, message=message, section_key=section_key),
    )


def _renamed_node(node: IRNode, label: str) -> IRNode:
    return IRNode(
        kind=node.kind,
        label=label,
        text=node.text,
        attrs=node.attrs,
        children=node.children,
    )


def _path_is_occupied(state: IRNode, path: TreePath) -> bool:
    return resolve(state, path) is not None


def _insert_operation(
    state: IRNode,
    operation: LegalOperation,
    path: TreePath,
) -> StructuredApplyResult:
    payload = operation.payload
    if payload is None:
        return _refused(
            state,
            STRUCTURED_UNSUPPORTED_ACTION_RULE_ID,
            f"{STRUCTURED_UNSUPPORTED_ACTION_RULE_ID}: insert payload is absent",
            section_key=str(operation.target),
        )
    if not path:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert target path is empty",
            section_key=str(operation.target),
        )
    parent_path = path[:-1]
    target_kind, target_label = path[-1]
    if target_kind != payload.kind.value:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: payload kind {payload.kind.value!r} "
            f"does not match target kind {target_kind!r}",
            section_key=str(operation.target),
        )
    try:
        resolve_required(state, parent_path)
    except MissingPathError as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert parent is absent: {exc}",
            section_key=str(operation.target),
        )
    if _path_is_occupied(state, path):
        return _refused(
            state,
            STRUCTURED_OCCUPIED_DESTINATION_RULE_ID,
            f"{STRUCTURED_OCCUPIED_DESTINATION_RULE_ID}: destination {path!r} is occupied",
            section_key=str(operation.target),
        )
    if operation.anchor is not None:
        try:
            anchor_path = _tree_path_for_address(state, operation.anchor)
            resolve_required(state, anchor_path)
        except (ValueError, MissingPathError) as exc:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert anchor is unresolved: {exc}",
                section_key=str(operation.target),
            )
        if anchor_path[:-1] != parent_path or anchor_path[-1][0] != target_kind:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: anchor and destination do not "
                "share an exact sibling parent",
                section_key=str(operation.target),
            )
    try:
        if operation.anchor is not None:
            before = "before" in (operation.witness_rule_id or "")
            outcome = insert_relative_witnessed(
                state,
                parent_path,
                operation.anchor.path[-1][1],
                payload,
                before=before,
                op_id=operation.op_id,
                helper="us_structured_state.apply.insert_relative",
            )
        else:
            outcome = insert_sorted_witnessed(
                state,
                parent_path,
                payload,
                op_id=operation.op_id,
                helper="us_structured_state.apply.insert",
            )
    except (MissingPathError, ValueError) as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: insert was not admitted: {exc}",
            section_key=str(operation.target),
        )
    return _outcome_result(outcome, landed_primary_path=path)


def _renumber_operation(
    state: IRNode,
    operation: LegalOperation,
    path: TreePath,
) -> StructuredApplyResult:
    if operation.destination is None:
        return _refused(
            state,
            STRUCTURED_MIGRATION_RULE_ID,
            f"{STRUCTURED_MIGRATION_RULE_ID}: renumber destination is absent",
            section_key=str(operation.target),
        )
    try:
        destination = _tree_path_for_address(state, operation.destination)
        source = resolve_required(state, path)
    except (ValueError, MissingPathError) as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: renumber source/destination unresolved: {exc}",
            section_key=str(operation.target),
        )
    if destination[:-1] != path[:-1] or destination[-1][0] != path[-1][0]:
        return _refused(
            state,
            STRUCTURED_MIGRATION_RULE_ID,
            f"{STRUCTURED_MIGRATION_RULE_ID}: only same-parent relabels are admitted",
            section_key=str(operation.target),
        )
    if destination != path and _path_is_occupied(state, destination):
        return _refused(
            state,
            STRUCTURED_OCCUPIED_DESTINATION_RULE_ID,
            f"{STRUCTURED_OCCUPIED_DESTINATION_RULE_ID}: renumber destination {destination!r} is occupied",
            section_key=str(operation.target),
        )
    assert source is not None
    outcome = replace_at_witnessed(
        state,
        path,
        _renamed_node(source, destination[-1][1]),
        op_id=operation.op_id,
        helper="us_structured_state.apply.renumber",
    )
    return _outcome_result(
        outcome,
        migration_rule_ids=(STRUCTURED_MIGRATION_RULE_ID,),
        landed_primary_path=destination,
    )


def _move_operation(
    state: IRNode,
    operation: LegalOperation,
    path: TreePath,
) -> StructuredApplyResult:
    if operation.destination is None:
        return _refused(
            state,
            STRUCTURED_MOVE_RULE_ID,
            f"{STRUCTURED_MOVE_RULE_ID}: move destination is absent",
            section_key=str(operation.target),
        )
    try:
        destination = _tree_path_for_address(state, operation.destination)
        resolve_required(state, destination[:-1])
        resolve_required(state, path)
    except (ValueError, MissingPathError) as exc:
        return _refused(
            state,
            STRUCTURED_TARGET_MISSING_RULE_ID,
            f"{STRUCTURED_TARGET_MISSING_RULE_ID}: move source/destination unresolved: {exc}",
            section_key=str(operation.target),
        )
    if destination[-1][0] != path[-1][0]:
        return _refused(
            state,
            STRUCTURED_MOVE_RULE_ID,
            f"{STRUCTURED_MOVE_RULE_ID}: move destination kind differs from source",
            section_key=str(operation.target),
        )
    try:
        outcome = move_at_witnessed(
            state,
            path,
            destination[:-1],
            destination_label=destination[-1][1],
            op_id=operation.op_id,
            helper="us_structured_state.apply.move",
        )
    except (MissingPathError, ValueError) as exc:
        rule_id = (
            STRUCTURED_OCCUPIED_DESTINATION_RULE_ID
            if "occupied" in str(exc)
            else STRUCTURED_MOVE_RULE_ID
        )
        return _refused(state, rule_id, f"{rule_id}: {exc}", section_key=str(operation.target))
    return _outcome_result(
        outcome,
        migration_rule_ids=(STRUCTURED_MOVE_RULE_ID,),
        landed_primary_path=destination,
    )


def apply_us_structured_operation(state: IRNode, operation: LegalOperation) -> StructuredApplyResult:
    """Apply one supported operation through core ``tree_ops``.

    The pilot supports typed replace, repeal, insert, renumber, move, and text-patch operations.  Every
    mutation returns the core receipt/audit pair; unsupported or unresolved
    operations remain visible as typed refusals.
    """

    try:
        path = _tree_path_for_address(state, operation.target)
    except ValueError as exc:
        return _refused(state, STRUCTURED_TARGET_TITLE_RULE_ID, str(exc))
    target: IRNode | None = None
    if operation.action is StructuralAction.INSERT:
        try:
            resolve_required(state, path[:-1])
        except MissingPathError as exc:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: {exc}",
                section_key=str(operation.target),
            )
    else:
        try:
            target = resolve_required(state, path)
        except MissingPathError as exc:
            return _refused(
                state,
                STRUCTURED_TARGET_MISSING_RULE_ID,
                f"{STRUCTURED_TARGET_MISSING_RULE_ID}: {exc}",
                section_key=str(operation.target),
            )

    if operation.action is StructuralAction.INSERT:
        return _insert_operation(state, operation, path)
    if operation.action is StructuralAction.RENUMBER:
        return _renumber_operation(state, operation, path)
    if operation.action is StructuralAction.MOVE:
        return _move_operation(state, operation, path)

    if operation.action is StructuralAction.REPLACE:
        if operation.payload is None:
            return _refused(
                state,
                STRUCTURED_UNSUPPORTED_ACTION_RULE_ID,
                "replace operation has no typed payload",
                section_key=str(operation.target),
            )
        return _outcome_result(
            replace_at_witnessed(
                state,
                path,
                operation.payload,
                op_id=operation.op_id,
                helper="us_structured_state.apply.replace",
            )
        )
    if operation.action is StructuralAction.REPEAL:
        return _outcome_result(
            remove_at_witnessed(
                state,
                path,
                op_id=operation.op_id,
                helper="us_structured_state.apply.repeal",
            )
        )
    if operation.action is StructuralAction.TEXT_PATCH:
        try:
            assert target is not None
            replacement = _apply_text_patch(target, operation)
        except ValueError as exc:
            return _refused(
                state,
                STRUCTURED_TEXT_SELECTOR_RULE_ID,
                str(exc),
                section_key=str(operation.target),
            )
        return _outcome_result(
            replace_at_witnessed(
                state,
                path,
                replacement,
                op_id=operation.op_id,
                helper="us_structured_state.apply.text_patch",
            )
        )
    return _refused(
        state,
        STRUCTURED_UNSUPPORTED_ACTION_RULE_ID,
        f"{STRUCTURED_UNSUPPORTED_ACTION_RULE_ID}: action {operation.action.value!r} "
        "is outside the Stage 2 pilot",
        section_key=str(operation.target),
    )


def apply_us_structured_operations(
    state: IRNode,
    operations: Sequence[LegalOperation],
    *,
    dependencies: Sequence[StructuredDependency] = (),
) -> StructuredBatchResult:
    """Apply a source-ordered batch while enforcing proved predecessor edges.

    The function never topologically reorders a caller's source stream.  A
    successor presented before its witnessed predecessor is refused and remains
    in the result account; this preserves the distinction between a source-order
    dependency and Python/list iteration order.
    """

    by_successor: dict[str, tuple[StructuredDependency, ...]] = {}
    known_ids = {operation.op_id for operation in operations}
    for dependency in dependencies:
        if dependency.predecessor_op_id == dependency.successor_op_id:
            raise ValueError(f"{STRUCTURED_DEPENDENCY_RULE_ID}: self dependency")
        if dependency.successor_op_id not in known_ids:
            raise ValueError(
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: dependency successor "
                f"{dependency.successor_op_id!r} is not in the batch"
            )
        by_successor[dependency.successor_op_id] = (
            *by_successor.get(dependency.successor_op_id, ()),
            dependency,
        )

    current = state
    results: list[StructuredApplyResult] = []
    applied_ids: set[str] = set()
    for operation in operations:
        blockers = tuple(
            dependency
            for dependency in by_successor.get(operation.op_id, ())
            if dependency.predecessor_op_id not in applied_ids
        )
        if blockers:
            result = _refused(
                current,
                STRUCTURED_DEPENDENCY_RULE_ID,
                f"{STRUCTURED_DEPENDENCY_RULE_ID}: predecessor(s) "
                + ", ".join(
                    dependency.predecessor_op_id for dependency in blockers
                )
                + " must land before successor",
                section_key=str(operation.target),
            )
        else:
            result = apply_us_structured_operation(current, operation)
            if result.applied:
                current = result.state
                applied_ids.add(operation.op_id)
        results.append(result)
    return StructuredBatchResult(
        state=current,
        results=tuple(results),
        dependencies=tuple(dependencies),
    )
