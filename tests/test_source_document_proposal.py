"""Typed-boundary tests for jurisdiction-neutral proposal carriers."""
from __future__ import annotations

from dataclasses import replace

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


_DIGEST = "a" * 64
_ANCHOR = SourceAnchor(artifact_digest=_DIGEST, locator="page=1", page_num=1)


def _node() -> SourceDocumentNode:
    return SourceDocumentNode(
        kind=SourceDocumentNodeKind.PARAGRAPH,
        assurance_tier=AssuranceTier.UNADJUDICATED_PROPOSAL,
        anchor=_ANCHOR,
        text="candidate source text",
    )


def _operation() -> CandidateOperation:
    return CandidateOperation(
        action="insert",
        target_statute_id="603/2006",
        target_provision_ref="4 §, 5 mom.",
        payload_text="new text",
        source_anchor=_ANCHOR,
        assurance_tier=AssuranceTier.UNADJUDICATED_PROPOSAL,
        raw_johtolause="Eduskunnan päätöksen mukaisesti lisätään ...",
    )


def _branch() -> ConditionalBranch:
    return ConditionalBranch(
        branch_id="fi:he:TEST:draft",
        condition="TEST enacted as introduced",
        candidate_ops=(_operation(),),
        authority_status=ProposalAuthorityStatus.CONSULTATION_DRAFT,
    )


def _package() -> ProposalPackage:
    return ProposalPackage(
        proposal_id="fi:he:TEST",
        source_manifestation_digests=(_DIGEST,),
        branches=(_branch(),),
        reasoning_root=_node(),
        authority_status=ProposalAuthorityStatus.CONSULTATION_DRAFT,
        findings=("source:synthetic",),
    )


@pytest.mark.parametrize(
    "field_name",
    ("target_statute_id", "target_provision_ref", "payload_text", "raw_johtolause"),
)
def test_candidate_operation_rejects_non_string_payload_fields(field_name: str) -> None:
    with pytest.raises(TypeError, match="must be a string"):
        replace(_operation(), **{field_name: object()})


def test_conditional_branch_rejects_untyped_members_and_status() -> None:
    with pytest.raises(TypeError, match="tuple of CandidateOperation"):
        replace(_branch(), candidate_ops=(object(),))
    with pytest.raises(TypeError, match="ProposalAuthorityStatus"):
        replace(_branch(), authority_status="consultation_draft")
    with pytest.raises(TypeError, match="must be a bool"):
        replace(_branch(), effect_execution_authorization=1)


def test_proposal_package_rejects_untyped_provenance_and_status() -> None:
    with pytest.raises(TypeError, match="must contain strings"):
        replace(_package(), source_manifestation_digests=(_DIGEST, 7))
    with pytest.raises(TypeError, match="must contain strings"):
        replace(_package(), findings=("finding", 7))
    with pytest.raises(TypeError, match="ProposalAuthorityStatus"):
        replace(_package(), authority_status="consultation_draft")
    with pytest.raises(TypeError, match="must be a bool"):
        replace(_package(), effect_execution_authorization=0)


def test_proposal_authority_cannot_be_enabled_by_truthy_value() -> None:
    with pytest.raises(ValueError, match="must be False"):
        replace(_package(), effect_execution_authorization=True)
