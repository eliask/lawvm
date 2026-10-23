"""Exact source-topology account carriers and independent root constructors.

Root helpers are shared by the producer and the independent checker so the
checker can recompute roots without calling the producer.
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.finland.exact_source_topology.population import (
    FinlandSourceStructuralOccurrence,
    occurrence_leaf,
)
from lawvm.finland.exact_source_topology.request import (
    FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
    FinlandExactSourceTopologyRequest,
)
from lawvm.substrate.roots import leaf_hash, seq_root, set_root


class SourceTopologyOutcome(StrEnum):
    PRODUCED = "SourceTopologyProduced"
    WITHHELD = "SourceTopologyWithheld"
    UNAVAILABLE = "SourceTopologyUnavailable"
    CONTRADICTED = "SourceTopologyContradicted"


class SourceAttemptDisposition(StrEnum):
    PRODUCED = "SourceAttemptProduced"
    WITHHELD = "SourceAttemptWithheld"
    UNAVAILABLE = "SourceAttemptUnavailable"
    CONTRADICTED = "SourceAttemptContradicted"


@dataclass(frozen=True, slots=True)
class FinlandSourceTopologyAttempt:
    """Per-selected-revision source-topology attempt."""

    revision_id: str
    disposition: SourceAttemptDisposition
    owned_bytes_digest: str | None
    syntax_root: str | None
    population_root: str | None
    occurrences: tuple[FinlandSourceStructuralOccurrence, ...]
    role_use_roots: tuple[str, ...]
    residual_codes: tuple[str, ...]
    attempt_root: str


@dataclass(frozen=True, slots=True)
class FinlandExactSourceTopologyAccount:
    attempts: tuple[FinlandSourceTopologyAttempt, ...]
    in_population_count: int
    out_of_population_count: int
    attempt_count: int
    produced_attempt_count: int
    withheld_attempt_count: int
    unavailable_attempt_count: int
    contradicted_attempt_count: int
    inherited_bss_gap: bool
    empty_selection: bool
    account_root: str


@dataclass(frozen=True, slots=True)
class FinlandExactSourceTopologyComputation:
    request: FinlandExactSourceTopologyRequest
    outcome: SourceTopologyOutcome
    account: FinlandExactSourceTopologyAccount
    topology_root: str | None
    computation_root: str


def attempt_root_for(
    *,
    revision_id: str,
    disposition: SourceAttemptDisposition,
    owned_bytes_digest: str | None,
    syntax_root: str | None,
    population_root: str | None,
    occurrences: tuple[FinlandSourceStructuralOccurrence, ...],
    role_use_roots: tuple[str, ...],
    residual_codes: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.exact_source_topology.attempt",
        {
            "revision_id": revision_id,
            "disposition": str(disposition),
            "owned_bytes_digest": owned_bytes_digest,
            "syntax_root": syntax_root,
            "population_root": population_root,
            "occurrences_root": seq_root(
                "fi.exact_source_topology.attempt.occurrences",
                [occurrence_leaf(row) for row in occurrences],
            ),
            "role_use_roots_root": set_root(
                "fi.exact_source_topology.attempt.role_uses",
                role_use_roots,
            ),
            "residual_codes_root": set_root(
                "fi.exact_source_topology.attempt.residuals",
                (
                    leaf_hash(
                        "fi.exact_source_topology.residual",
                        {"code": code},
                    )
                    for code in residual_codes
                ),
            ),
        },
    )


def account_root_for(
    *,
    attempts: tuple[FinlandSourceTopologyAttempt, ...],
    in_population_count: int,
    out_of_population_count: int,
    attempt_count: int,
    produced_attempt_count: int,
    withheld_attempt_count: int,
    unavailable_attempt_count: int,
    contradicted_attempt_count: int,
    inherited_bss_gap: bool,
    empty_selection: bool,
) -> str:
    return leaf_hash(
        "fi.exact_source_topology.account",
        {
            "attempts_root": seq_root(
                "fi.exact_source_topology.account.attempts",
                [attempt.attempt_root for attempt in attempts],
            ),
            "in_population_count": in_population_count,
            "out_of_population_count": out_of_population_count,
            "attempt_count": attempt_count,
            "produced_attempt_count": produced_attempt_count,
            "withheld_attempt_count": withheld_attempt_count,
            "unavailable_attempt_count": unavailable_attempt_count,
            "contradicted_attempt_count": contradicted_attempt_count,
            "inherited_bss_gap": inherited_bss_gap,
            "empty_selection": empty_selection,
            "policy": FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
        },
    )


def topology_root_for(
    *,
    request_root: str,
    account_root: str,
    outcome: SourceTopologyOutcome,
    attempt_roots: tuple[str, ...],
) -> str:
    return leaf_hash(
        "fi.exact_source_topology.topology",
        {
            "request_root": request_root,
            "account_root": account_root,
            "outcome": str(outcome),
            "attempts_root": seq_root(
                "fi.exact_source_topology.topology.attempts",
                attempt_roots,
            ),
            "policy": FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
        },
    )


def computation_root_for(
    *,
    request_root: str,
    outcome: SourceTopologyOutcome,
    account_root: str,
    topology_root: str | None,
) -> str:
    return leaf_hash(
        "fi.exact_source_topology.computation",
        {
            "request_root": request_root,
            "outcome": str(outcome),
            "account_root": account_root,
            "topology_root": topology_root,
            "policy": FI_EXACT_SOURCE_TOPOLOGY_ORIGINAL_ENACTMENT_AKN_V0,
        },
    )
