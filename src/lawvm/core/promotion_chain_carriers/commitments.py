"""Typed transition-context commitment (transition-account design 2026-07-16 §2.2).

The `TransitionContextDescriptor` root commits *the world the transition was
computed against*: the pinned before-state checkpoint, the deterministic runner
and apply revision, the exact schemas, the policy/profile/checker, the temporal
selection profile, and the dependency + revocation heads. It is one of the three
non-dossier roots a later `ExecutionPermit` binds — but on its own it is EVIDENCE
ONLY and authorizes nothing.

In v1, every element reuses an existing typed identity rather than a
caller-supplied opaque string: the checkpoint reproduces the existing
`lawvm.materialization_checkpoint.v1` body. The v2 checkpoint is deliberately a
sibling identity over an attrs-complete snapshot and explicit selection
coordinates. The runner id comes from
`DryRunTransitionProof.deterministic_runner_id`, the temporal profile is a
substrate `SelectionProfile` (its `profile_content_id` recomputed), and the heads
are the promotion `DependencyHead` (namespace-qualified so policy dependencies
cannot be confused with revocation-ledger heads). The root uses the substrate
`leaf_hash` algebra directly.

The `ExecutionSubjectDescriptor`, the closed transition account, and the four-root
permit v2 are separate later commits; the permit-as-authority commit gets a
mandatory adversarial pass before landing.
"""

from datetime import date
from dataclasses import dataclass, field
from collections.abc import Callable
from enum import Enum
from threading import RLock
from typing import TypeVar

from lawvm.substrate.exporter import SCHEMA_CHECKPOINT
from lawvm.substrate.canonical_json import nfc
from lawvm.substrate.roots import leaf_hash, set_root
from lawvm.substrate.selection import SCHEMA_SELECTION_PROFILE, SelectionProfile
from lawvm.core.provenance_graph import ArtifactRef

from .hashing import (
    JsonValue,
    SCHEMA_PINNED_STATE_CHECKPOINT_V2,
    SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
    SCHEMA_TRANSITION_CONTEXT,
    SCHEMA_TRANSITION_CONTEXT_V2,
    _DOMAIN_PINNED_STATE_CHECKPOINT_V2,
    _DOMAIN_POLICY_PROFILE_BINDING_V2,
    _DOMAIN_SEMANTIC_REGISTRY_MEMBER,
    _DOMAIN_SEMANTIC_REGISTRY_SNAPSHOT,
    _DOMAIN_PINNED_CHECKPOINT,
    _DOMAIN_TRANSITION_CONTEXT,
    _DOMAIN_TRANSITION_CONTEXT_V2,
    _normalize_required,
    _require_hash,
    is_content_hash,
)
from .state_snapshot import SCHEMA_IR_STATE_SNAPSHOT, ImmutableIRStateSnapshot
from .types import DependencyHead, DependencyStatus, _normalize_dependencies

_CaptureValue = TypeVar("_CaptureValue")

class StableCaptureGenerationChanged(ValueError):
    """A compliant mutation advanced a capture boundary during a read."""


class PinnedStateCheckpointMatchStatus(Enum):
    """Closed result of revalidating two exact checkpoint identities.

    This is an evidence-plane comparison only. ``MATCHED`` does not reserve,
    advance, or authorize mutation of a namespace head.
    """

    MATCHED = "matched"
    MISMATCHED = "mismatched"
    INVALID = "invalid"

    def __bool__(self) -> bool:
        raise TypeError(
            "checkpoint match status has no truth value; compare an exact enum arm"
        )


class StableCaptureBoundary:
    """Shared synchronization/generation boundary for coupled carrier inputs.

    Every mutation of an input participating in a capture MUST use ``mutate``.
    Direct ``object.__setattr__`` writes that bypass this boundary violate the
    same exclusive-ownership precondition as an IR snapshot bypass mutation.
    """

    __slots__ = ("_generation", "_lock")

    def __init__(self) -> None:
        self._lock = RLock()
        self._generation = 0

    def capture(self, reader: Callable[[], _CaptureValue]) -> _CaptureValue:
        with self._lock:
            generation = self._generation
            value = reader()
            if self._generation != generation:
                raise StableCaptureGenerationChanged(
                    "capture boundary generation changed during capture"
                )
            return value

    def mutate(self, mutation: Callable[[], _CaptureValue]) -> _CaptureValue:
        with self._lock:
            try:
                return mutation()
            finally:
                self._generation += 1


def _exact_required(value: JsonValue, field_name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if not value or value != value.strip():
        raise ValueError(f"{field_name} must be non-empty canonical trimmed text")
    if nfc(value) != value:
        raise ValueError(f"{field_name} must be NFC-normalized")
    return value


def _exact_optional(value: JsonValue, field_name: str) -> str:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if value != value.strip():
        raise ValueError(f"{field_name} must be canonical trimmed text")
    if nfc(value) != value:
        raise ValueError(f"{field_name} must be NFC-normalized")
    return value


def _exact_hash(value: JsonValue, field_name: str) -> str:
    text = _exact_required(value, field_name)
    if not is_content_hash(text):
        raise ValueError(f"{field_name} must be a canonical sha256 content hash")
    return text


def _exact_date(value: JsonValue, field_name: str) -> str:
    text = _exact_required(value, field_name)
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a canonical YYYY-MM-DD date") from exc
    if parsed.isoformat() != text:
        raise ValueError(f"{field_name} must be a canonical YYYY-MM-DD date")
    return text


def _owned_profile(profile: SelectionProfile) -> SelectionProfile:
    if type(profile) is not SelectionProfile:
        raise TypeError("temporal_selection_profile must be exactly SelectionProfile")
    profile_id = _exact_required(
        profile.profile_id, "temporal_selection_profile.profile_id"
    )
    effect_date_axis = _exact_required(
        profile.effect_date_axis, "temporal_selection_profile.effect_date_axis"
    )
    account_axis = _exact_required(
        profile.account_axis, "temporal_selection_profile.account_axis"
    )
    branch_axis = _exact_required(
        profile.branch_axis, "temporal_selection_profile.branch_axis"
    )
    scope_policy = _exact_required(
        profile.scope_policy, "temporal_selection_profile.scope_policy"
    )
    contingency_policy = _exact_required(
        profile.contingency_policy,
        "temporal_selection_profile.contingency_policy",
    )
    retroactivity_policy = _exact_required(
        profile.retroactivity_policy,
        "temporal_selection_profile.retroactivity_policy",
    )
    ultra_activity_policy = _exact_required(
        profile.ultra_activity_policy,
        "temporal_selection_profile.ultra_activity_policy",
    )
    description = _exact_optional(
        profile.description, "temporal_selection_profile.description"
    )
    return SelectionProfile(
        profile_id=profile_id,
        effect_date_axis=effect_date_axis,
        account_axis=account_axis,
        branch_axis=branch_axis,
        scope_policy=scope_policy,
        contingency_policy=contingency_policy,
        retroactivity_policy=retroactivity_policy,
        ultra_activity_policy=ultra_activity_policy,
        description=description,
    )


def _owned_untyped_artifact_ref[T](reference: T, field_name: str) -> ArtifactRef:
    if type(reference) is not ArtifactRef:
        raise TypeError(f"{field_name} must be exactly ArtifactRef")
    artifact_type = _exact_required(reference.artifact_type, f"{field_name}.artifact_type")
    artifact_id = _exact_required(reference.artifact_id, f"{field_name}.artifact_id")
    content_hash = _exact_hash(reference.content_hash, f"{field_name}.content_hash")
    return ArtifactRef(
        artifact_type=artifact_type,
        artifact_id=artifact_id,
        content_hash=content_hash,
    )


def _owned_artifact_ref[T](
    reference: T,
    field_name: str,
    expected_artifact_type: str,
) -> ArtifactRef:
    owned = _owned_untyped_artifact_ref(reference, field_name)
    if owned.artifact_type != expected_artifact_type:
        raise ValueError(
            f"{field_name}.artifact_type must be {expected_artifact_type!r}"
        )
    return owned


def _artifact_ref_body(reference: ArtifactRef) -> dict[str, JsonValue]:
    return {
        "artifact_type": reference.artifact_type,
        "artifact_id": reference.artifact_id,
        "content_hash": reference.content_hash,
    }


def _owned_schema_refs[T](values: T) -> tuple[ArtifactRef, ...]:
    if type(values) is not tuple:
        raise TypeError("schema_refs must be exactly tuple")
    refs = tuple(
        _owned_artifact_ref(value, f"schema_refs[{index}]", "schema")
        for index, value in enumerate(values)
    )
    ordered = tuple(sorted(refs, key=lambda ref: ref.artifact_id))
    ids = tuple(ref.artifact_id for ref in ordered)
    if len(ids) != len(set(ids)):
        raise ValueError("schema_refs contains duplicate artifact_id values")
    return ordered


def _owned_registry_refs[T](values: T) -> tuple[ArtifactRef, ...]:
    if type(values) is not tuple:
        raise TypeError("semantic registry refs must be exactly tuple")
    refs = tuple(
        _owned_untyped_artifact_ref(value, f"semantic_registry.refs[{index}]")
        for index, value in enumerate(values)
    )
    ordered = tuple(sorted(refs, key=lambda ref: (ref.artifact_type, ref.artifact_id)))
    locators = tuple((ref.artifact_type, ref.artifact_id) for ref in ordered)
    if len(locators) != len(set(locators)):
        raise ValueError("semantic registry contains duplicate artifact locators")
    return ordered


def _owned_heads[T](values: T, field_name: str) -> tuple[DependencyHead, ...]:
    if type(values) is not tuple:
        raise TypeError(f"{field_name} must be exactly tuple")
    captured: list[DependencyHead] = []
    for index, head in enumerate(values):
        path = f"{field_name}[{index}]"
        if type(head) is not DependencyHead:
            raise TypeError(f"{path} must be exactly DependencyHead")
        dependency_id = _exact_required(head.dependency_id, f"{path}.dependency_id")
        head_hash = _exact_hash(head.head_hash, f"{path}.head_hash")
        if type(head.dependency_status) is not DependencyStatus:
            raise TypeError(f"{path}.dependency_status must be exactly DependencyStatus")
        superseded = _exact_optional(head.superseded_by_head, f"{path}.superseded_by_head")
        if superseded:
            _exact_hash(superseded, f"{path}.superseded_by_head")
        captured.append(
            DependencyHead(
                dependency_id=dependency_id,
                head_hash=head_hash,
                dependency_status=head.dependency_status,
                superseded_by_head=superseded,
            )
        )
    captured.sort(key=lambda item: item.dependency_id)
    ids = [item.dependency_id for item in captured]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{field_name} contains duplicate dependency_id values")
    return tuple(captured)


@dataclass(frozen=True, slots=True, kw_only=True, init=False, match_args=False)
class SemanticRegistrySnapshot:
    """Owned evidence-plane registry over immutable semantic artifacts."""

    refs: tuple[ArtifactRef, ...]
    _capture_boundary: StableCaptureBoundary = field(repr=False)

    authorizes_mutation = False
    schema = SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT

    def __init__(
        self,
        *,
        refs: tuple[ArtifactRef, ...],
        capture_boundary: StableCaptureBoundary,
    ) -> None:
        if type(capture_boundary) is not StableCaptureBoundary:
            raise TypeError("capture_boundary must be exactly StableCaptureBoundary")

        def capture_refs() -> tuple[ArtifactRef, ...]:
            first = _owned_registry_refs(refs)
            second = _owned_registry_refs(refs)
            if first != second:
                raise ValueError("semantic registry changed during stable input capture")
            return second

        owned = capture_boundary.capture(capture_refs)
        object.__setattr__(self, "refs", owned)
        object.__setattr__(self, "_capture_boundary", capture_boundary)

    def _validated_refs(self) -> tuple[ArtifactRef, ...]:
        boundary = self._capture_boundary
        if type(boundary) is not StableCaptureBoundary:
            raise TypeError("semantic registry capture boundary is invalid")

        def capture_refs() -> tuple[ArtifactRef, ...]:
            source_refs = self.refs
            refs = _owned_registry_refs(source_refs)
            if refs != source_refs:
                raise ValueError("semantic registry refs must be in canonical order")
            return refs

        return boundary.capture(capture_refs)

    @property
    def registry_root(self) -> str:
        member_hashes = tuple(
            leaf_hash(_DOMAIN_SEMANTIC_REGISTRY_MEMBER, _artifact_ref_body(reference))
            for reference in self._validated_refs()
        )
        return set_root(_DOMAIN_SEMANTIC_REGISTRY_SNAPSHOT, member_hashes)

    def contains(self, reference: ArtifactRef) -> bool:
        owned = _owned_untyped_artifact_ref(reference, "registry membership reference")
        key = (owned.artifact_type, owned.artifact_id, owned.content_hash)
        return key in {
            (ref.artifact_type, ref.artifact_id, ref.content_hash)
            for ref in self._validated_refs()
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        refs = self._validated_refs()
        return {
            "schema": SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "refs": [_artifact_ref_body(reference) for reference in refs],
            "registry_root": set_root(
                _DOMAIN_SEMANTIC_REGISTRY_SNAPSHOT,
                tuple(
                    leaf_hash(
                        _DOMAIN_SEMANTIC_REGISTRY_MEMBER,
                        _artifact_ref_body(reference),
                    )
                    for reference in refs
                ),
            ),
        }


def _owned_semantic_registry(
    registry: SemanticRegistrySnapshot,
) -> SemanticRegistrySnapshot:
    if type(registry) is not SemanticRegistrySnapshot:
        raise TypeError("semantic_registry must be exactly SemanticRegistrySnapshot")
    return SemanticRegistrySnapshot(
        refs=registry._validated_refs(),
        capture_boundary=registry._capture_boundary,
    )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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
        object.__setattr__(self, "before_state_root",
            _require_hash(self.before_state_root, "before_state_root"),
        )
        if not isinstance(self.node_count, int) or isinstance(self.node_count, bool):
            raise TypeError("node_count must be an int")
        if self.node_count < 0:
            raise ValueError("node_count must be non-negative")
        object.__setattr__(self, "checkpoint_leaf_hash",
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


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ValidatedCheckpointCapture:
    state_namespace_id: str
    before_state: ImmutableIRStateSnapshot
    head_generation: int
    parent_checkpoint_id: str
    work_id: str
    branch_id: str
    account_version_ref: ArtifactRef
    scope_query_ref: ArtifactRef
    as_of: str
    state_snapshot_schema: str

    def identity_body(self) -> dict[str, JsonValue]:
        return {
            "schema": SCHEMA_PINNED_STATE_CHECKPOINT_V2,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "state_namespace_id": self.state_namespace_id,
            "head_generation": self.head_generation,
            "parent_checkpoint_id": self.parent_checkpoint_id,
            "work_id": self.work_id,
            "branch_id": self.branch_id,
            "account_version_ref": _artifact_ref_body(self.account_version_ref),
            "scope_query_ref": _artifact_ref_body(self.scope_query_ref),
            "as_of": self.as_of,
            "state_snapshot_schema": self.state_snapshot_schema,
            "before_state_snapshot_root": self.before_state.snapshot_root,
            "node_count": self.before_state.node_count,
        }


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _CheckpointNestedInputs:
    before_state: ImmutableIRStateSnapshot
    account_version_ref: ArtifactRef
    scope_query_ref: ArtifactRef

    def comparison_body(self) -> dict[str, JsonValue]:
        return {
            "state_root": self.before_state.snapshot_root,
            "node_count": self.before_state.node_count,
            "account_version_ref": _artifact_ref_body(self.account_version_ref),
            "scope_query_ref": _artifact_ref_body(self.scope_query_ref),
        }


class _OwnedCheckpointCopyMint:
    """Private construction token for owned checkpoint copies."""


_OWNED_CHECKPOINT_COPY_MINT = _OwnedCheckpointCopyMint()


@dataclass(frozen=True, slots=True, kw_only=True, init=False, match_args=False)
class PinnedStateCheckpointV2:
    """ABA-safe checkpoint over the attrs-complete IR snapshot recipe.

    This is a sibling of, not a reinterpretation of, :class:`PinnedCheckpoint`.
    Its constructor derives state identity from an already-owned immutable
    snapshot; callers cannot inject an opaque root or node count.  It is still
    evidence only: a state store must independently enforce namespace head,
    generation, and parent continuity before any later authority boundary.
    """

    state_namespace_id: str
    _before_state: ImmutableIRStateSnapshot = field(repr=False)
    _capture_boundary: StableCaptureBoundary = field(repr=False)
    head_generation: int
    parent_checkpoint_id: str
    work_id: str
    branch_id: str
    account_version_ref: ArtifactRef
    scope_query_ref: ArtifactRef
    as_of: str
    state_snapshot_schema: str
    before_state_snapshot_root: str
    node_count: int

    authorizes_mutation = False
    schema = SCHEMA_PINNED_STATE_CHECKPOINT_V2

    def __init__(
        self,
        *,
        before_state: ImmutableIRStateSnapshot | None = None,
        state_namespace_id: str = "",
        head_generation: int = -1,
        work_id: str = "",
        branch_id: str = "",
        account_version_ref: ArtifactRef | None = None,
        scope_query_ref: ArtifactRef | None = None,
        capture_boundary: StableCaptureBoundary | None = None,
        as_of: str = "",
        parent_checkpoint_id: str = "",
        _from_validated_capture: _ValidatedCheckpointCapture | None = None,
        _from_capture_boundary: StableCaptureBoundary | None = None,
        _owned_copy_mint: _OwnedCheckpointCopyMint | None = None,
    ) -> None:
        if _owned_copy_mint is _OWNED_CHECKPOINT_COPY_MINT:
            if _from_validated_capture is None or _from_capture_boundary is None:
                raise TypeError(
                    "owned checkpoint copy mint requires validated capture inputs"
                )
            capture = _from_validated_capture
            object.__setattr__(self, "state_namespace_id", capture.state_namespace_id)
            object.__setattr__(self, "_before_state", capture.before_state)
            object.__setattr__(self, "_capture_boundary", _from_capture_boundary)
            object.__setattr__(self, "head_generation", capture.head_generation)
            object.__setattr__(
                self, "parent_checkpoint_id", capture.parent_checkpoint_id
            )
            object.__setattr__(self, "work_id", capture.work_id)
            object.__setattr__(self, "branch_id", capture.branch_id)
            object.__setattr__(
                self, "account_version_ref", capture.account_version_ref
            )
            object.__setattr__(self, "scope_query_ref", capture.scope_query_ref)
            object.__setattr__(self, "as_of", capture.as_of)
            object.__setattr__(
                self, "state_snapshot_schema", capture.state_snapshot_schema
            )
            object.__setattr__(
                self,
                "before_state_snapshot_root",
                capture.before_state.snapshot_root,
            )
            object.__setattr__(self, "node_count", capture.before_state.node_count)
            return
        if before_state is None:
            raise TypeError("before_state is required")
        if account_version_ref is None or scope_query_ref is None:
            raise TypeError("account_version_ref and scope_query_ref are required")
        if capture_boundary is None:
            raise TypeError("capture_boundary is required")
        if type(before_state) is not ImmutableIRStateSnapshot:
            raise TypeError("before_state must be exactly ImmutableIRStateSnapshot")
        if type(capture_boundary) is not StableCaptureBoundary:
            raise TypeError("capture_boundary must be exactly StableCaptureBoundary")
        def capture_nested_inputs() -> _CheckpointNestedInputs:
            return _CheckpointNestedInputs(
                before_state=ImmutableIRStateSnapshot(
                    exclusively_owned_root=before_state.to_ir_node()
                ),
                account_version_ref=_owned_artifact_ref(
                    account_version_ref, "account_version_ref", "account_version"
                ),
                scope_query_ref=_owned_artifact_ref(
                    scope_query_ref, "scope_query_ref", "scope_query"
                ),
            )

        def stable_nested_inputs() -> _CheckpointNestedInputs:
            first_nested = capture_nested_inputs()
            owned_nested = capture_nested_inputs()
            if first_nested.comparison_body() != owned_nested.comparison_body():
                raise ValueError("checkpoint nested inputs changed during stable capture")
            return owned_nested

        owned_nested = capture_boundary.capture(stable_nested_inputs)
        owned_state = owned_nested.before_state
        owned_account_ref = owned_nested.account_version_ref
        owned_scope_ref = owned_nested.scope_query_ref
        snapshot_root = owned_state.snapshot_root
        node_count = owned_state.node_count
        namespace = _exact_required(state_namespace_id, "state_namespace_id")
        if type(head_generation) is not int:
            raise TypeError("head_generation must be exactly int")
        if head_generation < 0:
            raise ValueError("head_generation must be non-negative")
        parent = _exact_optional(parent_checkpoint_id, "parent_checkpoint_id")
        if head_generation == 0 and parent:
            raise ValueError("generation zero must not name parent_checkpoint_id")
        if head_generation > 0:
            parent = _exact_hash(parent, "parent_checkpoint_id")
        object.__setattr__(self, "state_namespace_id", namespace)
        object.__setattr__(self, "_before_state", owned_state)
        object.__setattr__(self, "_capture_boundary", capture_boundary)
        object.__setattr__(self, "head_generation", head_generation)
        object.__setattr__(self, "parent_checkpoint_id", parent)
        object.__setattr__(self, "work_id", _exact_required(work_id, "work_id"))
        object.__setattr__(self, "branch_id", _exact_required(branch_id, "branch_id"))
        object.__setattr__(self, "account_version_ref",
            owned_account_ref,
        )
        object.__setattr__(self, "scope_query_ref",
            owned_scope_ref,
        )
        object.__setattr__(self, "as_of", _exact_date(as_of, "as_of"))
        object.__setattr__(self, "state_snapshot_schema", SCHEMA_IR_STATE_SNAPSHOT)
        object.__setattr__(self, "before_state_snapshot_root", snapshot_root)
        object.__setattr__(self, "node_count", node_count)

    def _capture_once(self) -> _ValidatedCheckpointCapture:
        try:
            (
                state,
                state_namespace_id,
                head_generation,
                parent_checkpoint_id,
                work_id,
                branch_id,
                account_version_ref,
                scope_query_ref,
                as_of,
                state_snapshot_schema,
                before_state_snapshot_root,
                node_count,
            ) = (
                self._before_state,
                self.state_namespace_id,
                self.head_generation,
                self.parent_checkpoint_id,
                self.work_id,
                self.branch_id,
                self.account_version_ref,
                self.scope_query_ref,
                self.as_of,
                self.state_snapshot_schema,
                self.before_state_snapshot_root,
                self.node_count,
            )
        except AttributeError as exc:
            raise ValueError(
                "checkpoint is missing a required owned identity field"
            ) from exc
        if type(state) is not ImmutableIRStateSnapshot:
            raise TypeError("checkpoint owned state must be exactly ImmutableIRStateSnapshot")
        # ``ImmutableIRStateSnapshot`` has already validated and owns its
        # canonical projection.  Reusing the validated carrier avoids a second
        # full tree capture on every checkpoint identity read.  A forged or
        # tampered snapshot misses its validation memo and returns a freshly
        # rebuilt detached carrier from ``_validated_owned_state`` instead.
        detached = state._validated_snapshot()
        stored_root = _exact_hash(
            before_state_snapshot_root, "before_state_snapshot_root"
        )
        if stored_root != detached.snapshot_root:
            raise ValueError("before_state_snapshot_root does not match owned state proof")
        if type(node_count) is not int:
            raise TypeError("node_count must be exactly int")
        if node_count != detached.node_count:
            raise ValueError("node_count does not match owned state proof")
        namespace = _exact_required(state_namespace_id, "state_namespace_id")
        if type(head_generation) is not int:
            raise TypeError("head_generation must be exactly int")
        if head_generation < 0:
            raise ValueError("head_generation must be non-negative")
        parent = _exact_optional(parent_checkpoint_id, "parent_checkpoint_id")
        if head_generation == 0 and parent:
            raise ValueError("generation zero must not name parent_checkpoint_id")
        if head_generation > 0:
            parent = _exact_hash(parent, "parent_checkpoint_id")
        owned_account_ref = _owned_artifact_ref(
            account_version_ref, "account_version_ref", "account_version"
        )
        owned_scope_ref = _owned_artifact_ref(
            scope_query_ref, "scope_query_ref", "scope_query"
        )
        if type(state_snapshot_schema) is not str:
            raise TypeError("state_snapshot_schema must be exactly str")
        if state_snapshot_schema != SCHEMA_IR_STATE_SNAPSHOT:
            raise ValueError("state_snapshot_schema must name the attrs-complete v1 recipe")
        return _ValidatedCheckpointCapture(
            state_namespace_id=namespace,
            before_state=detached,
            head_generation=head_generation,
            parent_checkpoint_id=parent,
            work_id=_exact_required(work_id, "work_id"),
            branch_id=_exact_required(branch_id, "branch_id"),
            account_version_ref=owned_account_ref,
            scope_query_ref=owned_scope_ref,
            as_of=_exact_date(as_of, "as_of"),
            state_snapshot_schema=state_snapshot_schema,
        )

    def _validated_capture_unlocked(self) -> _ValidatedCheckpointCapture:
        first = self._capture_once()
        second = self._capture_once()
        if first.identity_body() != second.identity_body():
            raise ValueError("checkpoint changed during stable identity capture")
        return second

    def _validated_capture(self) -> _ValidatedCheckpointCapture:
        boundary = self._capture_boundary
        if type(boundary) is not StableCaptureBoundary:
            raise TypeError("checkpoint capture boundary is invalid")
        return boundary.capture(self._validated_capture_unlocked)

    def _validated_identity_body(self) -> dict[str, JsonValue]:
        return self._validated_capture().identity_body()

    def recompute_id(self) -> str:
        return leaf_hash(
            _DOMAIN_PINNED_STATE_CHECKPOINT_V2,
            self._validated_identity_body(),
        )

    @property
    def checkpoint_id(self) -> str:
        return self.recompute_id()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        body = self._validated_identity_body()
        return {
            **body,
            "checkpoint_id": leaf_hash(_DOMAIN_PINNED_STATE_CHECKPOINT_V2, body),
        }


def _owned_checkpoint_v2(checkpoint: PinnedStateCheckpointV2) -> PinnedStateCheckpointV2:
    """Return an exact detached checkpoint copy after live validation.

    Frozen dataclasses can still be forged with ``object.__setattr__``.  A
    context therefore never retains the caller's checkpoint object and never
    trusts its cached ``checkpoint_id``.
    """

    if type(checkpoint) is not PinnedStateCheckpointV2:
        raise TypeError("checkpoint must be exactly PinnedStateCheckpointV2")
    capture = checkpoint._validated_capture()
    return PinnedStateCheckpointV2(
        _owned_copy_mint=_OWNED_CHECKPOINT_COPY_MINT,
        _from_validated_capture=capture,
        _from_capture_boundary=checkpoint._capture_boundary,
    )


def compare_pinned_state_checkpoints_exactly(
    live: PinnedStateCheckpointV2,
    expected: PinnedStateCheckpointV2,
) -> PinnedStateCheckpointMatchStatus:
    """Revalidate and compare every identity-bearing checkpoint field.

    ``INVALID`` distinguishes malformed/stale carriers from two valid,
    different heads. The comparison does not reserve a head and therefore
    cannot by itself authorize or execute a state change.

    Banked from the Finland pilot's exact-head admission seam. Stop here:
    ownership, locking, successor construction, and the atomic swap remain
    with the namespace owner until another real frontend proves those
    operational semantics shared. Delete the pilot-local comparison wrapper
    once every production caller consumes this owner directly.
    """

    if (
        type(live) is not PinnedStateCheckpointV2
        or type(expected) is not PinnedStateCheckpointV2
    ):
        return PinnedStateCheckpointMatchStatus.INVALID
    try:
        live_body = live._validated_identity_body()
        expected_body = expected._validated_identity_body()
    except (AttributeError, TypeError, ValueError):
        return PinnedStateCheckpointMatchStatus.INVALID
    if live_body == expected_body:
        return PinnedStateCheckpointMatchStatus.MATCHED
    return PinnedStateCheckpointMatchStatus.MISMATCHED


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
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
        object.__setattr__(self, 'deterministic_runner_id', _normalize_required(self.deterministic_runner_id, 'deterministic_runner_id')
        )
        object.__setattr__(self, 'apply_code_id', _normalize_required(self.apply_code_id, 'apply_code_id')
        )
        object.__setattr__(self, 'policy_id', _normalize_required(self.policy_id, 'policy_id')
        )
        object.__setattr__(self, 'profile_id', _normalize_required(self.profile_id, 'profile_id')
        )
        object.__setattr__(self, 'checker_id', _normalize_required(self.checker_id, 'checker_id')
        )
        object.__setattr__(self, "policy_profile_fingerprint",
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
        object.__setattr__(self, "dependency_heads",
            _normalize_dependencies(self.dependency_heads, "dependency_heads"),
        )
        object.__setattr__(self, "revocation_heads",
            _normalize_dependencies(self.revocation_heads, "revocation_heads"),
        )
        object.__setattr__(self, "transition_context_root",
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


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ValidatedContextInputs:
    checkpoint: PinnedStateCheckpointV2
    deterministic_runner_ref: ArtifactRef
    apply_code_ref: ArtifactRef
    schema_refs: tuple[ArtifactRef, ...]
    policy_ref: ArtifactRef
    checker_ref: ArtifactRef
    semantic_registry: SemanticRegistrySnapshot
    temporal_selection_profile: SelectionProfile
    dependency_heads: tuple[DependencyHead, ...]
    revocation_heads: tuple[DependencyHead, ...]
    policy_profile_fingerprint: str

    def comparison_body(self) -> dict[str, JsonValue]:
        return {
            "checkpoint": self.checkpoint.to_canonical_dict(),
            "deterministic_runner_ref": _artifact_ref_body(
                self.deterministic_runner_ref
            ),
            "apply_code_ref": _artifact_ref_body(self.apply_code_ref),
            "schema_refs": [
                _artifact_ref_body(reference) for reference in self.schema_refs
            ],
            "policy_ref": _artifact_ref_body(self.policy_ref),
            "checker_ref": _artifact_ref_body(self.checker_ref),
            "semantic_registry_root": self.semantic_registry.registry_root,
            "temporal_selection_profile": self.temporal_selection_profile.to_canonical_dict(),
            "temporal_selection_profile_content_id": (
                self.temporal_selection_profile.profile_content_id
            ),
            "policy_profile_fingerprint": self.policy_profile_fingerprint,
            "dependency_heads": [
                head.to_canonical_dict() for head in self.dependency_heads
            ],
            "revocation_heads": [
                head.to_canonical_dict() for head in self.revocation_heads
            ],
        }


def _capture_context_constructor_inputs(
    *,
    checkpoint: PinnedStateCheckpointV2,
    deterministic_runner_ref: ArtifactRef,
    apply_code_ref: ArtifactRef,
    schema_refs: tuple[ArtifactRef, ...],
    policy_ref: ArtifactRef,
    checker_ref: ArtifactRef,
    semantic_registry: SemanticRegistrySnapshot,
    capture_boundary: StableCaptureBoundary,
    temporal_selection_profile: SelectionProfile,
    dependency_heads: tuple[DependencyHead, ...],
    revocation_heads: tuple[DependencyHead, ...],
) -> _ValidatedContextInputs:
    if type(capture_boundary) is not StableCaptureBoundary:
        raise TypeError("capture_boundary must be exactly StableCaptureBoundary")
    if type(checkpoint) is not PinnedStateCheckpointV2:
        raise TypeError("checkpoint must be exactly PinnedStateCheckpointV2")
    if type(semantic_registry) is not SemanticRegistrySnapshot:
        raise TypeError("semantic_registry must be exactly SemanticRegistrySnapshot")
    try:
        checkpoint_boundary = checkpoint._capture_boundary
        registry_boundary = semantic_registry._capture_boundary
    except AttributeError as exc:
        raise ValueError("context input is missing its stable capture boundary") from exc
    if checkpoint_boundary is not capture_boundary:
        raise ValueError("checkpoint must use the shared context capture boundary")
    if registry_boundary is not capture_boundary:
        raise ValueError("semantic registry must use the shared context capture boundary")
    owned_checkpoint = _owned_checkpoint_v2(checkpoint)
    owned_runner = _owned_artifact_ref(
        deterministic_runner_ref,
        "deterministic_runner_ref",
        "deterministic_runner",
    )
    owned_apply_code = _owned_artifact_ref(
        apply_code_ref, "apply_code_ref", "apply_code"
    )
    owned_schemas = _owned_schema_refs(schema_refs)
    owned_policy = _owned_artifact_ref(policy_ref, "policy_ref", "policy")
    owned_checker = _owned_artifact_ref(checker_ref, "checker_ref", "checker")
    owned_registry = _owned_semantic_registry(semantic_registry)
    owned_profile = _owned_profile(temporal_selection_profile)
    owned_dependency_heads = _owned_heads(dependency_heads, "dependency_heads")
    owned_revocation_heads = _owned_heads(revocation_heads, "revocation_heads")
    required_schemas = {
        SCHEMA_IR_STATE_SNAPSHOT,
        SCHEMA_PINNED_STATE_CHECKPOINT_V2,
        SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
        SCHEMA_SELECTION_PROFILE,
        SCHEMA_TRANSITION_CONTEXT_V2,
    }
    schema_ids = {reference.artifact_id for reference in owned_schemas}
    missing_schemas = sorted(required_schemas.difference(schema_ids))
    if missing_schemas:
        raise ValueError(
            "schema_refs must include the snapshot, checkpoint, and context schemas; "
            f"missing {missing_schemas}"
        )
    required_refs = (
        owned_runner,
        owned_apply_code,
        *owned_schemas,
        owned_policy,
        owned_checker,
        owned_checkpoint.account_version_ref,
        owned_checkpoint.scope_query_ref,
    )
    missing_refs = tuple(
        reference
        for reference in required_refs
        if not owned_registry.contains(reference)
    )
    if missing_refs:
        missing = [
            f"{reference.artifact_type}:{reference.artifact_id}"
            for reference in missing_refs
        ]
        raise ValueError(f"semantic_registry does not contain required references {missing}")
    fingerprint = leaf_hash(
        _DOMAIN_POLICY_PROFILE_BINDING_V2,
        {
            "policy_ref": _artifact_ref_body(owned_policy),
            "temporal_selection_profile": owned_profile.to_canonical_dict(),
            "temporal_selection_profile_content_id": owned_profile.profile_content_id,
        },
    )
    return _ValidatedContextInputs(
        checkpoint=owned_checkpoint,
        deterministic_runner_ref=owned_runner,
        apply_code_ref=owned_apply_code,
        schema_refs=owned_schemas,
        policy_ref=owned_policy,
        checker_ref=owned_checker,
        semantic_registry=owned_registry,
        temporal_selection_profile=owned_profile,
        dependency_heads=owned_dependency_heads,
        revocation_heads=owned_revocation_heads,
        policy_profile_fingerprint=fingerprint,
    )


@dataclass(frozen=True, slots=True, kw_only=True, init=False, match_args=False)
class TransitionContextDescriptorV2:
    """Detached, schema-complete context over a state checkpoint v2.

    The descriptor owns copies of every nested carrier. Load-bearing runner,
    code, schema, policy, and checker semantics are content-addressed
    ``ArtifactRef`` values under one committed registry root; their locators are
    never treated as semantic commitments by themselves. The policy/profile
    fingerprint is derived, not caller supplied. It remains on the evidence
    plane and cannot authorize mutation. A later validator must resolve the
    registry references, allow the complete environment tuple, reconcile the
    checkpoint, and validate every account invariant.
    """

    checkpoint: PinnedStateCheckpointV2
    deterministic_runner_ref: ArtifactRef
    apply_code_ref: ArtifactRef
    schema_refs: tuple[ArtifactRef, ...]
    policy_ref: ArtifactRef
    profile_id: str
    policy_profile_fingerprint: str
    checker_ref: ArtifactRef
    _semantic_registry: SemanticRegistrySnapshot = field(repr=False)
    _capture_boundary: StableCaptureBoundary = field(repr=False)
    temporal_selection_profile: SelectionProfile
    dependency_heads: tuple[DependencyHead, ...]
    revocation_heads: tuple[DependencyHead, ...]

    authorizes_mutation = False
    schema = SCHEMA_TRANSITION_CONTEXT_V2

    def __init__(
        self,
        *,
        checkpoint: PinnedStateCheckpointV2,
        deterministic_runner_ref: ArtifactRef,
        apply_code_ref: ArtifactRef,
        schema_refs: tuple[ArtifactRef, ...],
        policy_ref: ArtifactRef,
        checker_ref: ArtifactRef,
        semantic_registry: SemanticRegistrySnapshot,
        capture_boundary: StableCaptureBoundary,
        temporal_selection_profile: SelectionProfile,
        dependency_heads: tuple[DependencyHead, ...] = (),
        revocation_heads: tuple[DependencyHead, ...] = (),
    ) -> None:
        if type(capture_boundary) is not StableCaptureBoundary:
            raise TypeError("capture_boundary must be exactly StableCaptureBoundary")

        def capture_inputs() -> _ValidatedContextInputs:
            return _capture_context_constructor_inputs(
                checkpoint=checkpoint,
                deterministic_runner_ref=deterministic_runner_ref,
                apply_code_ref=apply_code_ref,
                schema_refs=schema_refs,
                policy_ref=policy_ref,
                checker_ref=checker_ref,
                semantic_registry=semantic_registry,
                capture_boundary=capture_boundary,
                temporal_selection_profile=temporal_selection_profile,
                dependency_heads=dependency_heads,
                revocation_heads=revocation_heads,
            )

        def stable_inputs() -> _ValidatedContextInputs:
            first = capture_inputs()
            owned_inputs = capture_inputs()
            if first.comparison_body() != owned_inputs.comparison_body():
                raise ValueError("transition context inputs changed during stable capture")
            return owned_inputs

        owned = capture_boundary.capture(stable_inputs)

        object.__setattr__(self, "checkpoint", owned.checkpoint)
        object.__setattr__(self, "deterministic_runner_ref", owned.deterministic_runner_ref
        )
        object.__setattr__(self, "apply_code_ref", owned.apply_code_ref)
        object.__setattr__(self, "schema_refs", owned.schema_refs)
        object.__setattr__(self, "policy_ref", owned.policy_ref)
        object.__setattr__(self, "profile_id", owned.temporal_selection_profile.profile_id)
        object.__setattr__(self, "policy_profile_fingerprint", owned.policy_profile_fingerprint
        )
        object.__setattr__(self, "checker_ref", owned.checker_ref)
        object.__setattr__(self, "_semantic_registry", owned.semantic_registry)
        object.__setattr__(self, "_capture_boundary", capture_boundary)
        object.__setattr__(self, "temporal_selection_profile", owned.temporal_selection_profile
        )
        object.__setattr__(self, "dependency_heads", owned.dependency_heads)
        object.__setattr__(self, "revocation_heads", owned.revocation_heads)

    def _capture_identity_body_once(self) -> dict[str, JsonValue]:
        boundary = self._capture_boundary
        checkpoint_source = self.checkpoint
        registry_source = self._semantic_registry
        if type(checkpoint_source) is not PinnedStateCheckpointV2:
            raise TypeError("context checkpoint must be exactly PinnedStateCheckpointV2")
        if type(registry_source) is not SemanticRegistrySnapshot:
            raise TypeError(
                "context semantic registry must be exactly SemanticRegistrySnapshot"
            )
        if checkpoint_source._capture_boundary is not boundary:
            raise ValueError("context checkpoint no longer shares its capture boundary")
        if registry_source._capture_boundary is not boundary:
            raise ValueError("context semantic registry no longer shares its capture boundary")
        checkpoint = _owned_checkpoint_v2(checkpoint_source)
        runner = _owned_artifact_ref(
            self.deterministic_runner_ref,
            "deterministic_runner_ref",
            "deterministic_runner",
        )
        apply_code = _owned_artifact_ref(
            self.apply_code_ref, "apply_code_ref", "apply_code"
        )
        schemas = _owned_schema_refs(self.schema_refs)
        required_schemas = {
            SCHEMA_IR_STATE_SNAPSHOT,
            SCHEMA_PINNED_STATE_CHECKPOINT_V2,
            SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
            SCHEMA_SELECTION_PROFILE,
            SCHEMA_TRANSITION_CONTEXT_V2,
        }
        schema_ids = {reference.artifact_id for reference in schemas}
        if not required_schemas.issubset(schema_ids):
            raise ValueError(
                "schema_refs no longer includes the snapshot, checkpoint, and context schemas"
            )
        policy = _owned_artifact_ref(self.policy_ref, "policy_ref", "policy")
        profile = _owned_profile(self.temporal_selection_profile)
        profile_id = _exact_required(self.profile_id, "profile_id")
        if profile_id != profile.profile_id:
            raise ValueError(
                "profile_id must equal temporal_selection_profile.profile_id"
            )
        fingerprint = leaf_hash(
            _DOMAIN_POLICY_PROFILE_BINDING_V2,
            {
                "policy_ref": _artifact_ref_body(policy),
                "temporal_selection_profile": profile.to_canonical_dict(),
                "temporal_selection_profile_content_id": profile.profile_content_id,
            },
        )
        stored_fingerprint = _exact_hash(
            self.policy_profile_fingerprint, "policy_profile_fingerprint"
        )
        if stored_fingerprint != fingerprint:
            raise ValueError(
                "policy_profile_fingerprint does not match the owned policy/profile binding"
            )
        checker = _owned_artifact_ref(self.checker_ref, "checker_ref", "checker")
        registry = _owned_semantic_registry(registry_source)
        required_refs = (
            runner,
            apply_code,
            *schemas,
            policy,
            checker,
            checkpoint.account_version_ref,
            checkpoint.scope_query_ref,
        )
        if any(not registry.contains(reference) for reference in required_refs):
            raise ValueError(
                "semantic_registry no longer contains every committed context reference"
            )
        dependency_heads = _owned_heads(self.dependency_heads, "dependency_heads")
        revocation_heads = _owned_heads(self.revocation_heads, "revocation_heads")
        return {
            "schema": SCHEMA_TRANSITION_CONTEXT_V2,
            "authority_plane": "evidence",
            "authorizes_mutation": False,
            "checkpoint": checkpoint.to_canonical_dict(),
            "deterministic_runner_ref": _artifact_ref_body(runner),
            "apply_code_ref": _artifact_ref_body(apply_code),
            "schema_refs": [_artifact_ref_body(reference) for reference in schemas],
            "policy_ref": _artifact_ref_body(policy),
            "profile_id": profile.profile_id,
            "policy_profile_fingerprint": fingerprint,
            "checker_ref": _artifact_ref_body(checker),
            "semantic_registry_root": registry.registry_root,
            "temporal_selection_profile": profile.to_canonical_dict(),
            "temporal_selection_profile_content_id": profile.profile_content_id,
            "dependency_heads": [
                head.to_canonical_dict() for head in dependency_heads
            ],
            "revocation_heads": [
                head.to_canonical_dict() for head in revocation_heads
            ],
        }

    def _validated_identity_body_unlocked(self) -> dict[str, JsonValue]:
        first = self._capture_identity_body_once()
        second = self._capture_identity_body_once()
        if first != second:
            raise ValueError("transition context changed during stable identity capture")
        return second

    def _validated_identity_body(self) -> dict[str, JsonValue]:
        boundary = self._capture_boundary
        if type(boundary) is not StableCaptureBoundary:
            raise TypeError("transition context capture boundary is invalid")
        return boundary.capture(self._validated_identity_body_unlocked)

    def recompute_root(self) -> str:
        return leaf_hash(
            _DOMAIN_TRANSITION_CONTEXT_V2,
            self._validated_identity_body(),
        )

    @property
    def semantic_registry_root(self) -> str:
        body = self._validated_identity_body()
        return _exact_hash(body["semantic_registry_root"], "semantic_registry_root")

    @property
    def transition_context_root(self) -> str:
        return self.recompute_root()

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        body = self._validated_identity_body()
        return {
            **body,
            "transition_context_root": leaf_hash(_DOMAIN_TRANSITION_CONTEXT_V2, body),
        }


_TRANSITION_CONTEXT_V2_PROJECTION_KEYS = frozenset(
    {
        "schema",
        "authority_plane",
        "authorizes_mutation",
        "checkpoint",
        "deterministic_runner_ref",
        "apply_code_ref",
        "schema_refs",
        "policy_ref",
        "profile_id",
        "policy_profile_fingerprint",
        "checker_ref",
        "semantic_registry_root",
        "temporal_selection_profile",
        "temporal_selection_profile_content_id",
        "dependency_heads",
        "revocation_heads",
        "transition_context_root",
    }
)


def transition_context_root_from_canonical_projection(
    projection: JsonValue,
) -> str:
    """Recompute the V2 context owner root from detached canonical content.

    The validated proposed side owns nested context semantics. This narrow
    byte-verification helper owns only exact outer shape and the canonical
    commitment recipe; it never accepts the carried root as the result.
    """

    if type(projection) is not dict:
        raise TypeError("transition-context projection must be exactly dict")
    mapping = projection
    if frozenset(mapping) != _TRANSITION_CONTEXT_V2_PROJECTION_KEYS:
        raise ValueError("transition-context projection has missing or unknown keys")
    body = {
        key: value
        for key, value in mapping.items()
        if key != "transition_context_root"
    }
    computed_root = leaf_hash(
        _DOMAIN_TRANSITION_CONTEXT_V2,
        body,
    )
    if mapping["transition_context_root"] != computed_root:
        raise ValueError("transition-context projection carries a stale root")
    return computed_root
