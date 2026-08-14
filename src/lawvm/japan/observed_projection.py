"""Source-node reversibility audit for the observed Japanese XML rail.

Observed lowering intentionally projects document metadata and the
``MainProvision`` container out of the portable IR.  This module makes those
omissions explicit and checks every other source path against the IR attrs
carried by :mod:`lawvm.japan.observed_lowering`.  It is a comparison/evidence
surface only; it never grants replay authority.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import ClassVar

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.law_xml import JPLawDocument, JPXmlNode


@dataclass(frozen=True, slots=True)
class JPObservedProjectionAudit:
    """Closed source-path account for one observed XML → IR projection."""

    source_node_count: int
    emitted_node_count: int
    declared_omitted_paths: tuple[tuple[int, ...], ...]
    missing_paths: tuple[tuple[int, ...], ...]
    unexpected_paths: tuple[tuple[int, ...], ...]
    duplicate_emitted_paths: tuple[tuple[int, ...], ...]
    omitted_rules: tuple[tuple[tuple[int, ...], str], ...]
    replay_authorized: ClassVar[bool] = False

    @property
    def complete(self) -> bool:
        return not (
            self.missing_paths
            or self.unexpected_paths
            or self.duplicate_emitted_paths
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "source_node_count": self.source_node_count,
            "emitted_node_count": self.emitted_node_count,
            "declared_omitted_paths": [list(path) for path in self.declared_omitted_paths],
            "missing_paths": [list(path) for path in self.missing_paths],
            "unexpected_paths": [list(path) for path in self.unexpected_paths],
            "duplicate_emitted_paths": [
                list(path) for path in self.duplicate_emitted_paths
            ],
            "omitted_rules": [
                {"path": list(path), "rule_id": rule_id}
                for path, rule_id in self.omitted_rules
            ],
            "complete": self.complete,
            "replay_authorized": False,
        }


def audit_observed_projection(
    document: JPLawDocument,
    statute: IRStatute,
) -> StageResult[JPObservedProjectionAudit]:
    """Check source paths against the IR's source-path projection attrs.

    The audit admits only the two explicit projection families currently owned
    by the observed rail: document/root metadata and ``MainProvision``
    flattening.  A newly omitted container therefore becomes a residual until
    its rule is named and tested.
    """

    source_paths: set[tuple[int, ...]] = set()
    omitted_paths: set[tuple[int, ...]] = set()
    omitted_rules: dict[tuple[int, ...], str] = {}

    def visit_source(node: JPXmlNode, *, omitted: bool = False, rule_id: str = "") -> None:
        source_paths.add(node.source_path)
        if omitted:
            omitted_paths.add(node.source_path)
            omitted_rules[node.source_path] = rule_id
        for child in node.children:
            visit_source(child, omitted=omitted, rule_id=rule_id)

    def account_source(node: JPXmlNode) -> None:
        source_paths.add(node.source_path)
        for child in node.children:
            account_source(child)

    account_source(document.root)
    omitted_paths.add(document.root.source_path)
    omitted_rules[document.root.source_path] = "japan.observed.document_root_metadata.v1"
    law_bodies = tuple(
        item for item in document.root.children if item.role == "law_body"
    )
    law_body = law_bodies[0] if law_bodies else None
    for child in document.root.children:
        if child is not law_body:
            if child.role == "law_body":
                # A second LawBody is a competing legal container, not root
                # metadata.  Leave its paths unowned so the audit reports the
                # entire subtree as missing instead of laundering it through
                # the metadata projection rule.
                continue
            visit_source(
                child,
                omitted=True,
                rule_id="japan.observed.root_metadata_projection.v1",
            )
    main_provisions = (
        tuple(child for child in law_body.children if child.role == "main_provision")
        if law_body is not None
        else ()
    )
    if len(main_provisions) == 1:
        main = main_provisions[0]
        omitted_paths.add(main.source_path)
        omitted_rules[main.source_path] = "japan.observed.main_provision_flatten.v1"

    emitted_paths: list[tuple[int, ...]] = []

    def visit_ir(node: IRNode) -> None:
        raw_path = node.attrs.get("jp_source_path")
        if isinstance(raw_path, tuple) and all(type(item) is int for item in raw_path):
            emitted_paths.append(raw_path)
        for child in node.children:
            visit_ir(child)

    visit_ir(statute.body)
    for supplement in statute.supplements:
        visit_ir(supplement)

    emitted_set = set(emitted_paths)
    # ``emitted_paths.count`` inside the path loop made this audit quadratic
    # in large observed XML trees.  Keep the same duplicate-path evidence but
    # aggregate occurrences once; this is a representation/performance fix,
    # not a change to projection ownership or replay authority.
    emitted_counts = Counter(emitted_paths)
    duplicates = tuple(sorted(path for path, count in emitted_counts.items() if count > 1))
    missing = tuple(sorted(source_paths - omitted_paths - emitted_set))
    unexpected = tuple(sorted(emitted_set - source_paths))
    residuals: list[Residual] = []
    if len(law_bodies) > 1:
        residuals.append(
            Residual(
                kind="japan_observed_projection_multiple_law_body",
                reason=(
                    "the XML root contains multiple LawBody containers; observed "
                    "lowering owns only the first and cannot choose a legal-state "
                    "ordering for the competing container"
                ),
                scope=document.law_id,
                source_unit_id=document.source_locator,
                text=" ".join(node.surface_text for node in law_bodies[1:])[:400],
                blocking=True,
            )
        )
    for path in missing:
        residuals.append(
            Residual(
                kind="japan_observed_projection_source_node_missing",
                reason=(
                    "a source XML node has no emitted IR source path and is not "
                    "covered by a named projection rule"
                ),
                scope=document.law_id,
                source_unit_id=document.source_locator,
                text="/".join(str(item) for item in path),
                blocking=True,
            )
        )
    for path in unexpected:
        residuals.append(
            Residual(
                kind="japan_observed_projection_unexpected_source_path",
                reason="IR carries a source path absent from the parsed XML document",
                scope=document.law_id,
                source_unit_id=document.source_locator,
                text="/".join(str(item) for item in path),
                blocking=True,
            )
        )
    for path in duplicates:
        residuals.append(
            Residual(
                kind="japan_observed_projection_duplicate_source_path",
                reason="more than one emitted IR node claims one XML source path",
                scope=document.law_id,
                source_unit_id=document.source_locator,
                text="/".join(str(item) for item in path),
                blocking=True,
            )
        )
    audit = JPObservedProjectionAudit(
        source_node_count=len(source_paths),
        emitted_node_count=len(emitted_paths),
        declared_omitted_paths=tuple(sorted(omitted_paths)),
        missing_paths=missing,
        unexpected_paths=unexpected,
        duplicate_emitted_paths=duplicates,
        omitted_rules=tuple(sorted(omitted_rules.items())),
    )
    return StageResult(
        value=audit,
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_observed_source_paths",
            total=len(source_paths),
            owned=len(source_paths) - len(missing) - len(unexpected) - len(duplicates),
            residual=len(residuals),
            totality_claimed=True,
        ),
    )


__all__ = ["JPObservedProjectionAudit", "audit_observed_projection"]
