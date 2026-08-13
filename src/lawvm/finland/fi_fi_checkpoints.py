"""Evidence-only FI--FI checkpoint capture.

The replay loop already exposes a typed :class:`ReplayCheckpoint` callback,
but the FI--FI ledger previously had no producer which could join that replay
state to an *exact* oracle PIT checkpoint.  This module is the narrow seam for
that join.  Callers supply the oracle roots they have independently acquired;
the collector never fetches a latest Finlex document and never treats a
missing PIT as permission to compare against it.

The collector emits a raw before/after capture only when both replay and
oracle roots are present.  The capture becomes a
``FiFiFirstTransitionCapture`` only after a later, typed operation/event join
(``bind``).  Missing roots are retained as typed residuals so a checkpoint
shortfall cannot disappear from the D9 account.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import TYPE_CHECKING, Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.replay_contracts import ReplayCheckpoint

if TYPE_CHECKING:
    from lawvm.finland.fi_fi_attribution import FiFiFirstTransitionCapture


FI_FI_CHECKPOINT_ROOTS_RULE_ID = "fi.fi.checkpoint_roots.v1"
FI_FI_CHECKPOINT_CAPTURE_RULE_ID = "fi.fi.checkpoint_capture.v1"
FI_FI_CHECKPOINT_RESIDUAL_RULE_ID = "fi.fi.checkpoint_capture_residual.v1"


def _wire_mapping(value: object, *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(value, path=path)
    if type(encoded) is not dict:
        raise TypeError(f"{path} must encode to a mapping")
    return encoded


@dataclass(frozen=True, slots=True)
class FiFiOracleCheckpointRoots:
    """Exact oracle roots for one amendment boundary.

    ``before`` and ``after`` must come from the same PIT/source representation
    and carry a manifestation identity.  The roots are opaque content hashes
    to this seam; their acquisition and canonicalisation remain the oracle
    provider's responsibility.
    """

    amendment_id: str
    oracle_before_state_root: str
    oracle_after_state_root: str
    oracle_manifestation_id: str
    oracle_version_tag: str = ""
    rule_id: str = FI_FI_CHECKPOINT_ROOTS_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "amendment_id",
            "oracle_before_state_root",
            "oracle_after_state_root",
            "oracle_manifestation_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"FI-FI oracle checkpoint {field_name} is required")
        if self.rule_id != FI_FI_CHECKPOINT_ROOTS_RULE_ID:
            raise ValueError("unexpected FI-FI oracle checkpoint roots rule")

    def to_dict(self) -> dict[str, str | bool]:
        return {
            "rule_id": self.rule_id,
            "amendment_id": self.amendment_id,
            "oracle_before_state_root": self.oracle_before_state_root,
            "oracle_after_state_root": self.oracle_after_state_root,
            "oracle_manifestation_id": self.oracle_manifestation_id,
            "oracle_version_tag": self.oracle_version_tag,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiFiCheckpointCapture:
    """Replay/oracle roots observed at one typed amendment boundary."""

    parent_id: str
    amendment_id: str
    step_index: int
    replay_before_state_root: str
    replay_after_state_root: str
    oracle_before_state_root: str
    oracle_after_state_root: str
    oracle_manifestation_id: str
    oracle_version_tag: str = ""
    rule_id: str = FI_FI_CHECKPOINT_CAPTURE_RULE_ID

    def __post_init__(self) -> None:
        for field_name in (
            "parent_id",
            "amendment_id",
            "replay_before_state_root",
            "replay_after_state_root",
            "oracle_before_state_root",
            "oracle_after_state_root",
            "oracle_manifestation_id",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"FI-FI checkpoint capture {field_name} is required")
        if type(self.step_index) is not int or self.step_index < 0:
            raise ValueError("FI-FI checkpoint capture step_index must be non-negative")
        if self.rule_id != FI_FI_CHECKPOINT_CAPTURE_RULE_ID:
            raise ValueError("unexpected FI-FI checkpoint capture rule")

    @property
    def transition_id(self) -> str:
        payload = json.dumps(
            {
                "rule_id": self.rule_id,
                "parent_id": self.parent_id,
                "amendment_id": self.amendment_id,
                "step_index": self.step_index,
                "replay_before": self.replay_before_state_root,
                "replay_after": self.replay_after_state_root,
                "oracle_before": self.oracle_before_state_root,
                "oracle_after": self.oracle_after_state_root,
                "oracle_manifestation": self.oracle_manifestation_id,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return "fi-fi-transition:" + hashlib.sha256(payload).hexdigest()[:32]

    def bind(
        self,
        *,
        operation_occurrence_id: str,
        event_ids: tuple[str, ...],
        operation_sequence: int,
    ) -> "FiFiFirstTransitionCapture":
        """Bind this checkpoint to the typed operation/event waist.

        The import is local to keep the checkpoint callback independent of the
        large FI--FI comparison module.  The returned exact type is
        ``FiFiFirstTransitionCapture``; a missing operation/event join is a
        caller error and is rejected rather than guessed.
        """

        if type(operation_occurrence_id) is not str or not operation_occurrence_id.strip():
            raise ValueError("FI-FI checkpoint bind requires an operation occurrence")
        if type(event_ids) is not tuple or not event_ids or any(
            type(event_id) is not str or not event_id.strip() for event_id in event_ids
        ):
            raise ValueError("FI-FI checkpoint bind requires typed event ids")
        if type(operation_sequence) is not int or operation_sequence < 0:
            raise ValueError("FI-FI checkpoint bind requires a non-negative operation sequence")
        from lawvm.finland.fi_fi_attribution import FiFiFirstTransitionCapture

        return FiFiFirstTransitionCapture(
            rule_id="fi.fi.first_divergent_transition_capture.v1",
            transition_id=self.transition_id,
            source_statute=self.amendment_id,
            sequence=operation_sequence,
            operation_occurrence_id=operation_occurrence_id,
            event_ids=event_ids,
            replay_before_state_root=self.replay_before_state_root,
            oracle_before_state_root=self.oracle_before_state_root,
            replay_after_state_root=self.replay_after_state_root,
            oracle_after_state_root=self.oracle_after_state_root,
        )

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "transition_id": self.transition_id,
                "parent_id": self.parent_id,
                "amendment_id": self.amendment_id,
                "step_index": self.step_index,
                "replay_before_state_root": self.replay_before_state_root,
                "replay_after_state_root": self.replay_after_state_root,
                "oracle_before_state_root": self.oracle_before_state_root,
                "oracle_after_state_root": self.oracle_after_state_root,
                "oracle_manifestation_id": self.oracle_manifestation_id,
                "oracle_version_tag": self.oracle_version_tag,
                "replay_authorized": False,
            },
            path="FiFiCheckpointCapture",
        )


@dataclass(frozen=True, slots=True)
class FiFiCheckpointResidual:
    """Typed D9 residual emitted when a checkpoint cannot be captured."""

    parent_id: str
    amendment_id: str
    step_index: int
    reason: str
    missing_proofs: tuple[str, ...]
    rule_id: str = FI_FI_CHECKPOINT_RESIDUAL_RULE_ID

    def __post_init__(self) -> None:
        for field_name in ("parent_id", "amendment_id", "reason"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"FI-FI checkpoint residual {field_name} is required")
        if type(self.step_index) is not int or self.step_index < 0:
            raise ValueError("FI-FI checkpoint residual step_index must be non-negative")
        if type(self.missing_proofs) is not tuple or not self.missing_proofs or any(
            type(item) is not str or not item.strip() for item in self.missing_proofs
        ):
            raise ValueError("FI-FI checkpoint residual requires missing proofs")
        if self.rule_id != FI_FI_CHECKPOINT_RESIDUAL_RULE_ID:
            raise ValueError("unexpected FI-FI checkpoint residual rule")

    def to_dict(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "rule_id": self.rule_id,
                "parent_id": self.parent_id,
                "amendment_id": self.amendment_id,
                "step_index": self.step_index,
                "reason": self.reason,
                "missing_proofs": list(self.missing_proofs),
                "safe_default": "preserve_residual_without_replay_mutation",
                "replay_authorized": False,
            },
            path="FiFiCheckpointResidual",
        )


class FiFiFirstTransitionCheckpointCollector:
    """Collect exact replay/oracle roots through ``ReplayCheckpoint``.

    The oracle mapping is deliberately caller-owned.  An absent amendment PIT
    produces a residual, not a latest-oracle fallback.  The first replay
    pre-state must also be supplied explicitly because the generic replay
    callback starts after an amendment rather than at genesis.
    """

    def __init__(
        self,
        *,
        parent_id: str,
        oracle_roots: Mapping[str, FiFiOracleCheckpointRoots],
        captures_out: list[FiFiCheckpointCapture],
        residuals_out: list[FiFiCheckpointResidual],
        initial_replay_state_root: str,
    ) -> None:
        if type(parent_id) is not str or not parent_id.strip():
            raise ValueError("FI-FI checkpoint collector parent_id is required")
        if type(initial_replay_state_root) is not str or not initial_replay_state_root.strip():
            raise ValueError(
                "FI-FI checkpoint collector requires an explicit initial replay root"
            )
        for amendment_id, roots in oracle_roots.items():
            if amendment_id != roots.amendment_id:
                raise ValueError(
                    "FI-FI oracle checkpoint mapping key disagrees with amendment_id"
                )
        self._parent_id = parent_id
        self._oracle_roots = dict(oracle_roots)
        self._captures_out = captures_out
        self._residuals_out = residuals_out
        self._previous_replay_state_root = initial_replay_state_root
        self._last_step_index = -1
        self._seen_amendments: set[str] = set()

    def __call__(self, checkpoint: ReplayCheckpoint) -> None:
        if checkpoint.parent_id != self._parent_id:
            raise ValueError(
                "FI-FI checkpoint collector received a different parent_id: "
                f"{checkpoint.parent_id!r}"
            )
        if checkpoint.step_index <= self._last_step_index:
            raise ValueError(
                "FI-FI checkpoint collector received non-increasing step_index"
            )
        self._last_step_index = checkpoint.step_index
        if checkpoint.amendment_id in self._seen_amendments:
            raise ValueError(
                "FI-FI checkpoint collector received a duplicate amendment checkpoint"
            )
        self._seen_amendments.add(checkpoint.amendment_id)
        replay_after = structural_subtree_hash(checkpoint.require_ir_snapshot())
        roots = self._oracle_roots.get(checkpoint.amendment_id)
        if roots is None:
            self._residuals_out.append(
                FiFiCheckpointResidual(
                    parent_id=self._parent_id,
                    amendment_id=checkpoint.amendment_id,
                    step_index=checkpoint.step_index,
                    reason="exact oracle PIT checkpoint is unavailable",
                    missing_proofs=("oracle_checkpoint_roots", "oracle_manifestation"),
                )
            )
        else:
            self._captures_out.append(
                FiFiCheckpointCapture(
                    parent_id=self._parent_id,
                    amendment_id=checkpoint.amendment_id,
                    step_index=checkpoint.step_index,
                    replay_before_state_root=self._previous_replay_state_root,
                    replay_after_state_root=replay_after,
                    oracle_before_state_root=roots.oracle_before_state_root,
                    oracle_after_state_root=roots.oracle_after_state_root,
                    oracle_manifestation_id=roots.oracle_manifestation_id,
                    oracle_version_tag=roots.oracle_version_tag,
                )
            )
        self._previous_replay_state_root = replay_after


__all__ = [
    "FI_FI_CHECKPOINT_CAPTURE_RULE_ID",
    "FI_FI_CHECKPOINT_RESIDUAL_RULE_ID",
    "FI_FI_CHECKPOINT_ROOTS_RULE_ID",
    "FiFiCheckpointCapture",
    "FiFiCheckpointResidual",
    "FiFiFirstTransitionCheckpointCollector",
    "FiFiOracleCheckpointRoots",
]
