"""Synthetic controls for the explicit CNF selected-state owner crosswalk."""

from __future__ import annotations

import pytest

from lawvm.core.cnf_foundation import (
    CNFIntrinsicIdentity,
    CNFSelectedStateContext,
    CNFStatus,
)
from lawvm.core.cnf_selected_state_adapter import CNFNodeIdentityBinding
from lawvm.core.cnf_selected_state_qualification import (
    CNFQualificationCode,
    CNFQualificationStatus,
    CNFSelectedStateOwnerCrosswalk,
    CNFSelectedStateOwnerCrosswalkRow,
    CNFSelectedStateOwnerEvidence,
    CNFSelectedStateQualificationError,
    qualify_materialized_ir_owner,
)
from lawvm.core.ir import IRNode
from lawvm.core.operation_calculus import OperationIdentityCrosswalk
from lawvm.core.provision_identity import (
    CreationAnchorKind,
    ProvisionEntityId,
    ProvisionIncarnationId,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.substrate.roots import leaf_hash


def _context() -> CNFSelectedStateContext:
    return CNFSelectedStateContext(
        jurisdiction="zz",
        frontend_id="owner-crosswalk",
        work_id="zz:work:crosswalk",
        as_of="2025-01-01",
        applicability_id="all",
        language="und",
        branch_id="actual",
        selected_source_id="source:crosswalk",
        history_head=leaf_hash("test.cnf.crosswalk", {"head": "history"}),
        source_account_head=leaf_hash("test.cnf.crosswalk", {"head": "source"}),
        transition_account_head=leaf_hash("test.cnf.crosswalk", {"head": "transition"}),
    )


def _entity(name: str) -> ProvisionEntityId:
    return ProvisionEntityId(
        work_id="zz:work:crosswalk",
        source_manifestation_id=f"manifest:{name}",
        source_unit_id=f"unit:{name}",
        creation_anchor_id=f"claim:{name}",
        creation_anchor_kind=CreationAnchorKind.ORIGINAL_ENACTMENT,
        construction_family="synthetic-section",
        semantic_discriminator=name,
    )


def _crosswalk_row(node: IRNode, name: str) -> CNFSelectedStateOwnerCrosswalkRow:
    entity = _entity(name)
    incarnation = ProvisionIncarnationId(
        entity=entity,
        creation_event_id=f"create:{name}",
        lineage_basis="source-explicit-test-witness",
    )
    binding = CNFNodeIdentityBinding(
        node,
        CNFIntrinsicIdentity(
            entity.entity_id,
            incarnation.incarnation_id,
            identity_basis="lineage_intrinsic",
        ),
        "live",
    )
    return CNFSelectedStateOwnerCrosswalkRow(
        binding=binding,
        entity=entity,
        incarnation=incarnation,
        lineage_event_ids=(f"create:{name}",),
    )


def _tree() -> tuple[IRNode, IRNode]:
    section = IRNode(
        kind=IRNodeKind.SECTION,
        label="synthetic-label-must-not-leak",
        text="synthetic-text-must-not-leak",
    )
    return IRNode(kind=IRNodeKind.BODY, children=(section,)), section


def test_explicit_owner_crosswalk_qualifies_without_surface_identity_fallback() -> None:
    root, section = _tree()
    crosswalk = CNFSelectedStateOwnerCrosswalk(
        rows=(_crosswalk_row(root, "body"), _crosswalk_row(section, "section")),
        operation_crosswalks=(
            OperationIdentityCrosswalk(
                old_op_id="legacy:replace:1",
                old_sequence=1,
                effect_id="effect:replace:1",
                occurrence_id="occurrence:replace:1",
            ),
        ),
    )
    owner = CNFSelectedStateOwnerEvidence(
        owner_name="synthetic.owner-crosswalk",
        materialized_root=root,
        owner_crosswalk=crosswalk,
    )

    qualification = qualify_materialized_ir_owner(
        owner,
        legal_state_root=leaf_hash("test.cnf.crosswalk.state", {"state": "selected"}),
        context=_context(),
    )

    assert qualification.status is CNFQualificationStatus.QUALIFIED
    assert qualification.projection.adaptation.qualified
    assert qualification.projection.projection.status == CNFStatus.COMPLETE.value
    assert owner.identity_bindings == crosswalk.bindings
    assert crosswalk.lineage_event_count == 2
    assert len(crosswalk.operation_crosswalks) == 1
    assert qualification.replay_authorized is False
    # The commitment contains owner identity/evidence only; source labels and
    # wording are not a hidden identity input or serialized crosswalk key.
    wire = crosswalk.to_canonical_dict()
    assert "synthetic-label-must-not-leak" not in str(wire)
    assert "synthetic-text-must-not-leak" not in str(wire)


def test_lineage_and_operation_crosswalk_evidence_without_rows_stays_blocked() -> None:
    root, _section = _tree()
    crosswalk = CNFSelectedStateOwnerCrosswalk(
        rows=(),
        operation_crosswalks=(
            OperationIdentityCrosswalk(
                old_op_id="legacy:insert:1",
                old_sequence=2,
                effect_id="effect:insert:1",
                occurrence_id=None,
            ),
        ),
    )
    qualification = qualify_materialized_ir_owner(
        CNFSelectedStateOwnerEvidence(
            owner_name="synthetic.crosswalk-evidence-only",
            materialized_root=root,
            owner_crosswalk=crosswalk,
        ),
        legal_state_root=leaf_hash("test.cnf.crosswalk.state", {"state": "missing"}),
        context=_context(),
    )

    codes = {blocker.code for blocker in qualification.blockers}
    assert qualification.status is CNFQualificationStatus.BLOCKED
    assert {
        CNFQualificationCode.OWNER_CROSSWALK_INCOMPLETE,
        CNFQualificationCode.MISSING_OWNER_BINDINGS,
    } <= codes
    assert qualification.projection.projection.cnf_root is None
    assert qualification.blockers[0].crosswalk_root == crosswalk.crosswalk_root


def test_direct_binding_and_crosswalk_disagreement_is_not_last_writer_wins() -> None:
    root, section = _tree()
    crosswalk = CNFSelectedStateOwnerCrosswalk(
        rows=(_crosswalk_row(root, "body"), _crosswalk_row(section, "section")),
    )
    foreign = CNFNodeIdentityBinding(
        root,
        CNFIntrinsicIdentity("foreign:entity", "foreign:incarnation"),
        "live",
    )
    qualification = qualify_materialized_ir_owner(
        CNFSelectedStateOwnerEvidence(
            owner_name="synthetic.crosswalk-mismatch",
            materialized_root=root,
            identity_bindings=(foreign, crosswalk.bindings[1]),
            owner_crosswalk=crosswalk,
        ),
        legal_state_root=leaf_hash("test.cnf.crosswalk.state", {"state": "mismatch"}),
        context=_context(),
    )

    assert qualification.status is CNFQualificationStatus.BLOCKED
    assert CNFQualificationCode.OWNER_CROSSWALK_MISMATCH in {blocker.code for blocker in qualification.blockers}
    assert qualification.replay_authorized is False


def test_crosswalk_row_rejects_identity_that_is_not_the_owner_carrier() -> None:
    root, _section = _tree()
    entity = _entity("body")
    incarnation = ProvisionIncarnationId(
        entity=entity,
        creation_event_id="create:body",
        lineage_basis="source-explicit-test-witness",
    )
    with pytest.raises(
        CNFSelectedStateQualificationError,
        match="binding entity differs from owner entity",
    ):
        CNFSelectedStateOwnerCrosswalkRow(
            binding=CNFNodeIdentityBinding(
                root,
                CNFIntrinsicIdentity("wrong:entity", incarnation.incarnation_id),
                "live",
            ),
            entity=entity,
            incarnation=incarnation,
        )


def test_crosswalk_commitment_is_order_invariant_but_rows_remain_explicit() -> None:
    root, section = _tree()
    rows = (_crosswalk_row(root, "body"), _crosswalk_row(section, "section"))
    left = CNFSelectedStateOwnerCrosswalk(rows=rows)
    right = CNFSelectedStateOwnerCrosswalk(rows=tuple(reversed(rows)))

    assert left.crosswalk_root == right.crosswalk_root
    assert left.bindings == tuple(reversed(right.bindings))
    assert left.replay_authorized is False
