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

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast


TRANSITION_ARTIFACT_SCHEMA = "lawvm.transition_artifact.v0"
TRANSITION_KEY_SCHEMA = "lawvm.transition_key.v0"


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is not allowed: {value!r}")


def _required_text(name: str, value: object, *, allow_empty: bool = False) -> str:
    if type(value) is not str:
        raise TypeError(f"{name} must be exactly str")
    if not allow_empty and not value:
        raise ValueError(f"{name} must be non-empty")
    if value != value.strip():
        raise ValueError(f"{name} must not have surrounding whitespace")
    return value


def _required_hash(name: str, value: object) -> str:
    text = _required_text(name, value)
    if not text.startswith("sha256:"):
        raise ValueError(f"{name} must use sha256: prefix")
    digest = text.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"{name} must be lowercase sha256 hex")
    return text


def _required_mapping(value: object, *, name: str) -> dict[str, object]:
    if type(value) is not dict:
        raise ValueError(f"{name} must be an object")
    return cast(dict[str, object], value)


def _required_string_list(value: object, *, name: str) -> tuple[str, ...]:
    if type(value) is not list or not all(type(item) is str for item in value):
        raise ValueError(f"{name} must be a string array")
    result = tuple(cast(str, item) for item in value)
    if any(not item or item != item.strip() for item in result):
        raise ValueError(f"{name} must contain canonical non-empty strings")
    if result != tuple(sorted(set(result))):
        raise ValueError(f"{name} must be sorted and unique")
    return result


@dataclass(frozen=True, slots=True)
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
        ):
            _required_hash(
                f"ReplayTransitionArtifactV0.{field_name}",
                getattr(self, field_name),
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

    def to_wire(self) -> Mapping[str, object]:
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
    def from_bytes(cls, raw: bytes) -> "ReplayTransitionArtifactV0":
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


__all__ = ["TRANSITION_ARTIFACT_SCHEMA", "TRANSITION_KEY_SCHEMA", "ReplayTransitionArtifactV0"]
