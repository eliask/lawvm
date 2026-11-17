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

    def __post_init__(self) -> None:
        if type(self.occurrences) is not tuple or any(
            type(item) is not FinlandSourceStructuralOccurrence for item in self.occurrences
        ):
            raise TypeError(
                "FinlandSourceTopologyAttempt.occurrences must be deeply immutable tuple[FinlandSourceStructuralOccurrence, ...]"
            )
        if type(self.role_use_roots) is not tuple or any(type(item) is not str for item in self.role_use_roots):
            raise TypeError("FinlandSourceTopologyAttempt.role_use_roots must be deeply immutable tuple[str, ...]")
        if type(self.residual_codes) is not tuple or any(type(item) is not str for item in self.residual_codes):
            raise TypeError("FinlandSourceTopologyAttempt.residual_codes must be deeply immutable tuple[str, ...]")
        if (
            type(self.disposition) is not SourceAttemptDisposition
            or (self.owned_bytes_digest is not None and type(self.owned_bytes_digest) is not str)
            or (self.syntax_root is not None and type(self.syntax_root) is not str)
            or (self.population_root is not None and type(self.population_root) is not str)
            or any(type(value) is not str for value in (self.revision_id, self.attempt_root))
        ):
            raise TypeError("FinlandSourceTopologyAttempt requires exact immutable fields")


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

    def __post_init__(self) -> None:
        if type(self.attempts) is not tuple or any(
            type(item) is not FinlandSourceTopologyAttempt for item in self.attempts
        ):
            raise TypeError(
                "FinlandExactSourceTopologyAccount.attempts must be deeply immutable tuple[FinlandSourceTopologyAttempt, ...]"
            )
        if (
            any(
                type(value) is not int
                for value in (
                    self.in_population_count,
                    self.out_of_population_count,
                    self.attempt_count,
                    self.produced_attempt_count,
                    self.withheld_attempt_count,
                    self.unavailable_attempt_count,
                    self.contradicted_attempt_count,
                )
            )
            or any(type(value) is not bool for value in (self.inherited_bss_gap, self.empty_selection))
            or type(self.account_root) is not str
        ):
            raise TypeError("FinlandExactSourceTopologyAccount requires exact immutable fields")


@dataclass(frozen=True, slots=True)
class FinlandExactSourceTopologyComputation:
    request: FinlandExactSourceTopologyRequest
    outcome: SourceTopologyOutcome
    account: FinlandExactSourceTopologyAccount
    topology_root: str | None
    computation_root: str

    def __post_init__(self) -> None:
        if (
            type(self.request) is not FinlandExactSourceTopologyRequest
            or type(self.outcome) is not SourceTopologyOutcome
            or type(self.account) is not FinlandExactSourceTopologyAccount
            or (self.topology_root is not None and type(self.topology_root) is not str)
            or (type(self.computation_root) is not str)
        ):
            raise TypeError("FinlandExactSourceTopologyComputation requires exact immutable fields")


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
