"""Observation-only source binding for Estonia amendment operations.

This module owns source footing and operation-to-instruction accounting.  It
does not mint provision identities, select a work from a caller hint, or grant
replay authority.  A source instruction may lower to several operations; those
rows deliberately share one instruction/locator witness and are recorded as a
fan-out, not as span ambiguity.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar

from lawvm.core.ir import LegalAddress, LegalOperation, StructuralAction
from lawvm.core.provenance import SourceAnchor
from lawvm.core.provision_identity import (
    IdentityNotComputedResidual,
    OccupancyBindingStatus,
    SelectionDisposition,
)
from lawvm.core.source_locator import SourceLocator
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash


class EESourceBindingObservationError(ValueError):
    """A malformed source-binding observation."""


class EESourceLocatorDisposition(StrEnum):
    """Whether a source occurrence has a checked byte locator."""

    BOUND = "bound"
    UNRESOLVED = "unresolved"


class EETargetBindingDisposition(StrEnum):
    """Whether the source consumer proved the operation's target binding."""

    BOUND = "bound"
    UNRESOLVED = "unresolved"


class EESourceBindingDisposition(StrEnum):
    """Closed report outcomes for source binding."""

    NO_CHECKED_AMENDMENT = "no_checked_amendment"
    SOURCE_LOCATOR_UNRESOLVED = "source_locator_unresolved"
    TARGET_BINDING_UNRESOLVED = "target_binding_unresolved"
    OBSERVED = "observed"


def _text(value: str, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise EESourceBindingObservationError(f"{field_name} must be non-empty trimmed text")
    return value


def _digest(value: bytes, field_name: str) -> str:
    if type(value) is not bytes or not value:
        raise EESourceBindingObservationError(f"{field_name} must be non-empty bytes")
    return "sha256:" + hashlib.sha256(value).hexdigest()


@dataclass(frozen=True, slots=True)
class EERepealSourceBindingInput:
    """One typed repeal operation and its source-account witnesses."""

    operation: LegalOperation
    source_artifact_id: str
    source_bytes: bytes
    work_id: str
    source_instruction_id: str = ""
    source_role: str = "amendment_instruction"
    target_binding: EETargetBindingDisposition = EETargetBindingDisposition.BOUND
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.operation) is not LegalOperation:
            raise TypeError("operation must be exactly LegalOperation")
        if self.operation.action is not StructuralAction.REPEAL:
            raise EESourceBindingObservationError(
                "source binding input accepts only typed structural REPEAL operations"
            )
        _text(self.source_artifact_id, "source_artifact_id")
        if type(self.source_bytes) is not bytes or not self.source_bytes:
            raise EESourceBindingObservationError("source_bytes must be non-empty bytes")
        _text(self.work_id, "work_id")
        if self.source_instruction_id:
            _text(self.source_instruction_id, "source_instruction_id")
        _text(self.source_role, "source_role")
        if not isinstance(self.target_binding, EETargetBindingDisposition):
            raise TypeError("target_binding must be EETargetBindingDisposition")
        refs = tuple(self.evidence_refs)
        if any(type(ref) is not str or not ref.strip() for ref in refs):
            raise EESourceBindingObservationError("evidence_refs must contain non-empty text")
        if refs != tuple(sorted(set(refs))):
            raise EESourceBindingObservationError("evidence_refs must be sorted and unique")
        if self.operation.source is not None and self.operation.source.statute_id != self.source_artifact_id:
            raise EESourceBindingObservationError(
                "operation source id does not match the exact source artifact id"
            )


@dataclass(frozen=True, slots=True)
class EESourceInstructionFanout:
    """One source instruction and all operations lowered from it."""

    source_instruction_id: str
    source_revision_id: str
    operation_ids: tuple[str, ...]
    fanout_rule_id: str = "ee_instruction_lowering_fanout.v1"

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.source_instruction_id, "source_instruction_id")
        if not self.source_revision_id.startswith("sha256:"):
            raise EESourceBindingObservationError("source_revision_id must be a sha256 identifier")
        ids = tuple(self.operation_ids)
        if not ids or any(type(item) is not str or not item.strip() for item in ids):
            raise EESourceBindingObservationError("operation_ids must be non-empty text")
        if ids != tuple(sorted(set(ids))):
            raise EESourceBindingObservationError("operation_ids must be sorted and unique")
        _text(self.fanout_rule_id, "fanout_rule_id")

    @property
    def fanout_id(self) -> str:
        return leaf_hash("ee_source_instruction_fanout", self.to_canonical_dict(False))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_source_instruction_fanout.internal.v1",
            "source_instruction_id": self.source_instruction_id,
            "source_revision_id": self.source_revision_id,
            "operation_ids": list(self.operation_ids),
            "fanout_rule_id": self.fanout_rule_id,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["fanout_id"] = self.fanout_id
        return body


@dataclass(frozen=True, slots=True)
class EERepealSourceBindingRow:
    """One source-bound repeal row with identity deliberately unresolved."""

    operation_id: str
    sequence: int
    source_artifact_id: str
    source_instruction_id: str
    source_revision_id: str
    work_id: str
    source_role: str
    target: LegalAddress
    source_locator: SourceLocator | None
    locator_disposition: EESourceLocatorDisposition
    target_binding: EETargetBindingDisposition
    identity_residual: IdentityNotComputedResidual
    fanout_index: int

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _text(self.operation_id, "operation_id")
        if type(self.sequence) is not int or self.sequence < 0:
            raise EESourceBindingObservationError("sequence must be a non-negative integer")
        _text(self.source_artifact_id, "source_artifact_id")
        if not self.source_revision_id.startswith("sha256:") or len(self.source_revision_id) != 71:
            raise EESourceBindingObservationError("source_revision_id has an invalid digest")
        _text(self.source_instruction_id, "source_instruction_id")
        _text(self.work_id, "work_id")
        _text(self.source_role, "source_role")
        if type(self.target) is not LegalAddress:
            raise TypeError("target must be exactly LegalAddress")
        if not isinstance(self.locator_disposition, EESourceLocatorDisposition):
            raise TypeError("locator_disposition must be EESourceLocatorDisposition")
        if not isinstance(self.target_binding, EETargetBindingDisposition):
            raise TypeError("target_binding must be EETargetBindingDisposition")
        if self.source_locator is not None:
            if type(self.source_locator) is not SourceLocator:
                raise TypeError("source_locator must be exactly SourceLocator or None")
            if self.source_locator.source_id != self.source_artifact_id:
                raise EESourceBindingObservationError("source locator has the wrong artifact")
            if self.source_locator.version_id != self.source_revision_id:
                raise EESourceBindingObservationError("source locator has the wrong revision")
        if self.locator_disposition is EESourceLocatorDisposition.BOUND and self.source_locator is None:
            raise EESourceBindingObservationError("bound locator requires a locator witness")
        if self.locator_disposition is EESourceLocatorDisposition.UNRESOLVED and self.source_locator is not None:
            raise EESourceBindingObservationError("unresolved locator cannot carry a locator")
        if type(self.identity_residual) is not IdentityNotComputedResidual:
            raise TypeError("identity_residual must be exactly IdentityNotComputedResidual")
        if self.identity_residual.target_locator != self.target:
            raise EESourceBindingObservationError("identity residual target differs from operation target")
        if type(self.fanout_index) is not int or self.fanout_index < 0:
            raise EESourceBindingObservationError("fanout_index must be non-negative")

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            "operation_id": self.operation_id,
            "sequence": self.sequence,
            "source_artifact_id": self.source_artifact_id,
            "source_instruction_id": self.source_instruction_id,
            "source_revision_id": self.source_revision_id,
            "work_id": self.work_id,
            "source_role": self.source_role,
            "target": {
                "path": [[kind, label] for kind, label in self.target.path],
                "root": self.target.root,
            },
            "source_locator": self.source_locator.to_dict() if self.source_locator is not None else None,
            "locator_disposition": self.locator_disposition.value,
            "target_binding": self.target_binding.value,
            "identity_residual": self.identity_residual.to_projection(),
            "fanout_index": self.fanout_index,
            "replay_authorized": False,
            "authorizes_mutation": False,
        }


@dataclass(frozen=True, slots=True)
class EERepealSourceBindingReport:
    """Complete source-account observation; it never promotes identity."""

    rows: tuple[EERepealSourceBindingRow, ...]
    fanouts: tuple[EESourceInstructionFanout, ...]
    disposition: EESourceBindingDisposition
    finding_code: str
    source_witnesses: tuple[str, ...]

    replay_authorized: ClassVar[bool] = False
    authorizes_mutation: ClassVar[bool] = False

    def __post_init__(self) -> None:
        rows = tuple(self.rows)
        if any(type(row) is not EERepealSourceBindingRow for row in rows):
            raise TypeError("rows must contain exact EERepealSourceBindingRow values")
        keys = tuple((row.source_artifact_id, row.operation_id) for row in rows)
        if len(set(keys)) != len(keys) or keys != tuple(sorted(keys)):
            raise EESourceBindingObservationError("rows must have canonical unique source/operation keys")
        fanouts = tuple(self.fanouts)
        if any(type(item) is not EESourceInstructionFanout for item in fanouts):
            raise TypeError("fanouts must contain exact EESourceInstructionFanout values")
        accounted = {op_id for fanout in fanouts for op_id in fanout.operation_ids}
        if accounted != {row.operation_id for row in rows}:
            raise EESourceBindingObservationError("fanout accounting is not total")
        if not isinstance(self.disposition, EESourceBindingDisposition):
            raise TypeError("disposition must be EESourceBindingDisposition")
        _text(self.finding_code, "finding_code")
        refs = tuple(self.source_witnesses)
        if not refs or refs != tuple(sorted(set(refs))):
            raise EESourceBindingObservationError("source_witnesses must be sorted and non-empty")

    @property
    def stable_locator_count(self) -> int:
        return sum(row.locator_disposition is EESourceLocatorDisposition.BOUND for row in self.rows)

    @property
    def target_binding_count(self) -> int:
        return sum(row.target_binding is EETargetBindingDisposition.BOUND for row in self.rows)

    @property
    def observation_id(self) -> str:
        return leaf_hash("ee_source_binding_observation", self.to_canonical_dict(False))

    def to_canonical_dict(self, include_id: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "schema": "lawvm.ee_source_binding_observation.internal.v1",
            "rows": [row.to_canonical_dict() for row in self.rows],
            "fanouts": [fanout.to_canonical_dict() for fanout in self.fanouts],
            "stable_locator_count": self.stable_locator_count,
            "target_binding_count": self.target_binding_count,
            "disposition": self.disposition.value,
            "finding_code": self.finding_code,
            "source_witnesses": list(self.source_witnesses),
            "replay_authorized": False,
            "authorizes_mutation": False,
        }
        if include_id:
            body["observation_id"] = self.observation_id
        return body


def _checked_locator(observation: EERepealSourceBindingInput, revision_id: str) -> SourceLocator | None:
    source = observation.operation.source
    anchor = source.source_anchor if source is not None else None
    if anchor is None:
        return None
    if type(anchor) is not SourceAnchor:
        raise TypeError("operation source anchor must be exactly SourceAnchor")
    if anchor.source_artifact_id != observation.source_artifact_id:
        raise EESourceBindingObservationError("source anchor names a different artifact")
    end = anchor.byte_offset + anchor.byte_len
    if end > len(observation.source_bytes):
        raise EESourceBindingObservationError("source anchor extends beyond source bytes")
    quoted = observation.source_bytes[anchor.byte_offset:end]
    if "sha256:" + hashlib.sha256(quoted).hexdigest() != anchor.quote_hash:
        raise EESourceBindingObservationError("source anchor quote hash does not reverify")
    return SourceLocator(
        jurisdiction="ee",
        artifact_kind="amendment_xml",
        source_id=observation.source_artifact_id,
        byte_span=(anchor.byte_offset, end),
        artifact_digest=revision_id.removeprefix("sha256:"),
        quote_hash=anchor.quote_hash,
        normalization_policy="ee_exact_source_anchor.v2",
        statute_id=observation.source_artifact_id,
        version_id=revision_id,
    )


def _build_row(observation: EERepealSourceBindingInput, fanout_index: int) -> EERepealSourceBindingRow:
    revision_id = _digest(observation.source_bytes, "source_bytes")
    locator = _checked_locator(observation, revision_id)
    instruction_id = observation.source_instruction_id or leaf_hash(
        "ee_source_instruction", {"artifact": observation.source_artifact_id, "revision": revision_id}
    )
    refs = tuple(sorted(set((*observation.evidence_refs, f"source_artifact:{observation.source_artifact_id}", f"source_revision:{revision_id}"))))
    if locator is not None:
        refs = tuple(sorted((*refs, f"source_quote:{locator.quote_hash}")))
    residual = IdentityNotComputedResidual(
        owner_name="ee.source_binding_observation",
        subject=f"repeal:{observation.source_artifact_id}:{observation.operation.op_id}",
        target_locator=observation.operation.target,
        selection_disposition=SelectionDisposition.NOT_COMPUTED,
        occupancy_status=OccupancyBindingStatus.UNRESOLVED,
        evidence_refs=refs,
        detail="source footing is recorded; this observation does not own intrinsic provision identity",
    )
    return EERepealSourceBindingRow(
        operation_id=observation.operation.op_id,
        sequence=observation.operation.sequence,
        source_artifact_id=observation.source_artifact_id,
        source_instruction_id=instruction_id,
        source_revision_id=revision_id,
        work_id=observation.work_id,
        source_role=observation.source_role,
        target=observation.operation.target,
        source_locator=locator,
        locator_disposition=EESourceLocatorDisposition.BOUND if locator is not None else EESourceLocatorDisposition.UNRESOLVED,
        target_binding=observation.target_binding,
        identity_residual=residual,
        fanout_index=fanout_index,
    )


def build_ee_source_binding_observation(
    observations: tuple[EERepealSourceBindingInput, ...],
    *,
    source_witnesses: tuple[str, ...],
) -> EERepealSourceBindingReport:
    """Build a total source-binding report from typed repeal observations."""

    if type(observations) is not tuple:
        raise TypeError("observations must be an exact tuple")
    if any(type(item) is not EERepealSourceBindingInput for item in observations):
        raise TypeError("observations must contain exact EERepealSourceBindingInput values")
    ordered = tuple(sorted(observations, key=lambda item: (item.source_artifact_id, item.operation.sequence, item.operation.op_id)))
    non_amendment = any(item.source_role != "amendment_instruction" for item in ordered)
    rows = tuple(
        replace(_build_row(item, index), target_binding=EETargetBindingDisposition.UNRESOLVED)
        if non_amendment
        else _build_row(item, index)
        for index, item in enumerate(ordered)
    )
    groups: dict[str, list[EERepealSourceBindingRow]] = {}
    for row in rows:
        groups.setdefault(row.source_instruction_id, []).append(row)
    fanouts = tuple(
        EESourceInstructionFanout(
            source_instruction_id=instruction_id,
            source_revision_id=group[0].source_revision_id,
            operation_ids=tuple(sorted(row.operation_id for row in group)),
        )
        for instruction_id, group in sorted(groups.items())
    )
    if non_amendment or not rows:
        disposition = EESourceBindingDisposition.NO_CHECKED_AMENDMENT
        finding_code = "ee_source_binding_no_checked_amendment"
    elif any(row.locator_disposition is EESourceLocatorDisposition.UNRESOLVED for row in rows):
        disposition = EESourceBindingDisposition.SOURCE_LOCATOR_UNRESOLVED
        finding_code = "ee_source_binding_locator_unresolved"
    elif any(row.target_binding is EETargetBindingDisposition.UNRESOLVED for row in rows):
        disposition = EESourceBindingDisposition.TARGET_BINDING_UNRESOLVED
        finding_code = "ee_source_binding_target_unresolved"
    else:
        disposition = EESourceBindingDisposition.OBSERVED
        finding_code = "ee_source_binding_observed"
    return EERepealSourceBindingReport(
        rows=rows,
        fanouts=fanouts,
        disposition=disposition,
        finding_code=finding_code,
        source_witnesses=source_witnesses,
    )


__all__ = [
    "EERepealSourceBindingInput",
    "EERepealSourceBindingReport",
    "EERepealSourceBindingRow",
    "EESourceBindingDisposition",
    "EESourceBindingObservationError",
    "EESourceInstructionFanout",
    "EESourceLocatorDisposition",
    "EETargetBindingDisposition",
    "build_ee_source_binding_observation",
]
