"""Detached, inert transition artifacts for checkpoint/suffix replay shadows.

The incremental replay plan needs a representation for one exact governed state
transition before it can safely reuse a prefix.  This carrier is deliberately
only that representation: it does not contain an ``IRNode``, a mutable
workspace, a callback, or a permit.  A cache hit must still pass the phase-local
admission and complete-account comparison owned by the replay frontend.

All account planes are explicit.  An implementation may use an empty-account
root for a plane that has no rows, but it may not omit the plane or let a
checkpoint root stand in for a receipt/audit/finding root.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

from lawvm.substrate.canonical_json import JsonValue
from lawvm.contracts import WireValue
from lawvm.core.ir_helpers import structural_subtree_hash
from lawvm.core.replay_contracts import (
    ReplayCheckpoint,
    ReplayCheckpointSignalOffsets,
    ReplaySignalRange,
)

TRANSITION_ARTIFACT_SCHEMA = "lawvm.transition_artifact.v0"
TRANSITION_KEY_SCHEMA = "lawvm.transition_key.v0"


def _canonical_json(value: JsonValue) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _reject_duplicate_keys(pairs: list[tuple[str, JsonValue]]) -> Mapping[str, JsonValue]:
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not allowed: {value!r}")


def _required_text(name: str, value: JsonValue, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{name} must be exactly str")
    if not allow_empty and not value:
        raise ValueError(f"{name} must be non-empty")
    if value != value.strip():
        raise ValueError(f"{name} must not have surrounding whitespace")
    return value


def _required_hash(name: str, value: JsonValue) -> str:
    text = _required_text(name, value)
    if not text.startswith("sha256:"):
        raise ValueError(f"{name} must use sha256: prefix")
    digest = text.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"{name} must be lowercase sha256 hex")
    return text


def _required_mapping(value: JsonValue, *, name: str) -> Mapping[str, JsonValue]:
    if type(value) is not dict:
        raise ValueError(f"{name} must be an object")
    return value


def _required_string_list(value: JsonValue, *, name: str) -> tuple[str, ...]:
    if type(value) is not list or not all(type(item) is str for item in value):
        raise ValueError(f"{name} must be a string array")
    result = tuple(item for item in value)
    if any(not item or item != item.strip() for item in result):
        raise ValueError(f"{name} must contain canonical non-empty strings")
    if result != tuple(sorted(set(result))):
        raise ValueError(f"{name} must be sorted and unique")
    return result


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayTransitionArtifactV0:
    """Complete immutable account for one governed state transition.

    ``transition_key`` is derived from the exact state/operation/policy/profile
    tuple described by the incremental plan.  ``checkpoint_ref`` and
    ``atomic_group_ref`` keep prefix identity and same-moment grouping explicit;
    neither is interpreted as authority by this carrier.
    """

    transition_ref: str
    checkpoint_ref: str
    atomic_group_ref: str
    pre_state_root: str
    post_state_root: str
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
    schema: str = TRANSITION_ARTIFACT_SCHEMA

    def __post_init__(self) -> None:
        if self.schema != TRANSITION_ARTIFACT_SCHEMA:
            raise ValueError(f"unsupported transition artifact schema: {self.schema!r}")
        _required_text("ReplayTransitionArtifactV0.transition_ref", self.transition_ref)
        _required_text("ReplayTransitionArtifactV0.checkpoint_ref", self.checkpoint_ref)
        _required_text(
            "ReplayTransitionArtifactV0.atomic_group_ref",
            self.atomic_group_ref,
            allow_empty=True,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.pre_state_root",
            self.pre_state_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.post_state_root",
            self.post_state_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.operation_root",
            self.operation_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.apply_policy_root",
            self.apply_policy_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.profile_root",
            self.profile_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.implementation_root",
            self.implementation_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.receipt_root",
            self.receipt_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.audit_root",
            self.audit_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.migration_root",
            self.migration_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.lineage_root",
            self.lineage_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.temporal_root",
            self.temporal_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.evidence_root",
            self.evidence_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.residual_root",
            self.residual_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.finding_root",
            self.finding_root,
        )
        _required_hash(
            "ReplayTransitionArtifactV0.coverage_root",
            self.coverage_root,
        )
        dependencies = tuple(self.dependency_refs)
        if any(type(ref) is not str or not ref or ref != ref.strip() for ref in dependencies):
            raise ValueError("ReplayTransitionArtifactV0.dependency_refs must be canonical strings")
        if dependencies != tuple(sorted(set(dependencies))):
            raise ValueError(
                "ReplayTransitionArtifactV0.dependency_refs must be sorted and unique"
            )
        object.__setattr__(self, "dependency_refs", dependencies)

    @property
    def transition_key(self) -> str:
        """Return the exact governed transition identity used for lookup."""

        body = {
            "schema": TRANSITION_KEY_SCHEMA,
            "pre_state_root": self.pre_state_root,
            "operation_root": self.operation_root,
            "apply_policy_root": self.apply_policy_root,
            "profile_root": self.profile_root,
            "implementation_root": self.implementation_root,
        }
        return f"sha256:{hashlib.sha256(_canonical_json(body)).hexdigest()}"

    @property
    def digest(self) -> str:
        """Return the content identity of the complete transition account."""

        return f"sha256:{hashlib.sha256(self.canonical_bytes()).hexdigest()}"

    @property
    def complete_account_roots(self) -> tuple[str, ...]:
        """Return all governed output/evidence roots in stable plane order."""

        return (
            self.post_state_root,
            self.receipt_root,
            self.audit_root,
            self.migration_root,
            self.lineage_root,
            self.temporal_root,
            self.evidence_root,
            self.residual_root,
            self.finding_root,
            self.coverage_root,
        )

    def to_wire(self) -> Mapping[str, WireValue]:
        return {
            "schema": self.schema,
            "transition_ref": self.transition_ref,
            "checkpoint_ref": self.checkpoint_ref,
            "atomic_group_ref": self.atomic_group_ref,
            "pre_state_root": self.pre_state_root,
            "post_state_root": self.post_state_root,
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
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())

    @classmethod
    def from_bytes(cls, raw: bytes) -> "ReplayTransitionArtifactV0":  # pep649-forward-ref: runtime-name / icontract
        if type(raw) is not bytes:
            raise TypeError("ReplayTransitionArtifactV0.from_bytes expects bytes")
        try:
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_nonfinite_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("transition artifact is not valid UTF-8 JSON") from exc
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        row = _required_mapping(decoded, name="transition artifact")
        expected = {
            "schema",
            "transition_ref",
            "checkpoint_ref",
            "atomic_group_ref",
            "pre_state_root",
            "post_state_root",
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
            "dependency_refs",
        }
        if set(row) != expected:
            raise ValueError("transition artifact fields do not match schema")
        dependencies = _required_string_list(
            row["dependency_refs"], name="transition artifact dependency_refs"
        )
        artifact = cls(
            schema=_required_text("transition artifact schema", row["schema"]),
            transition_ref=_required_text(
                "transition artifact transition_ref", row["transition_ref"]
            ),
            checkpoint_ref=_required_text(
                "transition artifact checkpoint_ref", row["checkpoint_ref"]
            ),
            atomic_group_ref=_required_text(
                "transition artifact atomic_group_ref",
                row["atomic_group_ref"],
                allow_empty=True,
            ),
            **{
                field_name: _required_hash(
                    f"transition artifact {field_name}", row[field_name]
                )
                for field_name in (
                    "pre_state_root",
                    "post_state_root",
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
                )
            },
            dependency_refs=dependencies,
        )
        if artifact.canonical_bytes() != raw:
            raise ValueError("transition artifact is not canonically encoded")
        return artifact


TRANSITION_JOURNAL_RULE_ID = "lawvm.replay_transition_artifact_journal.v1"


def _signal_range_to_wire(value: JsonValue, *, path: str) -> dict[str, WireValue]:
    """Project one exact checkpoint signal range at the wire boundary."""

    if type(value) is not ReplaySignalRange:
        raise TypeError(f"{path} must be an exact ReplaySignalRange")
    return {"start": value.start, "end": value.end}


def _signal_offsets_to_wire(
    value: ReplayCheckpointSignalOffsets,
) -> dict[str, WireValue]:
    if type(value) is not ReplayCheckpointSignalOffsets:
        raise TypeError(
            "ReplayTransitionJournalEntry.signal_offsets must be an exact "
            "ReplayCheckpointSignalOffsets"
        )
    return {
        "compiled_ops": _signal_range_to_wire(
            value.compiled_ops,
            path="ReplayTransitionJournalEntry.signal_offsets.compiled_ops",
        ),
        "legal_operations": _signal_range_to_wire(
            value.legal_operations,
            path="ReplayTransitionJournalEntry.signal_offsets.legal_operations",
        ),
        "failed_ops": _signal_range_to_wire(
            value.failed_ops,
            path="ReplayTransitionJournalEntry.signal_offsets.failed_ops",
        ),
        "canonical_op_stages": _signal_range_to_wire(
            value.canonical_op_stages,
            path="ReplayTransitionJournalEntry.signal_offsets.canonical_op_stages",
        ),
        "findings": _signal_range_to_wire(
            value.findings,
            path="ReplayTransitionJournalEntry.signal_offsets.findings",
        ),
        "source_pathologies": _signal_range_to_wire(
            value.source_pathologies,
            path="ReplayTransitionJournalEntry.signal_offsets.source_pathologies",
        ),
        "write_audits": _signal_range_to_wire(
            value.write_audits,
            path="ReplayTransitionJournalEntry.signal_offsets.write_audits",
        ),
        "write_receipts": _signal_range_to_wire(
            value.write_receipts,
            path="ReplayTransitionJournalEntry.signal_offsets.write_receipts",
        ),
        "migration_events": _signal_range_to_wire(
            value.migration_events,
            path="ReplayTransitionJournalEntry.signal_offsets.migration_events",
        ),
        "temporal_events": _signal_range_to_wire(
            value.temporal_events,
            path="ReplayTransitionJournalEntry.signal_offsets.temporal_events",
        ),
        "source_effects": _signal_range_to_wire(
            value.source_effects,
            path="ReplayTransitionJournalEntry.signal_offsets.source_effects",
        ),
        "effect_relations": _signal_range_to_wire(
            value.effect_relations,
            path="ReplayTransitionJournalEntry.signal_offsets.effect_relations",
        ),
        "effect_lifecycle_events": _signal_range_to_wire(
            value.effect_lifecycle_events,
            path=(
                "ReplayTransitionJournalEntry.signal_offsets."
                "effect_lifecycle_events"
            ),
        ),
    }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayTransitionJournalResidual:
    """Typed refusal retained by an incomplete artifact journal.

    This is an evidence-plane row only.  It records why a checkpoint sequence
    cannot claim complete coverage; it never authorizes replay or supplies a
    substitute transition.
    """

    parent_id: str
    amendment_id: str
    step_index: int
    reason: str
    missing_proofs: tuple[str, ...]
    rule_id: str = TRANSITION_JOURNAL_RULE_ID

    def __post_init__(self) -> None:
        value = self.parent_id
        if type(value) is not str or not value.strip():
            raise ValueError(
                "ReplayTransitionJournalResidual.parent_id must be non-empty"
            )
        value = self.amendment_id
        if type(value) is not str or not value.strip():
            raise ValueError(
                "ReplayTransitionJournalResidual.amendment_id must be non-empty"
            )
        value = self.reason
        if type(value) is not str or not value.strip():
            raise ValueError(
                "ReplayTransitionJournalResidual.reason must be non-empty"
            )
        value = self.rule_id
        if type(value) is not str or not value.strip():
            raise ValueError(
                "ReplayTransitionJournalResidual.rule_id must be non-empty"
            )
        if self.rule_id != TRANSITION_JOURNAL_RULE_ID:
            raise ValueError("unexpected replay transition journal rule")
        if type(self.step_index) is not int or self.step_index < 0:
            raise ValueError(
                "ReplayTransitionJournalResidual.step_index must be non-negative"
            )
        proofs = self.missing_proofs
        if type(proofs) is not tuple or not proofs or any(
            type(proof) is not str or not proof.strip() for proof in proofs
        ):
            raise ValueError(
                "ReplayTransitionJournalResidual.missing_proofs must be a non-empty "
                "tuple of strings"
            )
        if proofs != tuple(sorted(set(proofs))):
            raise ValueError(
                "ReplayTransitionJournalResidual.missing_proofs must be sorted and unique"
            )
        object.__setattr__(self, "missing_proofs", proofs)

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.rule_id,
            "parent_id": self.parent_id,
            "amendment_id": self.amendment_id,
            "step_index": self.step_index,
            "reason": self.reason,
            "missing_proofs": list(self.missing_proofs),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayTransitionJournalEntry:
    """One exact artifact/checkpoint join in the observation journal."""

    parent_id: str
    amendment_id: str
    step_index: int
    total_steps: int
    artifact: ReplayTransitionArtifactV0
    signal_offsets: ReplayCheckpointSignalOffsets

    def __post_init__(self) -> None:
        value = self.parent_id
        if type(value) is not str or not value.strip():
            raise ValueError(
                "ReplayTransitionJournalEntry.parent_id must be non-empty"
            )
        value = self.amendment_id
        if type(value) is not str or not value.strip():
            raise ValueError(
                "ReplayTransitionJournalEntry.amendment_id must be non-empty"
            )
        for field_name, value in (
            ("step_index", self.step_index),
            ("total_steps", self.total_steps),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(
                    f"ReplayTransitionJournalEntry.{field_name} must be non-negative"
                )
        if self.total_steps == 0:
            raise ValueError(
                "ReplayTransitionJournalEntry.total_steps must be positive"
            )
        if self.step_index >= self.total_steps:
            raise ValueError(
                "ReplayTransitionJournalEntry.step_index must be less than total_steps"
            )
        if type(self.artifact) is not ReplayTransitionArtifactV0:
            raise TypeError(
                "ReplayTransitionJournalEntry.artifact must be an exact "
                "ReplayTransitionArtifactV0"
            )
        if type(self.signal_offsets) is not ReplayCheckpointSignalOffsets:
            raise TypeError(
                "ReplayTransitionJournalEntry.signal_offsets must be an exact "
                "ReplayCheckpointSignalOffsets"
            )

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "parent_id": self.parent_id,
            "amendment_id": self.amendment_id,
            "step_index": self.step_index,
            "total_steps": self.total_steps,
            "artifact": dict(self.artifact.to_wire()),
            "signal_offsets": _signal_offsets_to_wire(self.signal_offsets),
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReplayTransitionJournal:
    """Command-scoped, evidence-only sequence of complete transition artifacts.

    This carrier deliberately journals *existing* owner output.  It does not
    parse source, select operations, fold timelines, serve checkpoints, or
    authorize a cache hit.  An incomplete sequence remains inspectable through
    typed residuals and ``complete == False``.
    """

    parent_id: str
    total_steps: int
    entries: tuple[ReplayTransitionJournalEntry, ...]
    residuals: tuple[ReplayTransitionJournalResidual, ...] = ()
    rule_id: str = TRANSITION_JOURNAL_RULE_ID

    def __post_init__(self) -> None:
        if type(self.parent_id) is not str or not self.parent_id.strip():
            raise ValueError("ReplayTransitionJournal.parent_id must be non-empty")
        if type(self.rule_id) is not str or self.rule_id != TRANSITION_JOURNAL_RULE_ID:
            raise ValueError("unexpected replay transition journal rule")
        if type(self.total_steps) is not int or self.total_steps < 0:
            raise ValueError("ReplayTransitionJournal.total_steps must be non-negative")
        entries = self.entries
        residuals = self.residuals
        if type(entries) is not tuple or any(
            type(entry) is not ReplayTransitionJournalEntry for entry in entries
        ):
            raise TypeError(
                "ReplayTransitionJournal.entries must contain exact journal entries"
            )
        if type(residuals) is not tuple or any(
            type(residual) is not ReplayTransitionJournalResidual
            for residual in residuals
        ):
            raise TypeError(
                "ReplayTransitionJournal.residuals must contain exact journal residuals"
            )
        if len(entries) > self.total_steps:
            raise ValueError(
                "ReplayTransitionJournal.entries cannot exceed total_steps"
            )
        for residual in residuals:
            if residual.parent_id != self.parent_id:
                raise ValueError(
                    "ReplayTransitionJournal residual parent_id disagrees with journal"
                )
            if residual.step_index >= self.total_steps:
                raise ValueError(
                    "ReplayTransitionJournal residual step_index exceeds total_steps"
                )
        seen_amendments: set[str] = set()
        seen_transitions: set[str] = set()
        previous_post_root: str | None = None
        for expected_index, entry in enumerate(entries):
            if entry.parent_id != self.parent_id:
                raise ValueError(
                    "ReplayTransitionJournal entry parent_id disagrees with journal"
                )
            if entry.total_steps != self.total_steps:
                raise ValueError(
                    "ReplayTransitionJournal entry total_steps disagrees with journal"
                )
            if entry.step_index != expected_index:
                raise ValueError(
                    "ReplayTransitionJournal entries must be contiguous from step 0"
                )
            if entry.amendment_id in seen_amendments:
                raise ValueError(
                    "ReplayTransitionJournal contains a duplicate amendment_id"
                )
            if entry.artifact.transition_ref in seen_transitions:
                raise ValueError(
                    "ReplayTransitionJournal contains a duplicate transition_ref"
                )
            if (
                previous_post_root is not None
                and entry.artifact.pre_state_root != previous_post_root
            ):
                raise ValueError(
                    "ReplayTransitionJournal artifact state roots are not adjacent"
                )
            seen_amendments.add(entry.amendment_id)
            seen_transitions.add(entry.artifact.transition_ref)
            previous_post_root = entry.artifact.post_state_root
        if self.total_steps == 0 and entries:
            raise ValueError("an empty journal cannot contain entries")
        object.__setattr__(self, "entries", entries)
        object.__setattr__(self, "residuals", residuals)

    @classmethod
    def from_checkpoints_and_artifacts(
        cls,
        *,
        parent_id: str,
        checkpoints: tuple[ReplayCheckpoint, ...],
        artifacts: tuple[ReplayTransitionArtifactV0, ...],
        residuals: tuple[ReplayTransitionJournalResidual, ...] = (),
    ) -> ReplayTransitionJournal:
        """Join existing checkpoint and artifact owners without reinterpreting.

        The caller supplies the owner-produced immutable sequences.  This
        adapter only checks exact positional checkpoint order, complete signal
        offsets, and the artifact's post-state root against the authoritative
        checkpoint snapshot.  It never derives an operation, target, or
        authorization from the snapshot or artifact.
        """

        if type(parent_id) is not str or not parent_id.strip():
            raise ValueError("ReplayTransitionJournal.parent_id must be non-empty")
        if type(checkpoints) is not tuple or any(
            type(checkpoint) is not ReplayCheckpoint for checkpoint in checkpoints
        ):
            raise TypeError(
                "ReplayTransitionJournal.checkpoints must contain exact "
                "ReplayCheckpoint values"
            )
        if type(artifacts) is not tuple or any(
            type(artifact) is not ReplayTransitionArtifactV0 for artifact in artifacts
        ):
            raise TypeError(
                "ReplayTransitionJournal.artifacts must contain exact "
                "ReplayTransitionArtifactV0 values"
            )
        if len(checkpoints) != len(artifacts):
            raise ValueError(
                "ReplayTransitionJournal checkpoint/artifact populations must have "
                "equal length"
            )
        if not checkpoints:
            return cls(
                parent_id=parent_id,
                total_steps=0,
                entries=(),
                residuals=residuals,
            )

        total_steps = checkpoints[0].total_steps
        entries: list[ReplayTransitionJournalEntry] = []
        for expected_index, (checkpoint, artifact) in enumerate(
            zip(checkpoints, artifacts, strict=True)
        ):
            if checkpoint.parent_id != parent_id:
                raise ValueError(
                    "ReplayTransitionJournal checkpoint parent_id disagrees with "
                    "the requested parent"
                )
            if checkpoint.step_index != expected_index:
                raise ValueError(
                    "ReplayTransitionJournal checkpoints must be contiguous from step 0"
                )
            if checkpoint.total_steps != total_steps:
                raise ValueError(
                    "ReplayTransitionJournal checkpoints disagree on total_steps"
                )
            offsets = checkpoint.signal_offsets
            if offsets is None:
                raise ValueError(
                    "ReplayTransitionJournal checkpoint lacks complete signal offsets"
                )
            expected_post_root = "sha256:" + structural_subtree_hash(
                checkpoint.require_ir_snapshot()
            )
            if artifact.post_state_root != expected_post_root:
                raise ValueError(
                    "ReplayTransitionJournal artifact post-state root disagrees with "
                    "the authoritative checkpoint snapshot"
                )
            entries.append(
                ReplayTransitionJournalEntry(
                    parent_id=parent_id,
                    amendment_id=checkpoint.amendment_id,
                    step_index=checkpoint.step_index,
                    total_steps=total_steps,
                    artifact=artifact,
                    signal_offsets=offsets,
                )
            )
        return cls(
            parent_id=parent_id,
            total_steps=total_steps,
            entries=tuple(entries),
            residuals=residuals,
        )

    @property
    def complete(self) -> bool:
        """Whether every governed step is present without a typed residual."""

        return len(self.entries) == self.total_steps and not self.residuals

    @property
    def digest(self) -> str:
        """Return a deterministic evidence identity, never an authority token."""

        return f"sha256:{hashlib.sha256(self.canonical_bytes()).hexdigest()}"

    def to_wire(self) -> dict[str, WireValue]:
        return {
            "rule_id": self.rule_id,
            "parent_id": self.parent_id,
            "total_steps": self.total_steps,
            "entries": [entry.to_wire() for entry in self.entries],
            "residuals": [residual.to_wire() for residual in self.residuals],
            "complete": self.complete,
            "replay_authorized": False,
        }

    def canonical_bytes(self) -> bytes:
        return _canonical_json(self.to_wire())


__all__ = [
    "TRANSITION_ARTIFACT_SCHEMA",
    "TRANSITION_KEY_SCHEMA",
    "TRANSITION_JOURNAL_RULE_ID",
    "ReplayTransitionArtifactV0",
    "ReplayTransitionJournal",
    "ReplayTransitionJournalEntry",
    "ReplayTransitionJournalResidual",
]
