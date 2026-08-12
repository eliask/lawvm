"""Production-path witnesses for HE branch boundary failures."""
from __future__ import annotations

import pytest

from lawvm.core.source_document import (
    AssuranceTier,
    CandidateOperation,
    ConditionalBranch,
    ProposalAuthorityStatus,
    ProposalPackage,
    SourceAnchor,
    SourceDocumentNode,
    SourceDocumentNodeKind,
)
from lawvm.tools import fi_he_branch


def _package_with_one_candidate() -> ProposalPackage:
    anchor = SourceAnchor(artifact_digest="a" * 64, locator="fixture")
    op = CandidateOperation(
        action="replace",
        target_statute_id="123/2020",
        target_provision_ref="section:1",
        payload_text="new text",
        source_anchor=anchor,
        assurance_tier=AssuranceTier.SINGLE_WITNESS,
    )
    branch = ConditionalBranch(
        branch_id="branch-1",
        condition="fixture",
        candidate_ops=(op,),
        authority_status=ProposalAuthorityStatus.GOVERNMENT_BILL,
    )
    root = SourceDocumentNode(
        kind=SourceDocumentNodeKind.WORK_ROOT,
        assurance_tier=AssuranceTier.UNADJUDICATED_PROPOSAL,
        anchor=anchor,
    )
    return ProposalPackage(
        proposal_id="fi:he:2024/1",
        source_manifestation_digests=("a" * 64,),
        branches=(branch,),
        reasoning_root=root,
        authority_status=ProposalAuthorityStatus.GOVERNMENT_BILL,
    )


def test_manifestation_load_failure_is_typed_and_retained() -> None:
    result = fi_he_branch.run_he_branch(1999, 404, farchive_path="/missing/source.farchive")

    assert result.package.branches == ()
    assert result.failures
    failure = result.failures[0]
    assert failure.rule_id == "lawvm_fi_he_branch_manifestation_load_failed"
    assert failure.stage == "load_manifestation"
    assert failure.detail


def test_materialization_failure_is_typed_and_retained(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(fi_he_branch, "load_he_manifestation", lambda *args, **kwargs: object())
    monkeypatch.setattr(fi_he_branch, "he_pdf_to_proposal", lambda *args, **kwargs: _package_with_one_candidate())

    async def fail_load(*args, **kwargs):
        raise RuntimeError("fixture replay failure")

    monkeypatch.setattr(fi_he_branch, "load_enacted_provision", fail_load)

    result = fi_he_branch.run_he_branch(2024, 1, materialize=True)

    assert result.materialized[0]["materialize_status"] == "replay_error:RuntimeError"
    assert result.materialized[0]["failure"]["rule_id"] == "lawvm_fi_he_branch_materialize_failed"
    assert result.failures[0].stage == "materialize_enacted_provision"
    assert "fixture replay failure" in result.failures[0].detail


def test_failure_witness_fields_are_bounded() -> None:
    failure = fi_he_branch.HeBranchFailure("s" * 200, "d" * 600, "i" * 300, "p" * 300, "r" * 200)

    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert len(failure.statute_id) == 200
    assert len(failure.provision_ref) == 200
    assert len(failure.rule_id) == 120
