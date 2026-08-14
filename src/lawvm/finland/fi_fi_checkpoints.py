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
from typing import TYPE_CHECKING, Callable, Mapping

from lawvm.contracts import WireValue, to_wire_jsonable
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.replay_contracts import ReplayCheckpoint
from lawvm.core.transition_artifact import ReplayTransitionArtifactV0

if TYPE_CHECKING:
    from lawvm.finland.fi_fi_attribution import FiFiFirstTransitionCapture


FI_FI_CHECKPOINT_ROOTS_RULE_ID = "fi.fi.checkpoint_roots.v1"
FI_FI_CHECKPOINT_CAPTURE_RULE_ID = "fi.fi.checkpoint_capture.v1"
FI_FI_CHECKPOINT_RESIDUAL_RULE_ID = "fi.fi.checkpoint_capture_residual.v1"
FI_FI_TRANSITION_ACCOUNT_ROOTS_RULE_ID = "fi.fi.transition_account_roots.v1"
FI_FI_REPLAY_TRANSITION_REF_RULE_ID = "fi.fi.replay_transition_ref.v1"
FI_FI_REPLAY_ARTIFACT_RESIDUAL_RULE_ID = (
    "fi.fi.replay_transition_artifact_residual.v1"
)


def _required_sha256_root(field_name: str, value: object) -> str:
    if type(value) is not str or not value:
        raise TypeError(f"{field_name} must be a non-empty string")
    if value.startswith("sha256:"):
        digest = value.removeprefix("sha256:")
    else:
        digest = value
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"{field_name} must be a lowercase SHA-256 root")
    return f"sha256:{digest}"


def _replay_state_root(field_name: str, value: object) -> str:
    """Normalize the legacy bare structural hash used by FI checkpoints."""

    return _required_sha256_root(field_name, value)


@dataclass(frozen=True, slots=True)
class FiFiTransitionAccountRoots:
    """Explicit non-state account roots for one FI checkpoint transition.

    The checkpoint collector intentionally does not guess these roots from a
    partial callback.  A caller must provide every operation, policy/profile,
    implementation, receipt, audit, lineage, temporal, evidence, residual,
    finding, and coverage root before a complete transition artifact can be
    emitted.  This carrier is evidence-only and cannot authorize replay.
    """

    operation_root: str
    apply_policy_root: str
    profile_root: str
    implementation_root: str
    receipt_root: str
    audit_root: str
    migration_root: str
    lineage_root: str
    temporal_root: str
    evidence_root: str
    residual_root: str
    finding_root: str
    coverage_root: str
    dependency_refs: tuple[str, ...] = ()
    rule_id: str = FI_FI_TRANSITION_ACCOUNT_ROOTS_RULE_ID

    def __post_init__(self) -> None:
        if self.rule_id != FI_FI_TRANSITION_ACCOUNT_ROOTS_RULE_ID:
            raise ValueError("unexpected FI-FI transition account roots rule")
        for field_name in (
            "operation_root",
            "apply_policy_root",
            "profile_root",
            "implementation_root",
            "receipt_root",
            "audit_root",
            "migration_root",
            "lineage_root",
            "temporal_root",
            "evidence_root",
            "residual_root",
            "finding_root",
            "coverage_root",
        ):
            object.__setattr__(
                self,
                field_name,
                _required_sha256_root(
                    f"FiFiTransitionAccountRoots.{field_name}",
                    getattr(self, field_name),
                ),
            )
        dependencies = tuple(self.dependency_refs)
        if any(
            type(ref) is not str or not ref or ref != ref.strip()
            for ref in dependencies
        ):
            raise ValueError("FI-FI transition dependency refs must be canonical strings")
        if dependencies != tuple(sorted(set(dependencies))):
            raise ValueError(
                "FI-FI transition dependency refs must be sorted and unique"
            )
        object.__setattr__(self, "dependency_refs", dependencies)

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "operation_root": self.operation_root,
            "apply_policy_root": self.apply_policy_root,
            "profile_root": self.profile_root,
            "implementation_root": self.implementation_root,
            "receipt_root": self.receipt_root,
            "audit_root": self.audit_root,
            "migration_root": self.migration_root,
            "lineage_root": self.lineage_root,
            "temporal_root": self.temporal_root,
            "evidence_root": self.evidence_root,
            "residual_root": self.residual_root,
            "finding_root": self.finding_root,
            "coverage_root": self.coverage_root,
            "dependency_refs": list(self.dependency_refs),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiFiTransitionAccountRootResolution:
    """Fail-closed result from the live transition-account root producer.

    A replay checkpoint may be observed before every account plane has an
    owning producer.  ``roots=None`` is therefore a normal, typed evidence
    result, but it must carry both a concrete reason and the missing proof
    names.  The resolution never authorizes replay and is not persisted as a
    capability.
    """

    roots: FiFiTransitionAccountRoots | None
    reason: str = ""
    missing_proofs: tuple[str, ...] = ()
    rule_id: str = "fi.fi.transition_account_root_resolution.v1"

    def __post_init__(self) -> None:
        if self.rule_id != "fi.fi.transition_account_root_resolution.v1":
            raise ValueError("unexpected FI-FI transition account resolution rule")
        if self.roots is not None and type(self.roots) is not FiFiTransitionAccountRoots:
            raise TypeError(
                "FiFiTransitionAccountRootResolution.roots must be an exact "
                "FiFiTransitionAccountRoots or None"
            )
        if type(self.reason) is not str or self.reason != self.reason.strip():
            raise ValueError("FI-FI transition account resolution reason is not canonical")
        proofs = tuple(self.missing_proofs)
        if type(self.missing_proofs) is not tuple or any(
            type(proof) is not str or not proof or proof != proof.strip()
            for proof in proofs
        ):
            raise ValueError(
                "FI-FI transition account resolution proofs must be canonical strings"
            )
        if proofs != tuple(dict.fromkeys(proofs)):
            raise ValueError(
                "FI-FI transition account resolution proofs must be unique"
            )
        if self.roots is None:
            if not self.reason or not proofs:
                raise ValueError(
                    "an unresolved transition account must name a reason and proofs"
                )
        elif self.reason or proofs:
            raise ValueError(
                "a resolved transition account cannot carry missing proofs"
            )
        object.__setattr__(self, "missing_proofs", proofs)

    @classmethod
    def complete(
        cls, roots: FiFiTransitionAccountRoots
    ) -> "FiFiTransitionAccountRootResolution":
        if type(roots) is not FiFiTransitionAccountRoots:
            raise TypeError(
                "complete FI-FI transition account resolution requires exact roots"
            )
        return cls(roots=roots)

    @classmethod
    def incomplete(
        cls,
        *,
        reason: str,
        missing_proofs: tuple[str, ...],
    ) -> "FiFiTransitionAccountRootResolution":
        return cls(
            roots=None,
            reason=reason,
            missing_proofs=missing_proofs,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "resolved": self.roots is not None,
            "roots": self.roots.to_dict() if self.roots is not None else None,
            "reason": self.reason,
            "missing_proofs": list(self.missing_proofs),
            "replay_authorized": False,
        }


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

    @property
    def replay_transition_ref(self) -> str:
        """Return a transition identity independent of oracle manifestation.

        ``transition_id`` is the FI--FI comparison identity and deliberately
        includes oracle roots.  Incremental replay identity must not change
        merely because an evidence manifestation is rerooted, so this separate
        reference commits only to the replay boundary and state roots.
        """

        payload = json.dumps(
            {
                "rule_id": FI_FI_CHECKPOINT_CAPTURE_RULE_ID,
                "parent_id": self.parent_id,
                "amendment_id": self.amendment_id,
                "step_index": self.step_index,
                "replay_before": self.replay_before_state_root,
                "replay_after": self.replay_after_state_root,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return "fi-fi-replay-transition:" + hashlib.sha256(payload).hexdigest()[:32]

    def to_transition_artifact(
        self,
        account_roots: FiFiTransitionAccountRoots,
        *,
        checkpoint_ref: str = "",
        atomic_group_ref: str = "",
    ) -> ReplayTransitionArtifactV0:
        """Build one inert transition artifact from a complete account.

        The method is intentionally an explicit adapter rather than a collector
        shortcut: callers must first obtain every account root from the owning
        replay/evidence stages.  Oracle roots remain comparison evidence and are
        not substituted for any legal-state or account root.
        """

        if type(account_roots) is not FiFiTransitionAccountRoots:
            raise TypeError(
                "FI-FI transition adapter requires exact FiFiTransitionAccountRoots"
            )
        resolved_checkpoint_ref = checkpoint_ref or (
            "fi-fi-checkpoint:" + self.replay_transition_ref
        )
        return ReplayTransitionArtifactV0(
            transition_ref=self.replay_transition_ref,
            checkpoint_ref=resolved_checkpoint_ref,
            atomic_group_ref=atomic_group_ref,
            pre_state_root=_replay_state_root(
                "FiFiCheckpointCapture.replay_before_state_root",
                self.replay_before_state_root,
            ),
            post_state_root=_replay_state_root(
                "FiFiCheckpointCapture.replay_after_state_root",
                self.replay_after_state_root,
            ),
            operation_root=account_roots.operation_root,
            apply_policy_root=account_roots.apply_policy_root,
            profile_root=account_roots.profile_root,
            implementation_root=account_roots.implementation_root,
            receipt_root=account_roots.receipt_root,
            audit_root=account_roots.audit_root,
            migration_root=account_roots.migration_root,
            lineage_root=account_roots.lineage_root,
            temporal_root=account_roots.temporal_root,
            evidence_root=account_roots.evidence_root,
            residual_root=account_roots.residual_root,
            finding_root=account_roots.finding_root,
            coverage_root=account_roots.coverage_root,
            dependency_refs=account_roots.dependency_refs,
        )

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


@dataclass(frozen=True, slots=True)
class FiFiReplayTransitionArtifactResidual:
    """Typed residual for a checkpoint that cannot emit a transition artifact."""

    parent_id: str
    amendment_id: str
    step_index: int
    reason: str
    missing_proofs: tuple[str, ...]
    rule_id: str = FI_FI_REPLAY_ARTIFACT_RESIDUAL_RULE_ID

    def __post_init__(self) -> None:
        for field_name in ("parent_id", "amendment_id", "reason"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"FI-FI replay artifact residual {field_name} is required"
                )
        if type(self.step_index) is not int or self.step_index < 0:
            raise ValueError(
                "FI-FI replay artifact residual step_index must be non-negative"
            )
        proofs = tuple(self.missing_proofs)
        if type(self.missing_proofs) is not tuple or not proofs or any(
            type(proof) is not str or not proof or proof != proof.strip()
            for proof in proofs
        ):
            raise ValueError(
                "FI-FI replay artifact residual requires canonical missing proofs"
            )
        if proofs != tuple(dict.fromkeys(proofs)):
            raise ValueError(
                "FI-FI replay artifact residual proofs must be unique"
            )
        if self.rule_id != FI_FI_REPLAY_ARTIFACT_RESIDUAL_RULE_ID:
            raise ValueError("unexpected FI-FI replay artifact residual rule")
        object.__setattr__(self, "missing_proofs", proofs)

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "parent_id": self.parent_id,
            "amendment_id": self.amendment_id,
            "step_index": self.step_index,
            "reason": self.reason,
            "missing_proofs": list(self.missing_proofs),
            "safe_default": "preserve_residual_without_replay_mutation",
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class FiFiReplayTransitionArtifactResidual:
    """Typed residual for a checkpoint that cannot emit a transition artifact."""

    parent_id: str
    amendment_id: str
    step_index: int
    reason: str
    missing_proofs: tuple[str, ...]
    rule_id: str = FI_FI_REPLAY_ARTIFACT_RESIDUAL_RULE_ID

    def __post_init__(self) -> None:
        for field_name in ("parent_id", "amendment_id", "reason"):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"FI-FI replay artifact residual {field_name} is required"
                )
        if type(self.step_index) is not int or self.step_index < 0:
            raise ValueError(
                "FI-FI replay artifact residual step_index must be non-negative"
            )
        proofs = tuple(self.missing_proofs)
        if type(self.missing_proofs) is not tuple or not proofs or any(
            type(proof) is not str or not proof or proof != proof.strip()
            for proof in proofs
        ):
            raise ValueError(
                "FI-FI replay artifact residual requires canonical missing proofs"
            )
        if proofs != tuple(dict.fromkeys(proofs)):
            raise ValueError(
                "FI-FI replay artifact residual proofs must be unique"
            )
        if self.rule_id != FI_FI_REPLAY_ARTIFACT_RESIDUAL_RULE_ID:
            raise ValueError("unexpected FI-FI replay artifact residual rule")
        object.__setattr__(self, "missing_proofs", proofs)

    def to_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "parent_id": self.parent_id,
            "amendment_id": self.amendment_id,
            "step_index": self.step_index,
            "reason": self.reason,
            "missing_proofs": list(self.missing_proofs),
            "safe_default": "preserve_residual_without_replay_mutation",
            "replay_authorized": False,
        }


def _replay_transition_ref(
    *,
    parent_id: str,
    amendment_id: str,
    step_index: int,
    replay_before_state_root: str,
    replay_after_state_root: str,
) -> str:
    """Return a replay-only transition identity independent of oracle evidence."""

    for field_name, value in (
        ("parent_id", parent_id),
        ("amendment_id", amendment_id),
        ("replay_before_state_root", replay_before_state_root),
        ("replay_after_state_root", replay_after_state_root),
    ):
        if type(value) is not str or not value.strip():
            raise ValueError(f"{field_name} is required for a replay transition ref")
    if type(step_index) is not int or step_index < 0:
        raise ValueError("step_index must be non-negative for a replay transition ref")
    payload = json.dumps(
        {
            "rule_id": FI_FI_REPLAY_TRANSITION_REF_RULE_ID,
            "parent_id": parent_id,
            "amendment_id": amendment_id,
            "step_index": step_index,
            "replay_before": replay_before_state_root,
            "replay_after": replay_after_state_root,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "fi-fi-replay-transition:" + hashlib.sha256(payload).hexdigest()[:32]


class FiFiReplayTransitionArtifactCollector:
    """Emit inert replay transition artifacts at complete FI checkpoints.

    The collector owns sequencing and the fail-closed handoff only.  It does
    not derive account roots from raw signals, use oracle roots as substitutes,
    or authorize cache reuse.  A future frontend-owned root producer supplies
    the exact account resolution; until then every checkpoint remains visible
    as a typed residual.
    """

    def __init__(
        self,
        *,
        parent_id: str,
        initial_replay_state_root: str,
        account_root_provider: Callable[
            [ReplayCheckpoint], FiFiTransitionAccountRootResolution
        ],
        artifacts_out: list[ReplayTransitionArtifactV0],
        residuals_out: list[FiFiReplayTransitionArtifactResidual],
    ) -> None:
        if type(parent_id) is not str or not parent_id.strip():
            raise ValueError("FI-FI replay artifact collector parent_id is required")
        if (
            type(initial_replay_state_root) is not str
            or not initial_replay_state_root.strip()
        ):
            raise ValueError(
                "FI-FI replay artifact collector requires an explicit initial root"
            )
        if not callable(account_root_provider):
            raise TypeError("FI-FI replay artifact collector requires a root provider")
        if type(artifacts_out) is not list or type(residuals_out) is not list:
            raise TypeError(
                "FI-FI replay artifact collector outputs must be exact lists"
            )
        self._parent_id = parent_id
        self._account_root_provider = account_root_provider
        self._artifacts_out = artifacts_out
        self._residuals_out = residuals_out
        self._previous_replay_state_root = _replay_state_root(
            "initial_replay_state_root", initial_replay_state_root
        )
        self._last_step_index = -1
        self._total_steps: int | None = None
        self._seen_amendments: set[str] = set()

    def _append_residual(
        self,
        checkpoint: ReplayCheckpoint,
        *,
        reason: str,
        missing_proofs: tuple[str, ...],
    ) -> None:
        self._residuals_out.append(
            FiFiReplayTransitionArtifactResidual(
                parent_id=self._parent_id,
                amendment_id=checkpoint.amendment_id,
                step_index=checkpoint.step_index,
                reason=reason,
                missing_proofs=missing_proofs,
            )
        )

    def __call__(self, checkpoint: ReplayCheckpoint) -> None:
        if type(checkpoint) is not ReplayCheckpoint:
            raise TypeError(
                "FI-FI replay artifact collector requires an exact ReplayCheckpoint"
            )
        if checkpoint.parent_id != self._parent_id:
            raise ValueError(
                "FI-FI replay artifact collector received a different parent_id"
            )
        if checkpoint.step_index != self._last_step_index + 1:
            raise ValueError(
                "FI-FI replay artifact collector requires contiguous step indexes"
            )
        if self._total_steps is None:
            self._total_steps = checkpoint.total_steps
        elif checkpoint.total_steps != self._total_steps:
            raise ValueError(
                "FI-FI replay artifact collector received inconsistent total_steps"
            )
        if checkpoint.amendment_id in self._seen_amendments:
            raise ValueError(
                "FI-FI replay artifact collector received a duplicate amendment"
            )
        self._seen_amendments.add(checkpoint.amendment_id)
        self._last_step_index = checkpoint.step_index

        replay_after = _replay_state_root(
            "checkpoint.replay_after_state_root",
            structural_subtree_hash(checkpoint.require_ir_snapshot()),
        )
        replay_before = self._previous_replay_state_root
        self._previous_replay_state_root = replay_after

        if checkpoint.signal_offsets is None:
            self._append_residual(
                checkpoint,
                reason="checkpoint is not at the complete signal boundary",
                missing_proofs=("checkpoint_signal_offsets",),
            )
            return

        resolution = self._account_root_provider(checkpoint)
        if type(resolution) is not FiFiTransitionAccountRootResolution:
            raise TypeError(
                "FI-FI replay artifact root provider must return an exact "
                "FiFiTransitionAccountRootResolution"
            )
        if resolution.roots is None:
            self._append_residual(
                checkpoint,
                reason=resolution.reason,
                missing_proofs=resolution.missing_proofs,
            )
            return

        roots = resolution.roots
        transition_ref = _replay_transition_ref(
            parent_id=self._parent_id,
            amendment_id=checkpoint.amendment_id,
            step_index=checkpoint.step_index,
            replay_before_state_root=replay_before,
            replay_after_state_root=replay_after,
        )
        self._artifacts_out.append(
            ReplayTransitionArtifactV0(
                transition_ref=transition_ref,
                checkpoint_ref="fi-fi-replay-checkpoint:" + transition_ref,
                atomic_group_ref="",
                pre_state_root=replay_before,
                post_state_root=replay_after,
                operation_root=roots.operation_root,
                apply_policy_root=roots.apply_policy_root,
                profile_root=roots.profile_root,
                implementation_root=roots.implementation_root,
                receipt_root=roots.receipt_root,
                audit_root=roots.audit_root,
                migration_root=roots.migration_root,
                lineage_root=roots.lineage_root,
                temporal_root=roots.temporal_root,
                evidence_root=roots.evidence_root,
                residual_root=roots.residual_root,
                finding_root=roots.finding_root,
                coverage_root=roots.coverage_root,
                dependency_refs=roots.dependency_refs,
            )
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
    "FI_FI_REPLAY_ARTIFACT_RESIDUAL_RULE_ID",
    "FI_FI_REPLAY_TRANSITION_REF_RULE_ID",
    "FI_FI_CHECKPOINT_ROOTS_RULE_ID",
    "FiFiCheckpointCapture",
    "FiFiCheckpointResidual",
    "FiFiFirstTransitionCheckpointCollector",
    "FiFiOracleCheckpointRoots",
    "FiFiReplayTransitionArtifactCollector",
    "FiFiReplayTransitionArtifactResidual",
    "FiFiTransitionAccountRoots",
    "FiFiTransitionAccountRootResolution",
    "FI_FI_TRANSITION_ACCOUNT_ROOTS_RULE_ID",
]
