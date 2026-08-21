"""Tests for CompileDossier.with_metadata factory.

Covers metadata attachment and CompilerService timeline forwarding.
"""
from typing import Any, cast

from lawvm.core.compile_facade import CompileDossier, CompilerService
from lawvm.core.compile_metadata import compute_strict_profile_fingerprint
from lawvm.core.compile_result import CanonicalBundle, StrictProfile
from lawvm.core.evidence_policy import EvidencePolicyRegistry
from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.provenance_graph import (
    GraphBuilder,
    ProvenanceGraph,
    attestation_kind_registry_hash,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_empty_graph() -> ProvenanceGraph:
    builder = GraphBuilder(attestation_kind_registry_hash())
    return builder.finalize()


def _make_registry() -> EvidencePolicyRegistry:
    return EvidencePolicyRegistry.build(
        registry_id="test.policy.v0",
        registry_version="v0.0.1",
        predicates=(),
    )


# ---------------------------------------------------------------------------
# Test 10: with_metadata factory
# ---------------------------------------------------------------------------


def test_compile_facade_with_metadata_factory() -> None:
    graph = _make_empty_graph()
    profile = StrictProfile(name="test_profile")
    registry = _make_registry()

    facade = CompileDossier.with_metadata(
        bundle=CanonicalBundle(),
        finding_ledger=(),
        replay_mode="official_consolidation",
        graph=graph,
        strict_profile=profile,
        evidence_policy=registry,
        source_bundle_hash="s" * 64,
        build_id="test-001",
    )

    assert facade.compile_metadata is not None
    assert facade.compile_metadata.provenance_graph_hash == graph.snapshot_hash
    assert facade.compile_metadata.strict_profile_fingerprint == compute_strict_profile_fingerprint(profile)
    assert facade.compile_metadata.evidence_policy_fingerprint == registry.registry_hash
    assert facade.compile_metadata.source_bundle_hash == "s" * 64
    assert facade.compile_metadata.build_id == "test-001"
    assert facade.compile_metadata.attestation_kind_registry_hash == attestation_kind_registry_hash()


def test_compile_facade_without_metadata_is_backward_compatible() -> None:
    """Existing call sites that omit compile_metadata continue working."""
    facade = CompileDossier(
        bundle=CanonicalBundle(),
        finding_ledger=(),
        replay_mode="official_consolidation",
    )
    assert facade.compile_metadata is None


def test_compile_facade_from_phase_result_backward_compatible() -> None:
    """from_phase_result does not require compile_metadata."""
    from lawvm.core.phase_result import PhaseResult

    pr = PhaseResult(output=CanonicalBundle())
    facade = CompileDossier.from_phase_result(cast(Any, pr), replay_mode="official_consolidation")
    assert facade.compile_metadata is None


def test_compile_facade_with_metadata_replay_mode_preserved() -> None:
    graph = _make_empty_graph()
    profile = StrictProfile(name="p")
    registry = _make_registry()

    facade = CompileDossier.with_metadata(
        bundle=CanonicalBundle(),
        finding_ledger=(),
        replay_mode="legal_pit",
        graph=graph,
        strict_profile=profile,
        evidence_policy=registry,
        source_bundle_hash="s" * 64,
    )

    assert facade.replay_mode == "legal_pit"


def test_compile_facade_forwards_bundle_migration_events_to_timeline_owner() -> None:
    """The facade must not erase lineage inputs at the timeline boundary."""
    base = IRStatute(
        statute_id="base",
        title="Base",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(kind=IRNodeKind.SECTION, label="1", text="old"),
            ),
        ),
    )
    migration = MigrationEvent(
        event_id="move-1",
        kind="renumber",
        from_address=LegalAddress(path=(("section", "1"),)),
        to_address=LegalAddress(path=(("section", "2"),)),
        effective="2001-01-01",
        source_statute="amendment",
    )
    facade = CompileDossier(
        bundle=CanonicalBundle(migration_events=(migration,)),
        finding_ledger=(),
        replay_mode="official_consolidation",
    )

    result = CompilerService(dossier=facade).compile_timelines_ex(base, base_date="2000-01-01")

    assert result.input_account is not None
    assert result.input_account.migration_event_count == 1
    assert result.input_account.migration_event_root != "sha256:" + "0" * 64
