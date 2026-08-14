"""Stage 8 underlying-Act and codification-plane witnesses."""

from __future__ import annotations

import pytest

from lawvm.core.ir import LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import StructuralAction
from lawvm.us_federal.codification_ledger import (
    CodificationRelationStatus,
    USCodificationCheckpoint,
    USCodificationComparisonStatus,
    USCodificationRelationLedger,
    USCodificationRole,
    USCodificationSourceJoin,
    USCodificationWitnessClaim,
    USOriginatingWorkId,
    USUnderlyingActCoordinate,
    USUnderlyingEffectStatus,
    build_us_codification_checkpoint,
    build_us_codification_relation_ledger,
    build_us_codification_source_join,
    build_us_underlying_act_replay,
    compare_us_codification_roles,
    relation_from_nonpositive_witness,
    relation_from_table3_resolution,
)
from lawvm.us_federal.nonpositive import NonPositiveResolveStatus, NonPositiveTargetWitness
from lawvm.us_federal.table3 import Table3Resolution, Table3ResolveStatus


def _work(ref: str = "118-1") -> USOriginatingWorkId:
    return USOriginatingWorkId(
        work_ref=ref,
        source_artifact_id=f"govinfo:{ref}",
        source_digest="sha256:" + "1" * 64,
    )


def _address(section: str) -> LegalAddress:
    return LegalAddress(path=(("title", "15"), ("section", section)))


def _operation(op_id: str) -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=1,
        action=StructuralAction.REPLACE,
        target=_address("77e"),
        source=OperationSource(statute_id="PL 118-1", enacted="2024-01-01"),
    )


def test_originating_work_identity_is_content_addressed_and_not_authority() -> None:
    first = _work()
    same = _work()
    changed = _work("118-2")
    assert first.stable_id == same.stable_id
    assert first.stable_id != changed.stable_id
    assert not first.replay_authorized
    assert first.to_jsonable()["source_artifact_id"] == "govinfo:118-1"


def test_underlying_act_replay_accounts_complete_and_missing_coordinates() -> None:
    coordinate = USUnderlyingActCoordinate(
        originating_work=_work(),
        act_key="118-1",
        act_section="2",
        source_citation="PL 118-1 §2",
    )
    replay = build_us_underlying_act_replay(
        (_operation("complete"), _operation("missing")),
        {"complete": coordinate},
    )
    assert replay.input_count == 2
    assert replay.unresolved_count == 1
    assert replay.effects[0].coordinate is coordinate
    assert replay.effects[0].status is USUnderlyingEffectStatus.COMPLETE
    assert replay.effects[1].coordinate is None
    assert replay.effects[1].status is USUnderlyingEffectStatus.UNRESOLVED
    assert not replay.replay_authorized


def test_source_join_preserves_claimed_and_unclaimed_operations() -> None:
    work = _work()
    claim = USCodificationWitnessClaim(
        operation_id="complete",
        originating_work=work,
        act_key="118-1",
        act_section="2",
        source_citation="PL 118-1 §2",
        table3=Table3Resolution(
            status=Table3ResolveStatus.CLASSIFIED,
            address=_address("77e"),
            act_key="118-1",
            act_section="2",
            candidates=("15:77e",),
        ),
    )
    joined = build_us_codification_source_join(
        (_operation("complete"), _operation("unclaimed")),
        (claim,),
    )
    assert isinstance(joined, USCodificationSourceJoin)
    assert joined.underlying_replay.input_count == 2
    assert joined.unresolved_effect_count == 1
    assert joined.relation_ledger.input_count == 1
    assert joined.relation_ledger.relations[0].status is CodificationRelationStatus.UNIQUE
    assert joined.operation_coordinates[0][0] == "complete"
    assert not joined.replay_authorized


def test_source_join_rejects_orphan_claims_without_smuggling_authority() -> None:
    claim = USCodificationWitnessClaim(
        operation_id="orphan",
        originating_work=_work(),
        act_key="118-1",
        act_section="2",
        source_citation="PL 118-1 §2",
    )
    with pytest.raises(ValueError, match="source claim has no operation"):
        build_us_codification_source_join((_operation("actual"),), (claim,))


def test_table3_terminal_outcomes_preserve_zero_one_many_and_non_code() -> None:
    work = _work()
    unique = relation_from_table3_resolution(
        work,
        Table3Resolution(
            status=Table3ResolveStatus.CLASSIFIED,
            address=_address("77e"),
            act_key="118-1",
            act_section="2",
            candidates=("15:77e",),
        ),
    )
    assert unique.status is CodificationRelationStatus.UNIQUE
    assert unique.branch_count == 1
    assert len(unique.targets) == 1

    ambiguous = relation_from_table3_resolution(
        work,
        Table3Resolution(
            status=Table3ResolveStatus.AMBIGUOUS,
            address=None,
            act_key="118-1",
            act_section="3",
            candidates=("15:1", "15:2"),
        ),
    )
    assert ambiguous.status is CodificationRelationStatus.AMBIGUOUS
    assert ambiguous.target_keys == ("15:1", "15:2")
    assert ambiguous.branch_count == 2

    uncodified = relation_from_table3_resolution(
        work,
        Table3Resolution(
            status=Table3ResolveStatus.UNCODIFIED,
            address=None,
            act_key="118-1",
            act_section="4",
        ),
    )
    non_code = relation_from_table3_resolution(
        work,
        Table3Resolution(
            status=Table3ResolveStatus.UNCODIFIED,
            address=None,
            act_key="118-1",
            act_section="5",
        ),
        non_code=True,
    )
    assert uncodified.status is CodificationRelationStatus.UNCODIFIED
    assert non_code.status is CodificationRelationStatus.NON_CODE


def test_projection_witness_is_separate_from_underlying_authority() -> None:
    witness = NonPositiveTargetWitness(
        resolve_status=NonPositiveResolveStatus.HREF,
        rule_id="us_nonpositive_target_via_href",
        address=_address("77e"),
        href="/us/usc/t15/s77e",
        target_phrase="Section 5 of the Act",
    )
    relation = relation_from_nonpositive_witness(
        _work(), witness, act_key="118-1", act_section="2"
    )
    assert relation.status is CodificationRelationStatus.UNIQUE
    assert relation.projection_only
    assert relation.projection_witness
    assert not relation.replay_authorized


def test_relation_ledger_preserves_many_to_one_rows_and_terminal_account() -> None:
    target = _address("77e")
    first = relation_from_table3_resolution(
        _work("118-1"),
        Table3Resolution(
            status=Table3ResolveStatus.CLASSIFIED,
            address=target,
            act_key="118-1",
            act_section="2",
        ),
    )
    second = relation_from_table3_resolution(
        _work("118-2"),
        Table3Resolution(
            status=Table3ResolveStatus.CLASSIFIED,
            address=target,
            act_key="118-2",
            act_section="9",
        ),
    )
    ledger = build_us_codification_relation_ledger((first, second))
    assert isinstance(ledger, USCodificationRelationLedger)
    assert ledger.input_count == 2
    assert ledger.branch_count == 2
    assert ledger.terminal_counts[CodificationRelationStatus.UNIQUE.value] == 2
    assert len(ledger.branches_for(_work("118-1"), "118-1", "2")) == 1
    assert not ledger.replay_authorized


def _checkpoint(role: USCodificationRole, projection_digest: str) -> USCodificationCheckpoint:
    return USCodificationCheckpoint(
        role=role,
        artifact_id=f"artifact:{role.value}",
        digest="sha256:" + "2" * 64,
        relation_ids=("codification:relation-1",),
        projection_digest=projection_digest,
    )


def test_four_projection_roles_are_exact_only_when_all_digests_match() -> None:
    digest = "sha256:" + "3" * 64
    checkpoints = tuple(_checkpoint(role, digest) for role in USCodificationRole)
    exact = compare_us_codification_roles(*checkpoints)
    assert exact.status is USCodificationComparisonStatus.EXACT
    assert exact.comparable
    assert not exact.replay_authorized

    unresolved = compare_us_codification_roles(
        checkpoints[0],
        checkpoints[1],
        checkpoints[2],
        _checkpoint(USCodificationRole.USC_RELEASE_POINT, "sha256:" + "4" * 64),
    )
    assert unresolved.status is USCodificationComparisonStatus.UNRESOLVED
    assert not unresolved.comparable

    missing = compare_us_codification_roles(
        checkpoints[0], checkpoints[1], checkpoints[2], checkpoints[0]
    )
    assert missing.status is USCodificationComparisonStatus.UNRESOLVED


def test_checkpoint_builder_hashes_each_role_and_compares_typed_projection() -> None:
    relation = relation_from_table3_resolution(
        _work(),
        Table3Resolution(
            status=Table3ResolveStatus.CLASSIFIED,
            address=_address("77e"),
            act_key="118-1",
            act_section="2",
        ),
    )
    ledger = build_us_codification_relation_ledger((relation,))
    checkpoints = tuple(
        build_us_codification_checkpoint(
            role,
            f"artifact:{role.value}",
            f"{role.value}\n".encode(),
            ledger,
        )
        for role in USCodificationRole
    )
    assert all(checkpoint.digest.startswith("sha256:") for checkpoint in checkpoints)
    assert all(checkpoint.relation_ids == (relation.relation_id,) for checkpoint in checkpoints)
    assert compare_us_codification_roles(*checkpoints).status is USCodificationComparisonStatus.EXACT
