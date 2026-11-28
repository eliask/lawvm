"""Pins for the transition-context commitment (consolidation step 3, part 1).

`TransitionContextDescriptor` is one of the three non-dossier roots a later
ExecutionPermit binds (sol permit design 2026-07-16 §2.2). It is EVIDENCE ONLY:
these tests pin deterministic identity, live recomputation (nested tamper is
caught, never passed on a stale cached root), schema-set determinism, head-family
separation, and that nothing here reads as authority.
"""

import copy
from typing import cast

import pytest

from lawvm.core.promotion_chain_carriers import commitments as commitments_module
from lawvm.core.promotion_chain_carriers.commitments import (
    PinnedCheckpoint,
    PinnedStateCheckpointMatchStatus,
    PinnedStateCheckpointV2,
    SemanticRegistrySnapshot,
    StableCaptureBoundary,
    TransitionContextDescriptor,
    TransitionContextDescriptorV2,
    compare_pinned_state_checkpoints_exactly,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    SCHEMA_PINNED_STATE_CHECKPOINT_V2,
    SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT,
    SCHEMA_TRANSITION_CONTEXT,
    SCHEMA_TRANSITION_CONTEXT_V2,
)
from lawvm.core.promotion_chain_carriers.state_snapshot import (
    IRStateSnapshotError,
    SCHEMA_IR_STATE_SNAPSHOT,
    ImmutableIRStateSnapshot,
)
from lawvm.core.promotion_chain_carriers.types import DependencyHead, DependencyStatus
from lawvm.core.promotion_chain_carriers.commitments import (
    transition_context_root_from_canonical_projection,
)
from lawvm.core.ir import IRNode
from lawvm.core.provenance_graph import ArtifactRef
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.selection import SCHEMA_SELECTION_PROFILE, SelectionProfile

_ROOT = "sha256:" + "aa" * 32
_FINGERPRINT = "sha256:" + "bb" * 32
_HEAD = "sha256:" + "cc" * 32

def _profile() -> SelectionProfile:
    return SelectionProfile(
        profile_id="lawvm.selection.in_force.v1",
        effect_date_axis="effective",
        account_axis="in_force",
        branch_axis="main",
        scope_policy="explicit_then_confidence",
        contingency_policy="block_unknown",
        retroactivity_policy="honour_relates_back",
        ultra_activity_policy="none",
    )


def _checkpoint(node_count: int = 12) -> PinnedCheckpoint:
    return PinnedCheckpoint(
        work_id="fi:act:301/2004",
        as_of="2020-01-01",
        before_state_root=_ROOT,
        node_count=node_count,
    )


def _context(**kwargs) -> TransitionContextDescriptor:
    defaults: dict = dict(
        checkpoint=_checkpoint(),
        deterministic_runner_id="lawvm.apply.v1",
        apply_code_id="code:abc",
        schema_ids=("lawvm.transition_context.v1", "lawvm.candidate_claim.v1"),
        policy_id="fi.strict.v1",
        profile_id="lawvm.selection.in_force.v1",
        policy_profile_fingerprint=_FINGERPRINT,
        checker_id="lawvm.checker.v0",
        temporal_selection_profile=_profile(),
    )
    defaults.update(kwargs)
    return TransitionContextDescriptor(**defaults)


def _state(*, text: str = "state", marker: str = "one") -> ImmutableIRStateSnapshot:
    return ImmutableIRStateSnapshot(
        exclusively_owned_root=IRNode(
            kind=IRNodeKind.BODY,
            text=text,
            attrs={"marker": marker},
        )
    )


def _checkpoint_v2(
    *,
    state: ImmutableIRStateSnapshot | None = None,
    state_namespace_id: str = "fi:state:301/2004:main",
    head_generation: int = 0,
    parent_checkpoint_id: str = "",
    work_id: str = "fi:act:301/2004",
    branch_id: str = "main",
    account_version_ref: ArtifactRef | None = None,
    scope_query_ref: ArtifactRef | None = None,
    capture_boundary: StableCaptureBoundary | None = None,
    as_of: str = "2020-01-01",
) -> PinnedStateCheckpointV2:
    boundary = capture_boundary or StableCaptureBoundary()
    return PinnedStateCheckpointV2(
        before_state=state or _state(),
        state_namespace_id=state_namespace_id,
        head_generation=head_generation,
        parent_checkpoint_id=parent_checkpoint_id,
        work_id=work_id,
        branch_id=branch_id,
        account_version_ref=account_version_ref
        or _ref("account_version", "fi:corpus:2026-07-18", "b"),
        scope_query_ref=scope_query_ref
        or _ref("scope_query", "lawvm.scope.all.v1", "c"),
        capture_boundary=boundary,
        as_of=as_of,
    )


def _ref(artifact_type: str, artifact_id: str, byte: str) -> ArtifactRef:
    return ArtifactRef(
        artifact_type=artifact_type,
        artifact_id=artifact_id,
        content_hash="sha256:" + byte * 64,
    )


def test_exact_checkpoint_comparison_distinguishes_match_mismatch_and_invalid() -> None:
    live = _checkpoint_v2()
    equal = _checkpoint_v2()
    different = _checkpoint_v2(branch_id="editorial")

    outcomes = (
        (
            compare_pinned_state_checkpoints_exactly(live, equal),
            PinnedStateCheckpointMatchStatus.MATCHED,
        ),
        (
            compare_pinned_state_checkpoints_exactly(live, different),
            PinnedStateCheckpointMatchStatus.MISMATCHED,
        ),
        (
            compare_pinned_state_checkpoints_exactly(
                live,
                cast(PinnedStateCheckpointV2, object()),
            ),
            PinnedStateCheckpointMatchStatus.INVALID,
        ),
    )
    for outcome, expected in outcomes:
        assert outcome is expected
        with pytest.raises(TypeError, match="has no truth value"):
            bool(outcome)


def test_exact_checkpoint_comparison_fails_closed_on_nested_tamper() -> None:
    live = _checkpoint_v2()
    expected = _checkpoint_v2()
    object.__setattr__(expected._before_state, "snapshot_root", _ROOT)

    assert (
        compare_pinned_state_checkpoints_exactly(live, expected)
        is PinnedStateCheckpointMatchStatus.INVALID
    )


def test_snapshot_validation_memo_is_invalidated_by_canonical_text_tamper() -> None:
    state = _state()
    object.__setattr__(state, "_canonical_json", state._canonical_json.replace("state", "forged"))

    with pytest.raises(IRStateSnapshotError, match="snapshot_root mismatch"):
        state.recompute_root()


def _context_v2(**kwargs) -> TransitionContextDescriptorV2:
    defaults: dict = dict(
        checkpoint=_checkpoint_v2(),
        deterministic_runner_ref=_ref(
            "deterministic_runner", "lawvm.apply.v2", "1"
        ),
        apply_code_ref=_ref("apply_code", "lawvm.apply.code.v2", "2"),
        schema_refs=(
            _ref("schema", SCHEMA_TRANSITION_CONTEXT_V2, "3"),
            _ref("schema", SCHEMA_IR_STATE_SNAPSHOT, "4"),
            _ref("schema", SCHEMA_PINNED_STATE_CHECKPOINT_V2, "5"),
            _ref("schema", SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT, "8"),
            _ref("schema", SCHEMA_SELECTION_PROFILE, "9"),
        ),
        policy_ref=_ref("policy", "fi.strict.v2", "6"),
        checker_ref=_ref("checker", "lawvm.transition-account-checker.v1", "7"),
        temporal_selection_profile=_profile(),
    )
    defaults.update(kwargs)
    checkpoint = defaults["checkpoint"]
    boundary = (
        checkpoint._capture_boundary
        if type(checkpoint) is PinnedStateCheckpointV2
        and hasattr(checkpoint, "_capture_boundary")
        else StableCaptureBoundary()
    )
    defaults.setdefault("capture_boundary", boundary)
    if "semantic_registry" not in defaults:
        registry_checkpoint = (
            checkpoint
            if type(checkpoint) is PinnedStateCheckpointV2
            else _checkpoint_v2()
        )
        defaults["semantic_registry"] = SemanticRegistrySnapshot(
            refs=(
                defaults["deterministic_runner_ref"],
                defaults["apply_code_ref"],
                *defaults["schema_refs"],
                defaults["policy_ref"],
                defaults["checker_ref"],
                registry_checkpoint.account_version_ref,
                registry_checkpoint.scope_query_ref,
            ),
            capture_boundary=boundary,
        )
    return TransitionContextDescriptorV2(**defaults)


def test_transition_context_root_is_deterministic_and_recomputes() -> None:
    left = _context()
    right = _context()
    assert left.transition_context_root.startswith("sha256:")
    assert left.transition_context_root == right.transition_context_root
    assert left.recompute_root() == left.transition_context_root
    assert left.to_canonical_dict()["schema"] == SCHEMA_TRANSITION_CONTEXT
    assert left.to_canonical_dict()["authorizes_mutation"] is False


def test_detached_v2_projection_recomputes_context_root_without_trusting_cache() -> None:
    context = _context_v2()
    projection = context.to_canonical_dict()

    assert transition_context_root_from_canonical_projection(projection) == (
        context.transition_context_root()
    )

    stale = copy.deepcopy(projection)
    stale["transition_context_root"] = "sha256:" + "f" * 64
    with pytest.raises(ValueError, match="stale root"):
        transition_context_root_from_canonical_projection(stale)


def test_transition_context_binds_every_element() -> None:
    base = _context()
    # Each committed element changes the root.
    assert _context(checkpoint=_checkpoint(node_count=13)).transition_context_root != base.transition_context_root
    assert _context(deterministic_runner_id="other").transition_context_root != base.transition_context_root
    assert _context(apply_code_id="code:def").transition_context_root != base.transition_context_root
    assert _context(checker_id="other").transition_context_root != base.transition_context_root


def test_schema_ids_are_order_independent_and_reject_duplicates() -> None:
    a = _context(schema_ids=("b.v1", "a.v1"))
    b = _context(schema_ids=("a.v1", "b.v1"))
    assert a.transition_context_root == b.transition_context_root
    with pytest.raises(ValueError):
        _context(schema_ids=("a.v1", "a.v1"))
    with pytest.raises(ValueError):
        _context(schema_ids=())


def test_dependency_and_revocation_heads_do_not_collide() -> None:
    # Same head id in each family must not collapse — they are committed under
    # distinct body keys.
    dep = DependencyHead(dependency_id="x", head_hash=_HEAD)
    rev = DependencyHead(dependency_id="x", head_hash=_HEAD)
    with_dep = _context(dependency_heads=(dep,))
    with_rev = _context(revocation_heads=(rev,))
    both = _context(dependency_heads=(dep,), revocation_heads=(rev,))
    assert with_dep.transition_context_root != with_rev.transition_context_root
    assert both.transition_context_root != with_dep.transition_context_root
    assert both.transition_context_root != with_rev.transition_context_root


def test_temporal_selection_profile_content_is_bound() -> None:
    base = _context()
    tampered_profile = SelectionProfile(
        profile_id="lawvm.selection.in_force.v1",
        effect_date_axis="effective",
        account_axis="in_force",
        branch_axis="main",
        scope_policy="explicit_then_confidence",
        contingency_policy="block_unknown",
        retroactivity_policy="honour_relates_back",
        ultra_activity_policy="ultra_active",  # changed contract, same profile_id
    )
    assert _context(temporal_selection_profile=tampered_profile).transition_context_root != base.transition_context_root


def test_pinned_checkpoint_reuses_materialization_checkpoint_schema() -> None:
    body = _checkpoint().to_canonical_dict()
    assert body["schema"] == "lawvm.materialization_checkpoint.v1"


def test_pinned_checkpoint_rejects_bad_node_count() -> None:
    with pytest.raises(ValueError):
        PinnedCheckpoint(work_id="w", as_of="2020-01-01", before_state_root=_ROOT, node_count=-1)


def test_dependency_status_superseded_requires_head() -> None:
    # Guard the reused DependencyHead contract still holds through the context.
    with pytest.raises(ValueError):
        DependencyHead(
            dependency_id="x",
            head_hash=_HEAD,
            dependency_status=DependencyStatus.SUPERSEDED,
        )


def test_legacy_checkpoint_and_context_identities_remain_pinned() -> None:
    assert _checkpoint().checkpoint_leaf_hash == (
        "sha256:fe759abbd2443fccf503146343269e4e5aaa2ea03b61029c1a62c4208cfd5499"
    )


def test_v2_checkpoint_and_context_wire_recipes_are_pinned() -> None:
    checkpoint = _checkpoint_v2()
    context = _context_v2()
    assert checkpoint.checkpoint_id() == (
        "sha256:a87ab08183fc3288124be7b56e0aadf66f01e5a9edc159842b681e01984559a4"
    )
    assert context.transition_context_root() == (
        "sha256:179152cccd10b1c74126ecca09a7447ff73572dc0393cd497e1753f09df8762e"
    )
    body = context.to_canonical_dict()
    assert set(body) == {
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
    assert body["checkpoint"] == {
        "schema": SCHEMA_PINNED_STATE_CHECKPOINT_V2,
        "authority_plane": "evidence",
        "authorizes_mutation": False,
        "state_namespace_id": "fi:state:301/2004:main",
        "head_generation": 0,
        "parent_checkpoint_id": "",
        "work_id": "fi:act:301/2004",
        "branch_id": "main",
        "account_version_ref": {
            "artifact_type": "account_version",
            "artifact_id": "fi:corpus:2026-07-18",
            "content_hash": "sha256:" + "b" * 64,
        },
        "scope_query_ref": {
            "artifact_type": "scope_query",
            "artifact_id": "lawvm.scope.all.v1",
            "content_hash": "sha256:" + "c" * 64,
        },
        "as_of": "2020-01-01",
        "state_snapshot_schema": SCHEMA_IR_STATE_SNAPSHOT,
        "before_state_snapshot_root": (
            "sha256:a41a545cf042281b930100cf6b30fb3a281ae3ca96f6382b81e0d60545bcca8b"
        ),
        "node_count": 1,
        "checkpoint_id": checkpoint.checkpoint_id(),
    }
    assert body["deterministic_runner_ref"] == {
        "artifact_type": "deterministic_runner",
        "artifact_id": "lawvm.apply.v2",
        "content_hash": "sha256:" + "1" * 64,
    }
    assert body["policy_profile_fingerprint"] == (
        "sha256:0fcfd7aa1131c28dd9048185411b6cb0c9458e723a80b741d4b9f2af4110271b"
    )
    assert _context().transition_context_root == (
        "sha256:90e33258585cf4531c8c4957b1206c63d0d79bf7b727372d02c30e48d4007915"
    )


def test_checkpoint_v2_derives_attrs_complete_state_identity() -> None:
    state = _state(marker="one")
    checkpoint = _checkpoint_v2(state=state)
    body = checkpoint.to_canonical_dict()
    assert body["schema"] == SCHEMA_PINNED_STATE_CHECKPOINT_V2
    assert body["authority_plane"] == "evidence"
    assert body["authorizes_mutation"] is False
    assert body["state_snapshot_schema"] == SCHEMA_IR_STATE_SNAPSHOT
    assert body["before_state_snapshot_root"] == state.snapshot_root
    assert body["node_count"] == state.node_count
    assert body["checkpoint_id"] == checkpoint.recompute_id()
    assert not hasattr(checkpoint, "before_state")
    assert _checkpoint_v2(state=_state(marker="two")).checkpoint_id() != checkpoint.checkpoint_id()


@pytest.mark.parametrize(
    ("field_name", "value", "message"),
    (
        ("before_state_snapshot_root", _ROOT, "state_snapshot_root"),
        ("node_count", 999, "node_count"),
    ),
)
def test_checkpoint_v2_rejects_tampered_state_claims(
    field_name: str, value: object, message: str
) -> None:
    checkpoint = _checkpoint_v2()
    object.__setattr__(checkpoint, field_name, value)
    with pytest.raises(ValueError, match=message):
        checkpoint.recompute_id()


def test_context_v2_rejects_constructor_bypassed_checkpoint_without_state_proof() -> None:
    forged = object.__new__(PinnedStateCheckpointV2)
    legitimate = _checkpoint_v2()
    for field_name in (
        "state_namespace_id",
        "head_generation",
        "parent_checkpoint_id",
        "work_id",
        "branch_id",
        "account_version_ref",
        "scope_query_ref",
        "as_of",
        "state_snapshot_schema",
        "before_state_snapshot_root",
        "node_count",
    ):
        object.__setattr__(forged, field_name, getattr(legitimate, field_name))
    with pytest.raises(ValueError, match="stable capture boundary"):
        _context_v2(checkpoint=forged)


def test_checkpoint_v2_binds_coordinates_and_defeats_aba() -> None:
    first = _checkpoint_v2(state=_state(text="A"))
    middle = _checkpoint_v2(
        state=_state(text="B"),
        head_generation=1,
        parent_checkpoint_id=first.checkpoint_id(),
    )
    returned = _checkpoint_v2(
        state=_state(text="A"),
        head_generation=2,
        parent_checkpoint_id=middle.checkpoint_id(),
    )
    assert returned.before_state_snapshot_root == first.before_state_snapshot_root
    assert returned.checkpoint_id() != first.checkpoint_id()
    assert _checkpoint_v2(state_namespace_id="other").checkpoint_id() != first.checkpoint_id()
    assert _checkpoint_v2(work_id="fi:act:other").checkpoint_id() != first.checkpoint_id()
    assert _checkpoint_v2(branch_id="proposal").checkpoint_id() != first.checkpoint_id()
    assert _checkpoint_v2(
        account_version_ref=_ref("account_version", "fi:corpus:other", "d")
    ).checkpoint_id() != first.checkpoint_id()
    assert _checkpoint_v2(
        account_version_ref=_ref(
            "account_version", "fi:corpus:2026-07-18", "d"
        )
    ).checkpoint_id() != first.checkpoint_id()
    assert _checkpoint_v2(
        scope_query_ref=_ref("scope_query", "lawvm.scope.other.v1", "e")
    ).checkpoint_id() != first.checkpoint_id()
    assert _checkpoint_v2(as_of="2020-01-02").checkpoint_id() != first.checkpoint_id()


@pytest.mark.parametrize(
    ("generation", "parent"),
    ((0, _ROOT), (1, ""), (-1, "")),
)
def test_checkpoint_v2_rejects_invalid_generation_parent_pairs(
    generation: int, parent: str
) -> None:
    with pytest.raises(ValueError):
        _checkpoint_v2(head_generation=generation, parent_checkpoint_id=parent)

    with pytest.raises(TypeError):
        _checkpoint_v2(head_generation=True)  # type: ignore[arg-type]


def test_transition_context_v2_is_closed_and_derives_profile_id() -> None:
    context = _context_v2()
    body = context.to_canonical_dict()
    assert body["schema"] == SCHEMA_TRANSITION_CONTEXT_V2
    assert body["authority_plane"] == "evidence"
    assert body["authorizes_mutation"] is False
    assert body["profile_id"] == _profile().profile_id
    assert body["transition_context_root"] == context.recompute_root()
    assert context.authorizes_mutation is False
    with pytest.raises(TypeError):
        _context_v2(checkpoint=_checkpoint())
    with pytest.raises(ValueError, match="missing"):
        _context_v2(
            schema_refs=(
                _ref("schema", SCHEMA_TRANSITION_CONTEXT_V2, "3"),
            )
        )
    checkpoint = _checkpoint_v2()
    with pytest.raises(ValueError, match="does not contain"):
        _context_v2(
            checkpoint=checkpoint,
            semantic_registry=SemanticRegistrySnapshot(
                refs=(), capture_boundary=checkpoint._capture_boundary
            ),
        )


@pytest.mark.parametrize(
    "missing_schema",
    (SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT, SCHEMA_SELECTION_PROFILE),
)
def test_transition_context_v2_requires_all_embedded_recipe_schemas(
    missing_schema: str,
) -> None:
    base = _context_v2()
    without_required = tuple(
        reference
        for reference in base.schema_refs
        if reference.artifact_id != missing_schema
    )
    with pytest.raises(ValueError, match=missing_schema):
        _context_v2(schema_refs=without_required)


def test_transition_context_v2_owns_nested_inputs() -> None:
    checkpoint = _checkpoint_v2()
    profile = _profile()
    head = DependencyHead(dependency_id="source", head_hash=_HEAD)
    runner = _ref("deterministic_runner", "lawvm.apply.v2", "1")
    context = _context_v2(
        checkpoint=checkpoint,
        temporal_selection_profile=profile,
        dependency_heads=(head,),
        deterministic_runner_ref=runner,
    )
    root = context.transition_context_root()
    object.__setattr__(checkpoint, "work_id", "forged-work")
    object.__setattr__(profile, "scope_policy", "forged-policy")
    object.__setattr__(head, "head_hash", _ROOT)
    object.__setattr__(runner, "content_hash", _ROOT)
    assert context.recompute_root() == root
    assert context.checkpoint.work_id == "fi:act:301/2004"
    assert context.temporal_selection_profile.scope_policy == "explicit_then_confidence"
    assert context.dependency_heads[0].head_hash == _HEAD
    assert context.deterministic_runner_ref.content_hash == "sha256:" + "1" * 64


def test_transition_context_v2_live_validation_rejects_or_rebinds_tamper() -> None:
    context = _context_v2()
    original = context.transition_context_root()
    # A stale cached child id is ignored; semantic checkpoint fields are
    # validated and rebound into the enclosing root.
    with pytest.raises(AttributeError):
        object.__setattr__(context.checkpoint, "checkpoint_id", _ROOT)
    assert context.recompute_root() == original
    object.__setattr__(context.checkpoint, "work_id", "fi:act:forged")
    assert context.recompute_root() != original
    object.__setattr__(context, "profile_id", "unrelated-profile")
    with pytest.raises(ValueError, match="profile_id"):
        context.recompute_root()


def test_v2_public_identity_methods_validate_and_cannot_be_shadowed() -> None:
    checkpoint = _checkpoint_v2()
    context = _context_v2(checkpoint=checkpoint)
    with pytest.raises(AttributeError):
        object.__setattr__(checkpoint, "checkpoint_id", _ROOT)
    with pytest.raises(AttributeError):
        object.__setattr__(context, "transition_context_root", _ROOT)
    assert checkpoint.checkpoint_id() == checkpoint.recompute_id()
    assert context.transition_context_root() == context.recompute_root()


def test_v2_canonical_emission_hashes_one_captured_body(monkeypatch) -> None:
    checkpoint = _checkpoint_v2()
    checkpoint_calls = 0
    checkpoint_body = PinnedStateCheckpointV2._validated_identity_body

    def counted_checkpoint_body(self):
        nonlocal checkpoint_calls
        checkpoint_calls += 1
        return checkpoint_body(self)

    monkeypatch.setattr(
        PinnedStateCheckpointV2,
        "_validated_identity_body",
        counted_checkpoint_body,
    )
    checkpoint.to_canonical_dict()
    assert checkpoint_calls == 1

    context = _context_v2()
    context_calls = 0
    context_body = TransitionContextDescriptorV2._validated_identity_body

    def counted_context_body(self):
        nonlocal context_calls
        context_calls += 1
        return context_body(self)

    monkeypatch.setattr(
        TransitionContextDescriptorV2,
        "_validated_identity_body",
        counted_context_body,
    )
    context.to_canonical_dict()
    assert context_calls == 1


def test_checkpoint_v2_stable_capture_rejects_interleaved_mutation(monkeypatch) -> None:
    checkpoint = _checkpoint_v2()
    capture_once = PinnedStateCheckpointV2._capture_once
    calls = 0

    def mutate_after_first_capture(self):
        nonlocal calls
        captured = capture_once(self)
        calls += 1
        if calls == 1:
            object.__setattr__(self, "work_id", "fi:act:changed-during-capture")
        return captured

    monkeypatch.setattr(PinnedStateCheckpointV2, "_capture_once", mutate_after_first_capture)
    with pytest.raises(ValueError, match="changed during stable identity capture"):
        checkpoint.recompute_id()


def test_context_v2_stable_capture_rejects_cross_time_composite(monkeypatch) -> None:
    checkpoint_a = _checkpoint_v2(state=_state(text="A"))
    checkpoint_b = _checkpoint_v2(state=_state(text="B"))
    runner_b = _ref("deterministic_runner", "lawvm.apply.v2", "8")
    context = _context_v2(checkpoint=checkpoint_a)
    original_copy = commitments_module._owned_checkpoint_v2
    calls = 0

    def mutate_context_after_checkpoint_capture(checkpoint):
        nonlocal calls
        owned = original_copy(checkpoint)
        calls += 1
        if calls == 1:
            object.__setattr__(context, "checkpoint", checkpoint_b)
            object.__setattr__(context, "deterministic_runner_ref", runner_b)
            registry = SemanticRegistrySnapshot(
                refs=(
                    *(
                        reference
                        for reference in context._semantic_registry.refs
                        if reference.artifact_type != "deterministic_runner"
                    ),
                    runner_b,
                ),
                capture_boundary=context._capture_boundary,
            )
            object.__setattr__(context, "_semantic_registry", registry)
        return owned

    monkeypatch.setattr(
        commitments_module,
        "_owned_checkpoint_v2",
        mutate_context_after_checkpoint_capture,
    )
    with pytest.raises(ValueError, match="transition context changed|semantic_registry"):
        context.recompute_root()


def test_context_v2_rejects_foreign_boundary_child_swap() -> None:
    context = _context_v2()
    foreign_checkpoint = _checkpoint_v2(state=_state(text="foreign"))
    context._capture_boundary.mutate(
        lambda: object.__setattr__(context, "checkpoint", foreign_checkpoint)
    )
    with pytest.raises(ValueError, match="no longer shares its capture boundary"):
        context.recompute_root()
    with pytest.raises(ValueError, match="no longer shares its capture boundary"):
        _ = context.semantic_registry_root()


def test_semantic_registry_rejects_duplicate_locator_rebinding() -> None:
    with pytest.raises(ValueError, match="duplicate artifact locators"):
        SemanticRegistrySnapshot(
            refs=(
                _ref("policy", "same", "1"),
                _ref("policy", "same", "2"),
            ),
            capture_boundary=StableCaptureBoundary(),
        )


def test_registry_constructor_rejects_interleaved_member_mutation(monkeypatch) -> None:
    reference = _ref("policy", "fi.strict.v2", "1")
    boundary = StableCaptureBoundary()
    capture_refs = commitments_module._owned_registry_refs
    calls = 0

    def mutate_after_first_capture(values):
        nonlocal calls
        captured = capture_refs(values)
        calls += 1
        if calls == 1:
            boundary.mutate(
                lambda: object.__setattr__(
                    reference, "content_hash", "sha256:" + "2" * 64
                )
            )
        return captured

    monkeypatch.setattr(
        commitments_module, "_owned_registry_refs", mutate_after_first_capture
    )
    with pytest.raises(ValueError, match="registry changed during stable input capture"):
        SemanticRegistrySnapshot(refs=(reference,), capture_boundary=boundary)


def test_checkpoint_constructor_rejects_interleaved_nested_mutation(monkeypatch) -> None:
    account_ref = _ref("account_version", "fi:corpus:2026-07-18", "b")
    boundary = StableCaptureBoundary()
    capture_ref = commitments_module._owned_artifact_ref
    mutated = False

    def mutate_after_account_capture(reference, field_name, expected_type):
        nonlocal mutated
        captured = capture_ref(reference, field_name, expected_type)
        if field_name == "account_version_ref" and not mutated:
            mutated = True
            boundary.mutate(
                lambda: object.__setattr__(
                    account_ref, "content_hash", "sha256:" + "d" * 64
                )
            )
        return captured

    monkeypatch.setattr(
        commitments_module, "_owned_artifact_ref", mutate_after_account_capture
    )
    with pytest.raises(ValueError, match="nested inputs changed|generation changed"):
        _checkpoint_v2(account_version_ref=account_ref, capture_boundary=boundary)


def test_context_constructor_rejects_cross_time_composite(monkeypatch) -> None:
    boundary = StableCaptureBoundary()
    checkpoint_a = _checkpoint_v2(state=_state(text="A"), capture_boundary=boundary)
    checkpoint_b = _checkpoint_v2(state=_state(text="B"), capture_boundary=boundary)
    runner = _ref("deterministic_runner", "lawvm.apply.v2", "1")
    runner_b = _ref("deterministic_runner", "lawvm.apply.v2", "8")
    base = _context_v2(checkpoint=checkpoint_a, deterministic_runner_ref=runner)
    registry = base._semantic_registry
    registry_b = SemanticRegistrySnapshot(
        refs=(
            *(
                reference
                for reference in registry.refs
                if reference.artifact_type != "deterministic_runner"
            ),
            runner_b,
        ),
        capture_boundary=registry._capture_boundary,
    )
    capture_checkpoint = commitments_module._owned_checkpoint_v2
    calls = 0

    def mutate_inputs_after_checkpoint_capture(checkpoint):
        nonlocal calls
        captured = capture_checkpoint(checkpoint)
        calls += 1
        if calls == 1:
            def mutate_inputs() -> None:
                object.__setattr__(
                    checkpoint_a, "_before_state", checkpoint_b._before_state
                )
                object.__setattr__(
                    checkpoint_a,
                    "before_state_snapshot_root",
                    checkpoint_b.before_state_snapshot_root,
                )
                object.__setattr__(checkpoint_a, "node_count", checkpoint_b.node_count)
                object.__setattr__(runner, "content_hash", runner_b.content_hash)
                object.__setattr__(registry, "refs", registry_b.refs)

            boundary.mutate(mutate_inputs)
        return captured

    monkeypatch.setattr(
        commitments_module,
        "_owned_checkpoint_v2",
        mutate_inputs_after_checkpoint_capture,
    )
    with pytest.raises(ValueError, match="inputs changed|generation changed"):
        _context_v2(
            checkpoint=checkpoint_a,
            deterministic_runner_ref=runner,
            semantic_registry=registry,
        )


def test_transition_context_v2_binds_artifact_content_not_only_locator() -> None:
    base = _context_v2()
    changed_runner = _context_v2(
        deterministic_runner_ref=_ref(
            "deterministic_runner", "lawvm.apply.v2", "8"
        )
    )
    changed_schema = _context_v2(
        schema_refs=(
            _ref("schema", SCHEMA_TRANSITION_CONTEXT_V2, "9"),
            _ref("schema", SCHEMA_IR_STATE_SNAPSHOT, "4"),
            _ref("schema", SCHEMA_PINNED_STATE_CHECKPOINT_V2, "5"),
            _ref("schema", SCHEMA_SEMANTIC_REGISTRY_SNAPSHOT, "8"),
            _ref("schema", SCHEMA_SELECTION_PROFILE, "9"),
        )
    )
    assert changed_runner.transition_context_root() != base.transition_context_root()
    assert changed_schema.transition_context_root() != base.transition_context_root()
    extended_registry = SemanticRegistrySnapshot(
        refs=(*base._semantic_registry.refs, _ref("schema", "unrelated.v1", "f")),
        capture_boundary=base._capture_boundary,
    )
    assert _context_v2(
        checkpoint=base.checkpoint,
        semantic_registry=extended_registry,
        capture_boundary=base._capture_boundary,
    ).transition_context_root() != base.transition_context_root()


def test_transition_context_v2_derives_policy_profile_fingerprint() -> None:
    context = _context_v2()
    original = context.transition_context_root()
    object.__setattr__(context, "policy_profile_fingerprint", _ROOT)
    with pytest.raises(ValueError, match="policy_profile_fingerprint"):
        context.recompute_root()
    assert _context_v2(
        policy_ref=_ref("policy", "fi.strict.v2", "a")
    ).transition_context_root() != original


def test_transition_context_v2_separates_dependency_head_families() -> None:
    head = DependencyHead(dependency_id="same", head_hash=_HEAD)
    dependency = _context_v2(dependency_heads=(head,))
    revocation = _context_v2(revocation_heads=(head,))
    assert dependency.transition_context_root() != revocation.transition_context_root()


def test_v2_identifiers_reject_noncanonical_unicode() -> None:
    with pytest.raises(ValueError, match="NFC"):
        _checkpoint_v2(state_namespace_id="fi:state:cafe\u0301")
    profile = _profile()
    object.__setattr__(profile, "scope_policy", "cafe\u0301")
    with pytest.raises(ValueError, match="NFC"):
        _context_v2(temporal_selection_profile=profile)
