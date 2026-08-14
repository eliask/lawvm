"""Evidence certificate for a Polish replay attempt."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.poland.replay import PLReplayResult


POLAND_CERTIFICATE_SCHEMA = "lawvm.poland.certificate.v1"


class PLCertificateDisposition(StrEnum):
    CANDIDATE = "candidate"
    RESIDUAL = "residual"


@dataclass(frozen=True, slots=True)
class PLReplayCertificate:
    source_work_id: str
    target_work_id: str
    state_hash: str
    operation_ids: tuple[str, ...]
    applied_count: int
    residual_count: int
    disposition: PLCertificateDisposition
    rule_id: str = "POLAND.CERTIFICATE.REPLAY_ACCOUNT"
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "operation_ids", tuple(self.operation_ids))
        if self.applied_count < 0 or self.residual_count < 0:
            raise ValueError("certificate counts must be non-negative")
        if self.replay_authorized:
            raise ValueError("certificate is evidence, not a replay permit")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": POLAND_CERTIFICATE_SCHEMA,
            "source_work_id": self.source_work_id,
            "target_work_id": self.target_work_id,
            "state_hash": self.state_hash,
            "operation_ids": list(self.operation_ids),
            "applied_count": self.applied_count,
            "residual_count": self.residual_count,
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


def build_poland_replay_certificate(
    result: PLReplayResult,
    *,
    source_work_id: str,
    target_work_id: str,
) -> PLReplayCertificate:
    """Summarize landed writes and residuals without hiding either lane."""

    applied_count = sum(1 for step in result.steps if step.result.applied)
    disposition = (
        PLCertificateDisposition.CANDIDATE
        if not result.residuals
        else PLCertificateDisposition.RESIDUAL
    )
    return PLReplayCertificate(
        source_work_id=source_work_id,
        target_work_id=target_work_id,
        state_hash=structural_subtree_hash(result.state),
        operation_ids=tuple(step.operation.op_id for step in result.steps),
        applied_count=applied_count,
        residual_count=len(result.residuals),
        disposition=disposition,
    )


__all__ = [
    "PLCertificateDisposition",
    "PLReplayCertificate",
    "POLAND_CERTIFICATE_SCHEMA",
    "build_poland_replay_certificate",
]
