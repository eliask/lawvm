"""Typed Polish payload construction for canonical replay operations."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Optional

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.poland.amendment_ast import PLTargetKind, PLTargetRef, PLTextPayload


POLAND_PAYLOAD_SCHEMA = "lawvm.poland.payloads.v1"


class PLPayloadDisposition(StrEnum):
    BUILT = "built"
    RESIDUAL = "payload_residual"


class PLPayloadError(ValueError):
    """Malformed payload input that cannot be admitted as an IR node."""


_TARGET_TO_IR_KIND: dict[PLTargetKind, IRNodeKind] = {
    PLTargetKind.BOOK: IRNodeKind.HCONTAINER,
    PLTargetKind.TITLE: IRNodeKind.HCONTAINER,
    PLTargetKind.DIVISION: IRNodeKind.DIVISION,
    PLTargetKind.CHAPTER: IRNodeKind.CHAPTER,
    PLTargetKind.SUBCHAPTER: IRNodeKind.SUBDIVISION,
    PLTargetKind.ARTICLE: IRNodeKind.SECTION,
    PLTargetKind.SECTION: IRNodeKind.SECTION,
    PLTargetKind.PARAGRAPH: IRNodeKind.SUBSECTION,
    PLTargetKind.POINT: IRNodeKind.ITEM,
    PLTargetKind.SUBPOINT: IRNodeKind.SUBPARAGRAPH,
    PLTargetKind.LETTER: IRNodeKind.SUBPARAGRAPH,
    PLTargetKind.POSITION: IRNodeKind.SUBSECTION,
    PLTargetKind.DASH: IRNodeKind.BLOCK,
    PLTargetKind.DOUBLE_DASH: IRNodeKind.BLOCK,
    PLTargetKind.ANNEX: IRNodeKind.APPENDIX,
}


@dataclass(frozen=True, slots=True)
class PLPayloadResidual:
    target: PLTargetRef
    source_text: str
    rule_id: str
    reason: str
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.replay_authorized:
            raise ValueError("payload residuals cannot authorize replay")


@dataclass(frozen=True, slots=True)
class PLPayloadResult:
    disposition: PLPayloadDisposition
    payload: Optional[IRNode]
    residual: Optional[PLPayloadResidual]
    rule_id: str

    def __post_init__(self) -> None:
        if (self.payload is None) == (self.residual is None):
            raise ValueError("payload result must carry exactly one payload or residual")


def _kind_for_target(target: PLTargetRef) -> IRNodeKind:
    try:
        return _TARGET_TO_IR_KIND[target.kind]
    except KeyError as exc:
        raise PLPayloadError(
            f"POLAND.PAYLOAD.UNKNOWN_TARGET_KIND: {target.kind.value!r}"
        ) from exc


def build_poland_payload(
    target: PLTargetRef,
    payload: PLTextPayload,
    *,
    source_work_id: str,
    instruction_rule_id: str,
) -> PLPayloadResult:
    """Build a flat typed IR payload, retaining exact source text."""

    if not isinstance(target, PLTargetRef):
        raise TypeError("build_poland_payload target must be PLTargetRef")
    if not isinstance(payload, PLTextPayload):
        raise TypeError("build_poland_payload payload must be PLTextPayload")
    if not payload.text.strip():
        residual = PLPayloadResidual(
            target=target,
            source_text=payload.text,
            rule_id="POLAND.PAYLOAD.EMPTY",
            reason="payload text is empty after source-owned extraction",
        )
        return PLPayloadResult(
            disposition=PLPayloadDisposition.RESIDUAL,
            payload=None,
            residual=residual,
            rule_id=residual.rule_id,
        )
    kind = _kind_for_target(target)
    node = IRNode(
        kind=kind,
        label=target.label,
        text=payload.text,
        attrs={
            "lawvm_poland_payload_source_work": source_work_id,
            "lawvm_poland_payload_rule_id": instruction_rule_id,
            "lawvm_poland_replay_authorized": False,
        },
    )
    return PLPayloadResult(
        disposition=PLPayloadDisposition.BUILT,
        payload=node,
        residual=None,
        rule_id="POLAND.PAYLOAD.FLAT_TEXT_V1",
    )


__all__ = [
    "PLPayloadDisposition",
    "PLPayloadError",
    "PLPayloadResidual",
    "PLPayloadResult",
    "POLAND_PAYLOAD_SCHEMA",
    "build_poland_payload",
]
