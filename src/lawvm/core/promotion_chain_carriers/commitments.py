"""Typed transition-context commitment (sol permit design 2026-07-16 §2.2).

The `TransitionContextDescriptor` root commits *the world the transition was
computed against*: the pinned before-state checkpoint, the deterministic runner
and apply revision, the exact schemas, the policy/profile/checker, the temporal
selection profile, and the dependency + revocation heads. It is one of the three
non-dossier roots a later `ExecutionPermit` binds — but on its own it is EVIDENCE
ONLY and authorizes nothing.

Every element reuses an existing typed identity rather than a caller-supplied
opaque string: the checkpoint reproduces the existing
`lawvm.materialization_checkpoint.v1` body, the runner id comes from
`DryRunTransitionProof.deterministic_runner_id`, the temporal profile is a
substrate `SelectionProfile` (its `profile_content_id` recomputed), and the heads
are the promotion `DependencyHead` (namespace-qualified so policy dependencies
cannot be confused with revocation-ledger heads). The root uses the substrate
`leaf_hash` algebra directly.

The `ExecutionSubjectDescriptor`, the closed transition account, and the four-root
permit v2 are separate later commits; the permit-as-authority commit gets a
mandatory sol adversarial pass before landing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lawvm.substrate.exporter import SCHEMA_CHECKPOINT
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.selection import SelectionProfile

from .hashing import (
    JsonValue,
    SCHEMA_TRANSITION_CONTEXT,
    _DOMAIN_PINNED_CHECKPOINT,
    _DOMAIN_TRANSITION_CONTEXT,
    _normalize_required,
    _require_hash,
)
from .types import DependencyHead, _normalize_dependencies


@dataclass(frozen=True, slots=True)
class PinnedCheckpoint:
    """The pinned before-state the transition was computed against.

    Reuses the existing ``lawvm.materialization_checkpoint.v1`` identity: the
    hashed body reproduces that checkpoint shape (schema + before-state root +
    node count + as-of), with the enclosing context adding ``work_id``.
    """

    work_id: str
    as_of: str
    before_state_root: str
    node_count: int
    checkpoint_leaf_hash: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "work_id", _normalize_required(self.work_id, "work_id"))
        object.__setattr__(self, "as_of", _normalize_required(self.as_of, "as_of"))
        object.__setattr__(
            self,
            "before_state_root",
            _require_hash(self.before_state_root, "before_state_root"),
        )
        if not isinstance(self.node_count, int) or isinstance(self.node_count, bool):
            raise TypeError("node_count must be an int")
        if self.node_count < 0:
            raise ValueError("node_count must be non-negative")
        object.__setattr__(
            self,
            "checkpoint_leaf_hash",
            leaf_hash(_DOMAIN_PINNED_CHECKPOINT, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_CHECKPOINT,
            "work_id": self.work_id,
            "as_of": self.as_of,
            "before_state_root": self.before_state_root,
            "node_count": self.node_count,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._identity_body(), "checkpoint_leaf_hash": self.checkpoint_leaf_hash}


@dataclass(frozen=True, slots=True)
class TransitionContextDescriptor:
    """Closed commitment to the runner/schema/policy/selection/heads context.

    EVIDENCE ONLY — authorizes nothing. Identity recomputes live on
    ``recompute_root()`` so a nested tamper (e.g. mutating the selection profile
    or a head) is caught rather than passing a stale cached root.
    """

    checkpoint: PinnedCheckpoint
    deterministic_runner_id: str
    apply_code_id: str
    schema_ids: tuple[str, ...]
    policy_id: str
    profile_id: str
    policy_profile_fingerprint: str
    checker_id: str
    temporal_selection_profile: SelectionProfile
    dependency_heads: tuple[DependencyHead, ...] = ()
    revocation_heads: tuple[DependencyHead, ...] = ()
    transition_context_root: str = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.checkpoint, PinnedCheckpoint):
            raise TypeError("checkpoint must be a PinnedCheckpoint")
        if not isinstance(self.temporal_selection_profile, SelectionProfile):
            raise TypeError("temporal_selection_profile must be a SelectionProfile")
        for field_name in (
            "deterministic_runner_id",
            "apply_code_id",
            "policy_id",
            "profile_id",
            "checker_id",
        ):
            object.__setattr__(
                self, field_name, _normalize_required(getattr(self, field_name), field_name)
            )
        object.__setattr__(
            self,
            "policy_profile_fingerprint",
            _require_hash(self.policy_profile_fingerprint, "policy_profile_fingerprint"),
        )
        schema_ids = tuple(
            _normalize_required(str(schema), f"schema_ids[{index}]")
            for index, schema in enumerate(self.schema_ids)
        )
        if not schema_ids:
            raise ValueError("schema_ids must not be empty")
        if len(set(schema_ids)) != len(schema_ids):
            raise ValueError("schema_ids contains duplicates")
        # Deterministic presentation: schemas are a set, not an ordered list.
        object.__setattr__(self, "schema_ids", tuple(sorted(schema_ids)))
        # The two head families are committed under distinct body keys
        # ("dependency_heads" vs "revocation_heads"), so a policy dependency and a
        # revocation-ledger head that happen to share a dependency_id do not
        # collide under one root; each tuple is independently sorted + dedup'd.
        object.__setattr__(
            self,
            "dependency_heads",
            _normalize_dependencies(self.dependency_heads, "dependency_heads"),
        )
        object.__setattr__(
            self,
            "revocation_heads",
            _normalize_dependencies(self.revocation_heads, "revocation_heads"),
        )
        object.__setattr__(
            self,
            "transition_context_root",
            leaf_hash(_DOMAIN_TRANSITION_CONTEXT, self._identity_body()),
        )

    def _identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_TRANSITION_CONTEXT,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "checkpoint": self.checkpoint.to_canonical_dict(),
            "deterministic_runner_id": self.deterministic_runner_id,
            "apply_code_id": self.apply_code_id,
            "schema_ids": list(self.schema_ids),
            "policy_id": self.policy_id,
            "profile_id": self.profile_id,
            "policy_profile_fingerprint": self.policy_profile_fingerprint,
            "checker_id": self.checker_id,
            "temporal_selection_profile": self.temporal_selection_profile.to_canonical_dict(),
            "temporal_selection_profile_content_id": (
                self.temporal_selection_profile.profile_content_id
            ),
            "dependency_heads": [head.to_canonical_dict() for head in self.dependency_heads],
            "revocation_heads": [head.to_canonical_dict() for head in self.revocation_heads],
        }

    def recompute_root(self) -> str:
        return leaf_hash(_DOMAIN_TRANSITION_CONTEXT, self._identity_body())

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {
            **self._identity_body(),
            "transition_context_root": self.transition_context_root,
        }
