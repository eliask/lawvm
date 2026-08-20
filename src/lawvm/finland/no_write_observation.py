"""Evidence-only normal-replay no-write observations for FI repeal accounting.

The promotion shadow lane has a richer member/resolver occurrence carrier, but
the ordinary replay fold deliberately does not invent an execution subject just
to explain a no-op.  This narrow carrier records the facts the normal apply
boundary actually owns: a typed repeal operation, equal before/after state
roots, and any earlier repeal operations that make the target-absent pass a
repeat.  It is evidence only and never authorizes a mutation.
"""

from dataclasses import dataclass
from typing import cast
from collections.abc import Mapping, Sequence

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.ir import LegalOperation
from lawvm.core.promotion_chain_carriers.hashing import is_content_hash
from lawvm.substrate.canonical_json import nfc

FI_NORMAL_NO_WRITE_OBSERVATION_RULE_ID = "fi.apply.normal_no_write.v1"
FI_NORMAL_NO_WRITE_OBSERVATION_KIND = "FI.NORMAL_NO_WRITE_OBSERVATION"


def _wire_mapping(values: Mapping[str, object], *, path: str) -> dict[str, WireValue]:
    encoded = to_wire_jsonable(values, path=path)
    if not isinstance(encoded, dict):
        raise TypeError(f"{path} must encode as a mapping")
    return encoded


@dataclass(frozen=True, slots=True)
class FiNormalNoWriteObservation:
    """One exact normal-replay repeal no-write observation.

    ``prior_repeal_operation_ids`` is deliberately an evidence hint from the
    already-owned replay-history stream.  A repeat proof is promoted only when
    at least one prior operation has the same target/action; the observation
    itself remains useful when the target was simply absent on a first attempt.
    """

    operation_id: str
    source_statute: str
    target_path: tuple[tuple[str, str], ...]
    before_state_root: str
    after_state_root: str
    prior_repeal_operation_ids: tuple[str, ...] = ()
    source_anchor_present: bool = False
    rule_id: str = FI_NORMAL_NO_WRITE_OBSERVATION_RULE_ID

    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.rule_id != FI_NORMAL_NO_WRITE_OBSERVATION_RULE_ID:
            raise ValueError("unexpected FI normal no-write observation rule")
        for field_name in ("operation_id", "source_statute"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip() or value != nfc(value):
                raise ValueError(f"{field_name} must be canonical non-empty text")
        if type(self.target_path) is not tuple or not self.target_path:
            raise TypeError("target_path must be a non-empty typed path")
        if any(
            type(step) is not tuple
            or len(step) != 2
            or type(step[0]) is not str
            or not step[0]
            or type(step[1]) is not str
            or not step[1]
            for step in self.target_path
        ):
            raise TypeError("target_path must contain non-empty string pairs")
        for field_name in ("before_state_root", "after_state_root"):
            value = getattr(self, field_name)
            if type(value) is not str or not is_content_hash(value):
                raise ValueError(f"{field_name} must be a canonical content hash")
        if self.before_state_root != self.after_state_root:
            raise ValueError("a normal no-write observation must preserve the state root")
        if type(self.prior_repeal_operation_ids) is not tuple:
            raise TypeError("prior_repeal_operation_ids must be a tuple")
        if any(
            type(item) is not str or not item.strip() or item != nfc(item)
            for item in self.prior_repeal_operation_ids
        ):
            raise TypeError("prior repeal operation ids must be canonical text")
        if len(set(self.prior_repeal_operation_ids)) != len(
            self.prior_repeal_operation_ids
        ):
            raise ValueError("prior repeal operation ids must be unique")
        if type(self.source_anchor_present) is not bool:
            raise TypeError("source_anchor_present must be bool")

    @property
    def repeat_proven(self) -> bool:
        return bool(self.prior_repeal_operation_ids)

    def to_observation(self) -> dict[str, WireValue]:
        return _wire_mapping(
            {
                "kind": FI_NORMAL_NO_WRITE_OBSERVATION_KIND,
                "rule_id": self.rule_id,
                "operation_id": self.operation_id,
                "source_statute": self.source_statute,
                "target_path": [list(step) for step in self.target_path],
                "before_state_root": self.before_state_root,
                "after_state_root": self.after_state_root,
                "prior_repeal_operation_ids": list(self.prior_repeal_operation_ids),
                "source_anchor_present": self.source_anchor_present,
                "repeat_proven": self.repeat_proven,
                "replay_authorized": False,
            },
            path="FiNormalNoWriteObservation.to_observation",
        )

    @classmethod
    def from_observation(cls, value: Mapping[str, object]) -> "FiNormalNoWriteObservation":
        """Parse the projection boundary without granting it semantic authority."""

        if type(value) is not dict:
            raise TypeError("normal no-write observation projection must be a dict")
        if value.get("kind") != FI_NORMAL_NO_WRITE_OBSERVATION_KIND:
            raise ValueError("unexpected normal no-write observation kind")
        if value.get("rule_id") != FI_NORMAL_NO_WRITE_OBSERVATION_RULE_ID:
            raise ValueError("unexpected normal no-write observation rule")
        replay_authorized = value.get("replay_authorized", False)
        if type(replay_authorized) is not bool or replay_authorized:
            raise ValueError(
                "normal no-write observation projection cannot authorize replay"
            )
        raw_path = value.get("target_path")
        if type(raw_path) is not list:
            raise TypeError("normal no-write target_path projection must be a list")
        target_steps: list[tuple[str, str]] = []
        for raw_step in cast(list[object], raw_path):
            if type(raw_step) is not list or len(raw_step) != 2:
                raise TypeError("normal no-write target_path has malformed steps")
            step = cast(list[object], raw_step)
            if type(step[0]) is not str or type(step[1]) is not str:
                raise TypeError("normal no-write target_path has malformed steps")
            target_steps.append((step[0], step[1]))
        target_path = tuple(target_steps)
        raw_prior = (value["prior_repeal_operation_ids"] if "prior_repeal_operation_ids" in value else [])
        if type(raw_prior) is not list:
            raise TypeError("normal no-write prior ids projection must be a list")
        prior_ids = cast(list[object], raw_prior)
        if any(type(item) is not str for item in prior_ids):
            raise TypeError("normal no-write prior ids have malformed values")
        operation_id = value.get("operation_id", "")
        source_statute = value.get("source_statute", "")
        before_state_root = value.get("before_state_root", "")
        after_state_root = value.get("after_state_root", "")
        source_anchor_present = value.get("source_anchor_present", False)
        if not all(
            type(item) is str
            for item in (
                operation_id,
                source_statute,
                before_state_root,
                after_state_root,
            )
        ) or type(source_anchor_present) is not bool:
            raise TypeError("normal no-write projection has malformed scalar values")
        expected_repeat = bool(prior_ids)
        repeat_proven = value.get("repeat_proven", expected_repeat)
        if type(repeat_proven) is not bool or repeat_proven != expected_repeat:
            raise ValueError(
                "normal no-write projection repeat_proven disagrees with prior ids"
            )
        return cls(
            operation_id=cast(str, operation_id),
            source_statute=cast(str, source_statute),
            target_path=target_path,
            before_state_root=cast(str, before_state_root),
            after_state_root=cast(str, after_state_root),
            prior_repeal_operation_ids=tuple(cast(str, item) for item in prior_ids),
            source_anchor_present=source_anchor_present,
        )


def prior_repeal_operation_ids(
    history: Sequence[LegalOperation] | None,
    *,
    operation_id: str,
    target_path: tuple[tuple[str, str], ...],
) -> tuple[str, ...]:
    """Return exact earlier repeal identities from the owned replay-history waist."""

    if history is None:
        return ()
    ids: list[str] = []
    for operation in history:
        if type(operation) is not LegalOperation:
            raise TypeError("replay history must contain LegalOperation records")
        if (
            operation.op_id != operation_id
            and operation.action.value == "repeal"
            and tuple(operation.target.path) == target_path
        ):
            ids.append(operation.op_id)
    return tuple(dict.fromkeys(ids))


__all__ = [
    "FI_NORMAL_NO_WRITE_OBSERVATION_KIND",
    "FI_NORMAL_NO_WRITE_OBSERVATION_RULE_ID",
    "FiNormalNoWriteObservation",
    "prior_repeal_operation_ids",
]
