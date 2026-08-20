"""Typed acquisition result carriers shared outside the acquisition boundary."""

from dataclasses import dataclass

from lawvm.poland.source_accounts import PLSourceAccountResidual
from lawvm.poland.source_manifestations import PLResponseObservation


@dataclass(frozen=True, slots=True)
class PLAcquisitionItem:
    observation: PLResponseObservation
    payload: bytes | None
    residual: PLSourceAccountResidual | None
