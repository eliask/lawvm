"""Scoped source→legal topology account carriers and domain-separated roots.

Root helpers are shared by the producer and the independent checker so the
checker can recompute roots without calling the producer. Topology evidence
only — not ``SelectedLegalStateCut``, not §2.3 ``LegalTopologyValue``.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.scoped_source_legal_topology.profile import (
    FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
)
from lawvm.finland.scoped_source_legal_topology.request import (
    FinlandScopedSourceLegalTopologyRequest,
)
from lawvm.substrate.roots import leaf_hash, seq_root, set_root


class ScopedSourceToLegalOutcome(StrEnum):
    PRODUCED = "ScopedSourceToLegalProduced"
    WITHHELD = "ScopedSourceToLegalWithheld"
    UNAVAILABLE = "ScopedSourceToLegalUnavailable"
    CONTRADICTED = "ScopedSourceToLegalContradicted"


class LegalCompartmentKind(StrEnum):
    BODY = "body"
    ANNEX = "annex"


class ScopedSourceLegalDispositionKind(StrEnum):
    """Closed §2.2 / annex disposition partition (READY §§4.2, 5.3)."""

    SOURCE_REGION_MAPS_TO_LEGAL_COMPARTMENT = "SourceRegionMapsToLegalCompartment"
    TRANSPARENT_SOURCE_CARRIER = "TransparentSourceCarrier"
    SOURCE_NODE_MAPS_TO_LEGAL_NODE = "SourceNodeMapsToLegalNode"
    SOURCE_NODE_MAPS_TO_LEGAL_COMPONENT = "SourceNodeMapsToLegalComponent"
    SOURCE_NODE_MAPS_TO_PUBLICATION_ONLY = "SourceNodeMapsToPublicationOnly"
    SOURCE_NODE_BENIGN_SYNTAX_ONLY = "SourceNodeBenignSyntaxOnly"
    SOURCE_NODE_WITHHELD_AMBIGUOUS = "SourceNodeWithheldAmbiguous"
    SOURCE_NODE_UNAVAILABLE = "SourceNodeUnavailable"
    SOURCE_NODE_CONTRADICTED = "SourceNodeContradicted"
    OUT_OF_POPULATION_RETAINED = "OutOfPopulationRetained"
    LEGAL_ANNEX_OR_ATTACHMENT_CANDIDATE = "LegalAnnexOrAttachmentCandidate"
    PUBLICATION_ONLY_ATTACHMENT_MATERIAL = "PublicationOnlyAttachmentMaterial"
    OUTSIDE_SCOPED_ATTACHMENT = "OutsideScopedAttachment"
    ANNEX_INTERPRETATION_WITHHELD = "AnnexInterpretationWithheld"
    ANNEX_INTERPRETATION_UNAVAILABLE = "AnnexInterpretationUnavailable"
    ANNEX_INTERPRETATION_CONTRADICTED = "AnnexInterpretationContradicted"


@dataclass(frozen=True, slots=True)
class ScopedSourceLegalDispositionRow:
    """One closed disposition over one exact source structural occurrence."""

    disposition_id: str
    revision_id: str
    source_occurrence_id: str
    kind: ScopedSourceLegalDispositionKind
    legal_compartment: LegalCompartmentKind | None
    residual_code: str | None
    disposition_root: str


@dataclass(frozen=True, slots=True)
class ScopedSupportEdgeRow:
    """Ordered support edge under a transparent carrier (ordinal conserved)."""

    edge_id: str
    revision_id: str
    carrier_occurrence_id: str
    child_occurrence_id: str
    child_disposition_id: str
    ordinal: int
    edge_root: str


@dataclass(frozen=True, slots=True)
class FinlandScopedSourceToLegalTopologyAccount:
    """Frozen scoped source→legal interpretation account (topology evidence)."""

    dispositions: tuple[ScopedSourceLegalDispositionRow, ...]
    support_edges: tuple[ScopedSupportEdgeRow, ...]
    disposition_count: int
    support_edge_count: int
    transparent_carrier_count: int
    legal_node_candidate_count: int
    annex_disposition_count: int
    publication_only_count: int
    residual_codes: tuple[str, ...]
    relation_root: str
    account_root: str


@dataclass(frozen=True, slots=True)
class FinlandScopedSourceToLegalTopologyComputation:
    request: FinlandScopedSourceLegalTopologyRequest
    outcome: ScopedSourceToLegalOutcome
    account: FinlandScopedSourceToLegalTopologyAccount
    relation_root: str | None
    computation_root: str


def disposition_root_for(
    *,
    disposition_id: str,
    revision_id: str,
    source_occurrence_id: str,
    kind: ScopedSourceLegalDispositionKind,
    legal_compartment: LegalCompartmentKind | None,
    residual_code: str | None,
) -> str:
    return leaf_hash(
        "fi.scoped_source_legal_topology.disposition",
        {
            "disposition_id": disposition_id,
            "revision_id": revision_id,
            "source_occurrence_id": source_occurrence_id,
            "kind": str(kind),
            "legal_compartment": (
                None if legal_compartment is None else str(legal_compartment)
            ),
            "residual_code": residual_code,
            "policy": FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
        },
    )


def support_edge_root_for(
    *,
    edge_id: str,
    revision_id: str,
    carrier_occurrence_id: str,
    child_occurrence_id: str,
    child_disposition_id: str,
    ordinal: int,
) -> str:
    return leaf_hash(
        "fi.scoped_source_legal_topology.support_edge",
        {
            "edge_id": edge_id,
            "revision_id": revision_id,
            "carrier_occurrence_id": carrier_occurrence_id,
            "child_occurrence_id": child_occurrence_id,
            "child_disposition_id": child_disposition_id,
            "ordinal": ordinal,
            "policy": FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
        },
    )


def relation_root_for(
    *,
    dispositions: tuple[ScopedSourceLegalDispositionRow, ...],
    support_edges: tuple[ScopedSupportEdgeRow, ...],
) -> str:
    return leaf_hash(
        "fi.scoped_source_legal_topology.relation",
        {
            "dispositions_root": seq_root(
                "fi.scoped_source_legal_topology.relation.dispositions",
                [row.disposition_root for row in dispositions],
            ),
            "support_edges_root": seq_root(
                "fi.scoped_source_legal_topology.relation.support_edges",
                [row.edge_root for row in support_edges],
            ),
            "policy": FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
        },
    )


def account_root_for(
    *,
    dispositions: tuple[ScopedSourceLegalDispositionRow, ...],
    support_edges: tuple[ScopedSupportEdgeRow, ...],
    disposition_count: int,
    support_edge_count: int,
    transparent_carrier_count: int,
    legal_node_candidate_count: int,
    annex_disposition_count: int,
    publication_only_count: int,
    residual_codes: tuple[str, ...],
    relation_root: str,
) -> str:
    return leaf_hash(
        "fi.scoped_source_legal_topology.account",
        {
            "relation_root": relation_root,
            "disposition_count": disposition_count,
            "support_edge_count": support_edge_count,
            "transparent_carrier_count": transparent_carrier_count,
            "legal_node_candidate_count": legal_node_candidate_count,
            "annex_disposition_count": annex_disposition_count,
            "publication_only_count": publication_only_count,
            "residual_codes_root": set_root(
                "fi.scoped_source_legal_topology.account.residuals",
                (
                    leaf_hash(
                        "fi.scoped_source_legal_topology.residual",
                        {"code": code},
                    )
                    for code in residual_codes
                ),
            ),
            "dispositions_root": seq_root(
                "fi.scoped_source_legal_topology.account.dispositions",
                [row.disposition_root for row in dispositions],
            ),
            "support_edges_root": seq_root(
                "fi.scoped_source_legal_topology.account.support_edges",
                [row.edge_root for row in support_edges],
            ),
            "policy": FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
        },
    )


def computation_root_for(
    *,
    request_root: str,
    outcome: ScopedSourceToLegalOutcome,
    account_root: str,
    relation_root: str | None,
) -> str:
    return leaf_hash(
        "fi.scoped_source_legal_topology.computation",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "relation_root": relation_root,
            "policy": FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
        },
    )


# Disposition kinds that must surface as conserved typed residual witnesses on
# the account summary / consumer residual codes (READY §4.1 non-positive pop.).
_DISPOSITION_RESIDUAL_WITNESS_KINDS = frozenset(
    {
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_WITHHELD,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_UNAVAILABLE,
        ScopedSourceLegalDispositionKind.ANNEX_INTERPRETATION_CONTRADICTED,
    }
)


def disposition_residual_witness_codes(
    dispositions: tuple[ScopedSourceLegalDispositionRow, ...],
) -> tuple[str, ...]:
    """Typed residual witnesses derived from nonpositive disposition rows."""
    codes: list[str] = []
    for row in dispositions:
        if row.kind in _DISPOSITION_RESIDUAL_WITNESS_KINDS:
            codes.append(f"{row.kind.value}:{row.source_occurrence_id}")
    return tuple(dict.fromkeys(codes))


def residual_summary_codes_for(
    *,
    dispositions: tuple[ScopedSourceLegalDispositionRow, ...],
    producer_residuals: tuple[str, ...],
) -> tuple[str, ...]:
    """Seal residual summary = producer residuals ∪ disposition witnesses."""
    codes: list[str] = list(producer_residuals)
    codes.extend(disposition_residual_witness_codes(dispositions))
    return tuple(dict.fromkeys(codes))


_CHECK_DOMAIN = "fi.scoped_source_legal_topology.check"


def check_root_for(
    *,
    request_root: str,
    computation_root: str,
    account_root: str,
    relation_root: str | None,
    outcome: ScopedSourceToLegalOutcome,
    profile_id: str,
    violations: tuple[str, ...],
) -> str:
    """Domain-separated independent-check commitment (READY §4.3).

    Binds subject request / computation / account / relation / outcome /
    profile and the ordered violation result. Non-granting evidence only —
    not a selected-state or permit root.
    """
    return leaf_hash(
        _CHECK_DOMAIN,
        {
            "request_root": request_root,
            "computation_root": computation_root,
            "account_root": account_root,
            "relation_root": relation_root,
            "outcome": str(outcome),
            "profile_id": profile_id,
            "violations_root": seq_root(
                f"{_CHECK_DOMAIN}.violations",
                [
                    leaf_hash(
                        f"{_CHECK_DOMAIN}.violation",
                        {"code": code},
                    )
                    for code in violations
                ],
            ),
            "policy": FI_SCOPED_SOURCE_LEGAL_TOPOLOGY_TRANSPARENT_DIRECT_SECTION_V0,
        },
    )


# Domain-separated root name aliases (READY §4.3).
ScopedSourceLegalTopologyRelationRoot = relation_root_for
ScopedSourceLegalTopologyComputationRoot = computation_root_for
ScopedSourceLegalTopologyCheckRoot = check_root_for
