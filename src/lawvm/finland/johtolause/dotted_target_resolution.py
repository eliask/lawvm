"""Source-structure proof for Finnish dotted ``kohta`` references.

The clause grammar deliberately does not guess what a dotted descriptor such as
``3.3.2. kohta`` means.  This module is the narrow FI frontend seam that may
promote one such descriptor only when the current source IR contains a unique
subsection/paragraph/subparagraph chain at exactly that coordinate.  It is not
a second prose parser and it does not search rendered or oracle text.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal, Sequence

from lawvm.core.ir import IRNode, LegalAddress, LegalOperation
from lawvm.core.parse_witness import ParseWitness
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.tree_ops import normalized_label_key
from lawvm.finland.helpers import canonical_fi_clause_label
from lawvm.finland.johtolause.dotted_coordinate import DottedProvisionCoordinate
from lawvm.finland.johtolause.surface_model import VerbKind
from lawvm.finland.johtolause.surface_resolve import (
    ResolvedDescendantCoordination,
    ResolvedNode,
    ResolvedScopeBlock,
    ResolvedSurfaceClause,
    ResolvedTargetRef,
)


DOTTED_SOURCE_PROOF_RULE_ID = "fi.johtolause.dotted_subprovision_source_proof.v1"
DOTTED_SOURCE_PROOF_FINDING_KIND = "FI.DOTTED_SUBPROVISION_SOURCE_PROOF"
DOTTED_SOURCE_PROOF_BLOCKED_FINDING_KIND = "FI.DOTTED_SUBPROVISION_SOURCE_PROOF_BLOCKED"


@dataclass(frozen=True, slots=True)
class DottedSourceResolution:
    """One typed verdict for a parser-owned dotted target."""

    status: Literal["proved", "missing", "ambiguous", "unsupported_action"]
    target: ResolvedTargetRef
    coordinate: DottedProvisionCoordinate
    host_path: tuple[tuple[str, str], ...]
    resolved_path: tuple[tuple[str, str], ...] = ()
    matched_eids: tuple[str, ...] = ()
    reason_code: str = ""

    @property
    def proved(self) -> bool:
        return self.status == "proved" and bool(self.resolved_path)

    def as_detail(self, *, source_excerpt: str) -> dict[str, object]:
        """Project this evidence record onto a finding detail mapping."""

        witness = self.target.surface_witness
        return {
            "rule_id": DOTTED_SOURCE_PROOF_RULE_ID,
            "status": self.status,
            "reason_code": self.reason_code,
            "host_target": str(LegalAddress(path=self.host_path)),
            "coordinate": self.coordinate.text,
            "resolved_target": str(LegalAddress(path=self.resolved_path))
            if self.resolved_path
            else "",
            "matched_eids": list(self.matched_eids),
            "source_span": witness.source_span if witness is not None else None,
            "source_excerpt": source_excerpt[:400],
        }


@dataclass(frozen=True, slots=True)
class DottedSourceResolutionBatch:
    """All dotted-target verdicts and the executable operations they proved."""

    resolutions: tuple[DottedSourceResolution, ...] = ()
    operations: tuple[LegalOperation, ...] = ()


def _node_kind(node: IRNode) -> str:
    return node.kind.value if isinstance(node.kind, IRNodeKind) else str(node.kind)


def _walk(
    node: IRNode,
    path: tuple[tuple[str, str], ...],
) -> tuple[tuple[tuple[tuple[str, str], ...], IRNode], ...]:
    """Return labeled IR nodes with their source-tree paths."""

    rows: list[tuple[tuple[tuple[str, str], ...], IRNode]] = []
    for child in node.children:
        child_path = path + ((_node_kind(child), child.label or ""),)
        rows.append((child_path, child))
        rows.extend(_walk(child, child_path))
    return tuple(rows)


def _nearest_scope(path: Sequence[tuple[str, str]], kind: str) -> str:
    return next((label for path_kind, label in reversed(path) if path_kind == kind), "")


def _section_candidates(
    root: IRNode,
    *,
    section_label: str,
    chapter: str,
    part: str,
) -> tuple[tuple[tuple[tuple[str, str], ...], IRNode], ...]:
    section_norm = normalized_label_key(section_label)
    chapter_norm = normalized_label_key(chapter) if chapter else ""
    part_norm = normalized_label_key(part) if part else ""
    matches: list[tuple[tuple[tuple[str, str], ...], IRNode]] = []
    for path, node in _walk(root, ()):
        if _node_kind(node) != "section" or normalized_label_key(node.label) != section_norm:
            continue
        if chapter_norm and normalized_label_key(_nearest_scope(path, "chapter")) != chapter_norm:
            continue
        if part_norm and normalized_label_key(_nearest_scope(path, "part")) != part_norm:
            continue
        matches.append((path, node))
    return tuple(matches)


def _child_matches(node: IRNode, kind: str, label: int) -> tuple[IRNode, ...]:
    wanted = str(label)
    return tuple(
        child
        for child in node.children
        if _node_kind(child) == kind and normalized_label_key(child.label) == wanted
    )


def _host_address(target: ResolvedTargetRef) -> LegalAddress:
    path: list[tuple[str, str]] = []
    if target.part:
        path.append(("part", canonical_fi_clause_label("part", target.part)))
    if target.chapter:
        path.append(("chapter", canonical_fi_clause_label("chapter", target.chapter)))
    path.append(("section", canonical_fi_clause_label("section", target.label)))
    return LegalAddress(path=tuple(path))


def _target_refs(nodes: Sequence[ResolvedNode]) -> tuple[ResolvedTargetRef, ...]:
    """Flatten resolved scope/coordination nodes without losing dotted arms."""

    out: list[ResolvedTargetRef] = []
    for node in nodes:
        if isinstance(node, ResolvedTargetRef):
            out.append(node)
        elif isinstance(node, ResolvedScopeBlock):
            out.extend(_target_refs(node.targets))
        elif isinstance(node, ResolvedDescendantCoordination):
            out.append(node.base)
            out.extend(
                replace(node.base, sub_refs=(arm,))
                for arm in node.arms
                if arm.dotted_coordinate is not None
            )
    return tuple(out)


def _resolve_one(
    target: ResolvedTargetRef,
    *,
    action: StructuralAction,
    root: IRNode,
) -> DottedSourceResolution | None:
    dotted = tuple(
        sr.dotted_coordinate
        for sr in target.sub_refs
        if sr.dotted_coordinate is not None
    )
    if not dotted:
        return None
    # Multiple dotted arms are independently source-owned only when each arm is
    # unique.  The caller emits one operation per arm; a target with a mixture of
    # dotted and ordinary arms remains owned by the ordinary parser for the latter.
    coordinate = dotted[0]
    host = _host_address(target)
    if len(dotted) != 1:
        return DottedSourceResolution(
            status="ambiguous",
            target=target,
            coordinate=coordinate,
            host_path=host.path,
            reason_code="MULTIPLE_DOTTED_COORDINATES_ON_ONE_TARGET",
        )
    if len(coordinate.parts) > 3:
        return DottedSourceResolution(
            status="unsupported_action",
            target=target,
            coordinate=coordinate,
            host_path=host.path,
            reason_code="DOTTED_COORDINATE_DEPTH_UNSUPPORTED",
        )
    candidates = _section_candidates(
        root,
        section_label=target.label,
        chapter=target.chapter,
        part=target.part,
    )
    if len(candidates) != 1:
        return DottedSourceResolution(
            status="ambiguous" if len(candidates) > 1 else "missing",
            target=target,
            coordinate=coordinate,
            host_path=host.path,
            reason_code=(
                "SECTION_SOURCE_SCOPE_AMBIGUOUS"
                if len(candidates) > 1
                else "SECTION_SOURCE_NOT_FOUND"
            ),
        )
    section_path, section = candidates[0]
    path = tuple(
        (kind, label)
        for kind, label in section_path
        if kind in {"part", "chapter", "section"}
    )
    eids: list[str] = []
    current = section
    descendant_path = list(path)
    for kind, coordinate_part in zip(
        ("subsection", "paragraph", "subparagraph"), coordinate.parts, strict=False
    ):
        child_matches = _child_matches(current, kind, coordinate_part)
        if len(child_matches) != 1:
            return DottedSourceResolution(
                status="ambiguous" if len(child_matches) > 1 else "missing",
                target=target,
                coordinate=coordinate,
                host_path=host.path,
                resolved_path=tuple(descendant_path),
                reason_code=(
                    "DOTTED_COORDINATE_CHILD_AMBIGUOUS"
                    if len(child_matches) > 1
                    else "DOTTED_COORDINATE_CHILD_NOT_FOUND"
                ),
            )
        current = child_matches[0]
        child_label = current.label or str(coordinate_part)
        canonical_kind = {
            "subsection": "subsection",
            "paragraph": "item",
            "subparagraph": "subitem",
        }[kind]
        descendant_path.append((canonical_kind, child_label))
        e_id = current.attrs.get("eId")
        if isinstance(e_id, str) and e_id:
            eids.append(e_id)
    if action is not StructuralAction.REPEAL:
        return DottedSourceResolution(
            status="unsupported_action",
            target=target,
            coordinate=coordinate,
            host_path=host.path,
            resolved_path=tuple(descendant_path),
            matched_eids=tuple(eids),
            reason_code="DOTTED_SOURCE_PROOF_EXECUTOR_SUPPORTS_REPEAL_ONLY",
        )
    return DottedSourceResolution(
        status="proved",
        target=target,
        coordinate=coordinate,
        host_path=host.path,
        resolved_path=tuple(descendant_path),
        matched_eids=tuple(eids),
        reason_code="UNIQUE_SOURCE_STRUCTURE_MATCH",
    )


def resolve_dotted_subprovision_operations(
    resolved: ResolvedSurfaceClause | None,
    *,
    source_ir: IRNode,
    sequence_start: int = 0,
    operation_prefix: str = "fi_dotted_subprovision",
) -> DottedSourceResolutionBatch:
    """Prove and lower dotted targets from one resolved FI clause.

    Only exact source-structure matches for repeal are executable.  Missing,
    ambiguous, too-deep, and non-repeal shapes are returned as typed residuals.
    """

    if resolved is None:
        return DottedSourceResolutionBatch()
    resolutions: list[DottedSourceResolution] = []
    operations: list[LegalOperation] = []
    occurrence = 0
    for group in resolved.verb_groups:
        action = {
            VerbKind.KUMOTA: StructuralAction.REPEAL,
            VerbKind.MUUTTAA: StructuralAction.REPLACE,
            VerbKind.LISATA: StructuralAction.INSERT,
            VerbKind.SIIRTAA: StructuralAction.RENUMBER,
            VerbKind.META: StructuralAction.REPLACE,
        }[group.verb]
        for target in _target_refs(group.nodes):
            verdict = _resolve_one(target, action=action, root=source_ir)
            if verdict is None:
                continue
            resolutions.append(verdict)
            if not verdict.proved:
                continue
            witness = target.surface_witness
            operation_id = (
                f"{operation_prefix}_{occurrence}_"
                f"{target.label}_{verdict.coordinate.text.replace('.', '_')}"
            )
            operations.append(
                LegalOperation(
                    op_id=operation_id,
                    sequence=sequence_start + occurrence,
                    action=StructuralAction.REPEAL,
                    target=LegalAddress(path=verdict.resolved_path),
                    provenance_tags=(DOTTED_SOURCE_PROOF_RULE_ID,),
                    witness_rule_id=DOTTED_SOURCE_PROOF_RULE_ID,
                    parse_witness=(
                        None
                        if witness is None
                        else ParseWitness(
                            rule_id=DOTTED_SOURCE_PROOF_RULE_ID,
                            source_span=witness.source_span,
                        )
                    ),
                )
            )
            occurrence += 1
    return DottedSourceResolutionBatch(
        resolutions=tuple(resolutions),
        operations=tuple(operations),
    )


__all__ = [
    "DOTTED_SOURCE_PROOF_BLOCKED_FINDING_KIND",
    "DOTTED_SOURCE_PROOF_FINDING_KIND",
    "DOTTED_SOURCE_PROOF_RULE_ID",
    "DottedSourceResolution",
    "DottedSourceResolutionBatch",
    "resolve_dotted_subprovision_operations",
]
