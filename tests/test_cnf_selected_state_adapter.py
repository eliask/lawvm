"""Qualification tests for the read-only materialized-state CNF adapter."""

from dataclasses import replace

import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.cnf_foundation import (
    CNFIntrinsicIdentity,
    CNFSelectedStateContext,
    CNFStatus,
)
from lawvm.core.cnf_selected_state_adapter import (
    CNFAdapterResidualCode,
    CNFAdapterStatus,
    CNFNodeIdentityBinding,
    project_materialized_ir_to_cnf,
)
from lawvm.core.cnf_selected_state_qualification import (
    CNFQualificationCode,
    CNFQualificationStatus,
    CNFSelectedStateOwnerEvidence,
    qualify_materialized_ir_owner,
)
from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.roots import leaf_hash

def _context() -> CNFSelectedStateContext:
    return CNFSelectedStateContext(
        jurisdiction="zz",
        frontend_id="materialized-ir",
        work_id="zz:work:1",
        as_of="2025-01-01",
        applicability_id="all",
        language="und",
        branch_id="actual",
        selected_source_id="source:typed",
        history_head="sha256:" + "1" * 64,
        source_account_head="sha256:" + "2" * 64,
        transition_account_head="sha256:" + "3" * 64,
    )


def _identity(name: str) -> CNFIntrinsicIdentity:
    return CNFIntrinsicIdentity(entity_id=f"entity:{name}", incarnation_id="inc:1")


def _root(*, with_locator_attribute: bool = False) -> tuple[IRNode, tuple[CNFNodeIdentityBinding, ...]]:
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="Nested wording",
    )
    section_attrs = {"eId": "sec_1"} if with_locator_attribute else {}
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="Section wording",
        attrs=section_attrs,
        children=(subsection,),
    )
    root = IRNode(kind=IRNodeKind.BODY, children=(section,))
    bindings = (
        CNFNodeIdentityBinding(root, _identity("body"), "live"),
        CNFNodeIdentityBinding(section, _identity("section"), "live"),
        CNFNodeIdentityBinding(subsection, _identity("subsection"), "live"),
    )
    return root, bindings


def test_materialized_ir_adapter_feeds_existing_projector_without_replay() -> None:
    root, bindings = _root(with_locator_attribute=True)
    result = project_materialized_ir_to_cnf(
        root,
        legal_state_root=leaf_hash("test.cnf.materialized_state", {"state": "fi-uk-shaped"}),
        context=_context(),
        identity_bindings=bindings,
    )

    assert result.adaptation.status is CNFAdapterStatus.READY
    assert result.adaptation.qualified()
    assert len(result.adaptation.selected_state.units) == 3
    assert result.adaptation.identity_locator_consumptions[0].value == "sec_1"
    assert result.projection.status == CNFStatus.COMPLETE.value
    assert result.projection.replay_authorized is False
    assert result.projection.account.authority == "projection_only"
    assert result.projection.projected_units[1].parent_identity == _identity("body").key()


def test_identity_binding_rejects_unknown_occupancy_vocabulary() -> None:
    root, _bindings = _root()
    with pytest.raises(ValueError, match="closed v0 vocabulary"):
        CNFNodeIdentityBinding(root, _identity("body"), "future-occupancy")


def test_missing_identity_binding_blocks_and_preserves_every_tree_node() -> None:
    root, bindings = _root()
    result = project_materialized_ir_to_cnf(
        root,
        legal_state_root=leaf_hash("test.cnf.materialized_state", {"state": "missing"}),
        context=_context(),
        identity_bindings=bindings[:-1],
        strict=True,
    )

    assert result.adaptation.status is CNFAdapterStatus.BLOCKED
    assert any(
        item.code is CNFAdapterResidualCode.MISSING_BINDING
        for item in result.adaptation.residuals
    )
    assert len(result.projection.dispositions) == 3
    assert result.projection.status == CNFStatus.BLOCKED.value
    assert result.projection.cnf_root() is None


def test_orphan_and_duplicate_bindings_cannot_be_ignored_for_positive_cnf() -> None:
    root, bindings = _root()
    orphan = IRNode(kind=IRNodeKind.SECTION, label="orphan", text="not in root")
    duplicate = replace(bindings[1])
    # ``replace`` preserves the exact node handle, deliberately exercising the
    # duplicate-binding guard without inventing a positional identity.
    result = project_materialized_ir_to_cnf(
        root,
        legal_state_root=leaf_hash("test.cnf.materialized_state", {"state": "orphan"}),
        context=_context(),
        identity_bindings=(*bindings, CNFNodeIdentityBinding(orphan, _identity("orphan"), "live"), duplicate),
    )

    codes = {item.code for item in result.adaptation.residuals}
    assert CNFAdapterResidualCode.ORPHAN_BINDING in codes
    assert CNFAdapterResidualCode.DUPLICATE_BINDING in codes
    assert result.projection.status == CNFStatus.BLOCKED.value


def test_shared_ir_node_alias_is_a_typed_blocker() -> None:
    root, bindings = _root()
    section = root.children[0]
    aliased_root = replace(root, children=(section, section))
    result = project_materialized_ir_to_cnf(
        aliased_root,
        legal_state_root=leaf_hash("test.cnf.materialized_state", {"state": "alias"}),
        context=_context(),
        identity_bindings=(
            CNFNodeIdentityBinding(aliased_root, bindings[0].identity, "live"),
            bindings[1],
            bindings[2],
        ),
    )

    assert result.adaptation.status is CNFAdapterStatus.BLOCKED
    assert any(
        item.code is CNFAdapterResidualCode.STRUCTURAL_ALIAS
        for item in result.adaptation.residuals
    )
    assert result.projection.status == CNFStatus.BLOCKED.value


def test_unknown_attribute_is_retained_for_profile_blocking() -> None:
    root, bindings = _root()
    section = root.children[0]
    changed_section = replace(section, attrs={"future_extension": "opaque"})
    changed_root = replace(root, children=(changed_section,))
    # The owner must rebind the new immutable node; using the old section
    # handle would be an orphan binding and would correctly block the result.
    changed_bindings = (
        CNFNodeIdentityBinding(changed_root, bindings[0].identity, "live"),
        CNFNodeIdentityBinding(changed_section, bindings[1].identity, "live"),
        CNFNodeIdentityBinding(section.children[0], bindings[2].identity, "live"),
    )
    result = project_materialized_ir_to_cnf(
        changed_root,
        legal_state_root=leaf_hash("test.cnf.materialized_state", {"state": "extension"}),
        context=_context(),
        identity_bindings=changed_bindings,
    )

    assert result.adaptation.status is CNFAdapterStatus.READY
    assert result.projection.status == CNFStatus.BLOCKED.value
    assert "CNF.UNKNOWN_ATTRIBUTE" in {item.code for item in result.projection.residuals}


def test_explicit_owner_bindings_qualify_the_read_only_vertical() -> None:
    root, bindings = _root()
    qualification = qualify_materialized_ir_owner(
        CNFSelectedStateOwnerEvidence(
            owner_name="synthetic.materialized-state-owner",
            materialized_root=root,
            identity_bindings=bindings,
        ),
        legal_state_root=leaf_hash(
            "test.cnf.materialized_state",
            {"state": "owner-qualified"},
        ),
        context=_context(),
    )

    assert qualification.status is CNFQualificationStatus.QUALIFIED
    assert qualification.qualified()
    assert qualification.blockers == ()
    assert qualification.projection.projection.status == CNFStatus.COMPLETE.value
    assert qualification.replay_authorized is False


@pytest.mark.skipif(
    not resolve_farchive_path("finlex.farchive")[0].exists(),
    reason="data/finlex.farchive not present; skipping FI production-path qualification",
)
def test_real_fi_materialized_product_reports_missing_identity_owner() -> None:
    """The current FI product proves the owner gap without an identity fallback."""

    from tests.corpus_pin_helpers import pinned_replay

    replay = pinned_replay("2009/953", mode="legal_pit", quiet=True)
    products = replay.products
    timelines = tuple(products.timelines.values()) if products.timelines else ()
    owner = CNFSelectedStateOwnerEvidence(
        owner_name="lawvm.finland.ReplayProducts",
        materialized_root=products.materialized_state.ir,
        lineage_ledger=products.identity_ledger,
        timeline_rows=timelines,
    )
    qualification = qualify_materialized_ir_owner(
        owner,
        legal_state_root=leaf_hash(
            "test.cnf.fi.materialized_state",
            {"statute": "2009/953", "lane": "legal_pit"},
        ),
        context=replace(
            _context(),
            jurisdiction="fi",
            frontend_id="finland-replay-products",
            work_id="fi:2009/953",
            as_of=(
                products.materialization_spec.as_of
                if products.materialization_spec is not None
                else "2025-01-01"
            ),
        ),
    )

    blocker_codes = {blocker.code for blocker in qualification.blockers}
    assert qualification.status is CNFQualificationStatus.BLOCKED
    assert CNFQualificationCode.MISSING_OWNER_BINDINGS in blocker_codes
    assert qualification.projection.projection.status == CNFStatus.BLOCKED.value
    assert qualification.projection.projection.cnf_root() is None
    assert qualification.owner.lineage_event_count() == len(products.migration_events)
    assert len(qualification.owner.timeline_rows) == len(timelines)
    blocker = next(
        blocker
        for blocker in qualification.blockers
        if blocker.code is CNFQualificationCode.MISSING_OWNER_BINDINGS
    )
    assert blocker.missing_fields == (
        "owner_identity.entity_id",
        "owner_identity.incarnation_id",
        "owner_occupancy",
    )
    assert "IRNode.label" in qualification.join_requirement.forbidden_derivations
    assert "IRNode.attrs[eId or id]" in qualification.join_requirement.forbidden_derivations
