"""Proof-carrying observations for Japanese four-bound range shifts.

The Japanese ``改め文`` family can rename an inclusive range of sibling
provisions in one sentence.  A range is not a single ``LegalOperation``:
renaming ``8..10`` to ``9..11`` has occupied intermediate destinations and
therefore needs an atomic migration contract before replay may consume it.
This module owns the first, deliberately observation-only, gate.  It proves
the typed shape, source coverage, and destination occupancy against one IR
snapshot; it does not mint operations or authorize replay.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar, Literal

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.core import tree_ops
from lawvm.japan.amendment_ast import (
    JPAmendmentClause,
    JPRangeMigrationPayload,
    JPStructuralReference,
)
from lawvm.japan.target_resolution import JPQuoteResolution


JAPAN_RANGE_EXPANSION_RULE_ID = "japan.range_shift.expansion_observation.v1"
JPRangeExpansionStatus = Literal["eligible", "blocked"]


@dataclass(frozen=True, slots=True)
class JPRangeExpansionStep:
    """One source-to-destination pair in a validated range candidate."""

    source_address: LegalAddress
    destination_address: LegalAddress

    def __post_init__(self) -> None:
        if type(self.source_address) is not LegalAddress:
            raise TypeError("source_address must be exactly LegalAddress")
        if type(self.destination_address) is not LegalAddress:
            raise TypeError("destination_address must be exactly LegalAddress")

    def as_dict(self) -> dict[str, object]:
        return {
            "source_address": _address_dict(self.source_address),
            "destination_address": _address_dict(self.destination_address),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPRangeExpansionProof:
    """Observation account for one range-shift clause.

    ``eligible`` means only that the current IR snapshot supplies the exact
    sibling preimage and that destinations outside the source interval are
    vacant.  It is intentionally insufficient for replay: the eventual
    implementation must add one atomic migration operation (or an equivalent
    core range seam) and a timeline witness for the entire step set.
    """

    clause_id: str
    status: JPRangeExpansionStatus
    steps: tuple[JPRangeExpansionStep, ...] = ()
    reason_code: str = ""
    rule_id: str = JAPAN_RANGE_EXPANSION_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.clause_id) is not str or not self.clause_id.strip():
            raise ValueError("clause_id must be non-empty text")
        if self.status not in {"eligible", "blocked"}:
            raise ValueError("status must be eligible or blocked")
        object.__setattr__(self, "steps", tuple(self.steps))
        if any(type(step) is not JPRangeExpansionStep for step in self.steps):
            raise TypeError("steps must contain JPRangeExpansionStep values")
        if self.status == "eligible" and not self.steps:
            raise ValueError("eligible range proof requires at least one step")
        if self.status == "blocked" and self.steps:
            raise ValueError("blocked range proof cannot carry replay-like steps")
        if type(self.reason_code) is not str:
            raise TypeError("reason_code must be text")
        if self.rule_id != JAPAN_RANGE_EXPANSION_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": "lawvm.japan.range_expansion.v1",
            "clause_id": self.clause_id,
            "status": self.status,
            "steps": [step.as_dict() for step in self.steps],
            "reason_code": self.reason_code,
            "rule_id": self.rule_id,
            "replay_authorized": self.replay_authorized,
        }


def qualify_japan_range_expansion(
    statute: IRStatute,
    clause: JPAmendmentClause,
    resolution: JPQuoteResolution,
) -> StageResult[JPRangeExpansionProof]:
    """Validate a typed four-bound range against one statute snapshot.

    The function never reads ``surface_text`` to infer bounds.  All labels and
    action family facts must already be owned by the canonical amendment AST;
    source text is carried only on any blocking residual for triage.
    """

    if type(statute) is not IRStatute:
        raise TypeError("statute must be exactly IRStatute")
    if type(clause) is not JPAmendmentClause:
        raise TypeError("clause must be exactly JPAmendmentClause")
    if type(resolution) is not JPQuoteResolution:
        raise TypeError("resolution must be exactly JPQuoteResolution")
    payload = clause.payload
    if clause.family != "range_shift" or clause.action != "range_shift":
        return _blocked(
            clause,
            "japan_range_expansion_wrong_family",
            "range expansion requires the typed range_shift family",
        )
    if not isinstance(payload, JPRangeMigrationPayload):
        return _blocked(
            clause,
            "japan_range_expansion_payload_untyped",
            "range_shift clause does not carry JPRangeMigrationPayload",
        )
    target = resolution.target_address
    if resolution.status != "resolved" or target is None:
        return _blocked(
            clause,
            "japan_range_expansion_target_unresolved",
            "range expansion requires one resolved from-start target",
        )
    if target.root not in {None, "body"}:
        return _blocked(
            clause,
            "japan_range_expansion_compartment_unresolved",
            "range expansion currently owns the body compartment only",
        )

    bounds = (payload.from_start, payload.from_end, payload.to_start, payload.to_end)
    if len({reference.level for reference in bounds}) != 1:
        return _blocked(
            clause,
            "japan_range_expansion_level_mismatch",
            "all four range bounds must name the same structural level",
        )
    labels = tuple(_simple_label(reference) for reference in bounds)
    if any(label is None for label in labels):
        return _blocked(
            clause,
            "japan_range_expansion_label_unresolved",
            "range bounds require simple positive numeric labels",
        )
    from_start, from_end, to_start, to_end = (
        value for value in labels if value is not None
    )
    source_width = from_end - from_start + 1
    destination_width = to_end - to_start + 1
    if from_start > from_end or to_start > to_end:
        return _blocked(
            clause,
            "japan_range_expansion_bounds_reversed",
            "range start must not follow range end",
        )
    if source_width != destination_width:
        return _blocked(
            clause,
            "japan_range_expansion_width_mismatch",
            "source and destination ranges must have equal inclusive width",
        )
    target_kind = _kind_for_level(payload.from_start.level)
    if target_kind is None or not target.path or target.path[-1][0] != target_kind:
        return _blocked(
            clause,
            "japan_range_expansion_target_level_mismatch",
            "resolved target kind does not match the typed range level",
        )
    if target.path[-1][1] != str(from_start):
        return _blocked(
            clause,
            "japan_range_expansion_from_start_mismatch",
            "resolved target is not the typed from-start bound",
        )

    parent_path = target.path[:-1]
    root = statute.body
    parent = tree_ops.resolve(root, parent_path)
    if parent is None:
        return _blocked(
            clause,
            "japan_range_expansion_parent_missing",
            "range parent does not resolve in the current statute snapshot",
        )
    source_paths = tuple(
        LegalAddress(path=parent_path + ((target_kind, str(label)),), root=target.root)
        for label in range(from_start, from_end + 1)
    )
    destination_paths = tuple(
        LegalAddress(path=parent_path + ((target_kind, str(label)),), root=target.root)
        for label in range(to_start, to_end + 1)
    )
    for address in source_paths:
        if _unique_child(parent, target_kind, address.path[-1][1]) is None:
            return _blocked(
                clause,
                "japan_range_expansion_source_gap",
                "one or more source range provisions are absent or duplicated",
            )
    source_set = {address.path for address in source_paths}
    for address in destination_paths:
        if address.path in source_set:
            continue
        if _unique_child(parent, target_kind, address.path[-1][1]) is not None:
            return _blocked(
                clause,
                "japan_range_expansion_destination_occupied",
                "a destination outside the source interval is already occupied",
            )
    proof = JPRangeExpansionProof(
        clause_id=clause.clause_id,
        status="eligible",
        steps=tuple(
            JPRangeExpansionStep(source_address=source, destination_address=destination)
            for source, destination in zip(source_paths, destination_paths, strict=True)
        ),
        reason_code="japan_range_expansion_shape_and_occupancy_proven",
    )
    return StageResult(
        value=proof,
        coverage=CoverageCertificate(
            unit="japan_range_expansion_candidates",
            total=1,
            owned=1,
            totality_claimed=True,
        ),
    )


def _simple_label(reference: JPStructuralReference) -> int | None:
    label = reference.label
    if type(label) is not str or not label.isascii() or not label.isdigit():
        return None
    value = int(label)
    return value if value > 0 else None


def _kind_for_level(level: str) -> str | None:
    return {
        "part": "part",
        "chapter": "chapter",
        "division": "division",
        "subdivision": "subdivision",
        "subdivision_item": "hcontainer",
        "appendix_table": "table",
        "appendix_figure": "appendix",
        "appendix_document": "appendix",
        "article": "section",
        "paragraph": "subsection",
        "item": "item",
    }.get(level)


def _unique_child(parent: IRNode, kind: str, label: str) -> IRNode | None:
    matches = tuple(
        child
        for child in parent.children
        if str(child.kind) == kind and (child.label or "") == label
    )
    return matches[0] if len(matches) == 1 else None


def _blocked(
    clause: JPAmendmentClause, kind: str, reason: str
) -> StageResult[JPRangeExpansionProof]:
    residual = Residual(
        kind=kind,
        reason=reason,
        scope=clause.clause_id,
        source_unit_id=clause.source_unit_id,
        char_start=clause.source_span.char_start,
        char_end=clause.source_span.char_end,
        text=clause.surface_text[:400],
        blocking=True,
    )
    return StageResult(
        value=JPRangeExpansionProof(
            clause_id=clause.clause_id,
            status="blocked",
            reason_code=kind,
        ),
        residuals=(residual,),
        coverage=CoverageCertificate(
            unit="japan_range_expansion_candidates",
            total=1,
            residual=1,
            totality_claimed=True,
        ),
    )


def _address_dict(address: LegalAddress) -> dict[str, object]:
    return {
        "root": address.root,
        "path": [[kind, label] for kind, label in address.path],
    }


__all__ = [
    "JAPAN_RANGE_EXPANSION_RULE_ID",
    "JPRangeExpansionProof",
    "JPRangeExpansionStatus",
    "JPRangeExpansionStep",
    "qualify_japan_range_expansion",
]
