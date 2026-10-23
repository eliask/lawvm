"""Base-source-set account carriers and independent root constructors.

Root helpers are shared by the producer and the independent checker so the
checker can recompute claim/source-set roots without calling the producer.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.base_source_set.compartments import (
    BaseCompartmentDisposition,
    BaseCompartmentKind,
)
from lawvm.finland.base_source_set.request import (
    FI_BASE_SOURCE_SET_ORIGINAL_ENACTMENT_PROFILE_V0,
    BaseSourceHorizon,
    FinlandBaseSourceSetRequest,
)
from lawvm.finland.base_source_set.roles import (
    BaseSourceRole,
    BaseSourceRoleTerminal,
)
from lawvm.substrate.roots import leaf_hash, set_root


class BaseSourceSetOutcome(StrEnum):
    PRODUCED = "BaseSourceSetProduced"
    WITHHELD = "BaseSourceSetWithheld"
    UNAVAILABLE = "BaseSourceSetUnavailable"
    CONTRADICTED = "BaseSourceSetContradicted"


class BaseSourceSetFrontierTerminal(StrEnum):
    NONE = "NoSourceSetFrontier"
    SOURCE_GAP_OCCURRENCE = "SourceGapOccurrence"
    ROLE_UNAVAILABLE = "RoleUnavailableFrontier"
    ROLE_AMBIGUOUS = "RoleAmbiguousFrontier"
    ROLE_CONTRADICTED = "RoleContradictedFrontier"
    COMPARTMENT_UNAVAILABLE = "CompartmentUnavailableFrontier"


class BaseSourceSetFullWorkClaim(StrEnum):
    """Observation nonclaim for genesis / serving — never a CLEAR mint."""

    NOT_CLAIMED = "FullWorkGenesisNotClaimed"
    WITHHELD_FRONTIER = "FullWorkClaimWithheldFrontier"


@dataclass(frozen=True, slots=True)
class BaseSourceRoleRow:
    role: BaseSourceRole
    terminal: BaseSourceRoleTerminal
    selected_use_root: str | None
    content_digest: str | None
    revision_id: str | None


@dataclass(frozen=True, slots=True)
class BaseCompartmentRow:
    compartment: BaseCompartmentKind
    disposition: BaseCompartmentDisposition


@dataclass(frozen=True, slots=True)
class FinlandBaseSourceSetAccount:
    role_rows: tuple[BaseSourceRoleRow, ...]
    compartment_rows: tuple[BaseCompartmentRow, ...]
    source_horizon: BaseSourceHorizon
    frontier_terminal: BaseSourceSetFrontierTerminal
    full_work_claim: BaseSourceSetFullWorkClaim
    declared_role_count: int
    bound_count: int
    not_applicable_count: int
    unavailable_count: int
    ambiguous_count: int
    contradicted_count: int
    declared_compartment_count: int
    included_legal_count: int
    evidence_only_count: int
    publication_only_count: int
    outside_scoped_count: int
    compartment_unavailable_count: int
    unclassified_count: int
    compartment_contradicted_count: int
    account_root: str


@dataclass(frozen=True, slots=True)
class FinlandBaseSourceSetComputation:
    request: FinlandBaseSourceSetRequest
    outcome: BaseSourceSetOutcome
    account: FinlandBaseSourceSetAccount
    source_set_root: str | None
    claim_root: str


def role_row_leaf(row: BaseSourceRoleRow) -> str:
    return leaf_hash(
        "fi.base_source_set.role_row",
        {
            "role": str(row.role),
            "terminal": str(row.terminal),
            "selected_use_root": row.selected_use_root,
            "content_digest": row.content_digest,
            "revision_id": row.revision_id,
        },
    )


def compartment_row_leaf(row: BaseCompartmentRow) -> str:
    return leaf_hash(
        "fi.base_source_set.compartment_row",
        {
            "compartment": str(row.compartment),
            "disposition": str(row.disposition),
        },
    )


def account_root_for(
    *,
    role_rows: tuple[BaseSourceRoleRow, ...],
    compartment_rows: tuple[BaseCompartmentRow, ...],
    source_horizon: BaseSourceHorizon,
    frontier_terminal: BaseSourceSetFrontierTerminal,
    full_work_claim: BaseSourceSetFullWorkClaim,
    declared_role_count: int,
    bound_count: int,
    not_applicable_count: int,
    unavailable_count: int,
    ambiguous_count: int,
    contradicted_count: int,
    declared_compartment_count: int,
    included_legal_count: int,
    evidence_only_count: int,
    publication_only_count: int,
    outside_scoped_count: int,
    compartment_unavailable_count: int,
    unclassified_count: int,
    compartment_contradicted_count: int,
) -> str:
    return leaf_hash(
        "fi.base_source_set.account",
        {
            "role_rows": [role_row_leaf(row) for row in role_rows],
            "compartment_rows": [
                compartment_row_leaf(row) for row in compartment_rows
            ],
            "source_horizon": str(source_horizon),
            "frontier_terminal": str(frontier_terminal),
            "full_work_claim": str(full_work_claim),
            "declared_role_count": declared_role_count,
            "bound_count": bound_count,
            "not_applicable_count": not_applicable_count,
            "unavailable_count": unavailable_count,
            "ambiguous_count": ambiguous_count,
            "contradicted_count": contradicted_count,
            "declared_compartment_count": declared_compartment_count,
            "included_legal_count": included_legal_count,
            "evidence_only_count": evidence_only_count,
            "publication_only_count": publication_only_count,
            "outside_scoped_count": outside_scoped_count,
            "compartment_unavailable_count": compartment_unavailable_count,
            "unclassified_count": unclassified_count,
            "compartment_contradicted_count": compartment_contradicted_count,
            "policy": FI_BASE_SOURCE_SET_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def source_set_root_for(
    *,
    request_root: str,
    account_root: str,
    outcome: BaseSourceSetOutcome,
    bound_use_roots: tuple[str, ...],
) -> str:
    uses_root = set_root(
        "fi.base_source_set.bound_uses",
        bound_use_roots,
    )
    return leaf_hash(
        "fi.base_source_set.source_set",
        {
            "request_root": request_root,
            "account_root": account_root,
            "outcome": str(outcome),
            "bound_uses_root": uses_root,
            "policy": FI_BASE_SOURCE_SET_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )


def claim_root_for(
    *,
    request_root: str,
    outcome: BaseSourceSetOutcome,
    account_root: str,
    source_set_root: str | None,
    full_work_claim: BaseSourceSetFullWorkClaim,
) -> str:
    return leaf_hash(
        "fi.base_source_set.claim",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "source_set_root": source_set_root,
            "full_work_claim": str(full_work_claim),
            "policy": FI_BASE_SOURCE_SET_ORIGINAL_ENACTMENT_PROFILE_V0,
        },
    )
