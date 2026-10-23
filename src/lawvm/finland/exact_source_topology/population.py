"""Source-structural occurrence carriers and profile name constants.

Shared types, encoders, and expanded-name constants only. Population
enumeration and region classification are derived independently in the
producer and the checker from these declarative constants (base-origin §11).
"""

from dataclasses import dataclass
from enum import StrEnum

from lawvm.substrate.roots import leaf_hash, seq_root

AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
EMPTY_NS = ""
FINLEX_NS = "http://data.finlex.fi/schema/finlex"

REGION_CARRIER_NAMES: frozenset[tuple[str, str]] = frozenset(
    {
        (AKN_NS, "body"),
        (EMPTY_NS, "body"),
        (AKN_NS, "attachments"),
        (EMPTY_NS, "attachments"),
        (AKN_NS, "schedules"),
        (EMPTY_NS, "schedules"),
    }
)

BODY_CARRIER_LOCAL_NAMES: frozenset[str] = frozenset({"body"})
ATTACHMENTS_CARRIER_LOCAL_NAMES: frozenset[str] = frozenset(
    {"attachments", "schedules"}
)

DOCUMENT_ROOT_NAMES: frozenset[tuple[str, str]] = frozenset(
    {
        (AKN_NS, "act"),
        (EMPTY_NS, "act"),
        (AKN_NS, "doc"),
        (EMPTY_NS, "doc"),
        (FINLEX_NS, "act"),
        (EMPTY_NS, "document"),
    }
)

ENVELOPE_NAMES: frozenset[tuple[str, str]] = frozenset(
    {
        (AKN_NS, "akomaNtoso"),
        (EMPTY_NS, "akomaNtoso"),
    }
)


class SourceRegionKind(StrEnum):
    BODY = "body"
    ATTACHMENTS = "attachments"
    OUTSIDE_DOCUMENT_ELEMENT = "outside_document_element"
    OUTSIDE_DECLARED_SCOPE = "outside_declared_body_attachments_scope"
    RETAINED_NON_ELEMENT = "retained_non_element"


class SourcePopulationChannel(StrEnum):
    IN_POPULATION = "in_population"
    OUT_OF_POPULATION = "out_of_population"


class SourceCarrierMarker(StrEnum):
    NONE = "none"
    PRIMARY_BODY = "primary_body"
    NESTED_OR_REPEATED_BODY = "nested_or_repeated_body"
    PRIMARY_ATTACHMENTS = "primary_attachments"
    NESTED_OR_REPEATED_ATTACHMENTS = "nested_or_repeated_attachments"


class SourceWrapperKind(StrEnum):
    DOCUMENT_ROOT = "document_root"
    REGION_CARRIER = "region_carrier"
    UNKNOWN = "unknown"
    NON_ELEMENT = "non_element"
    OUT_OF_SCOPE = "out_of_scope"


@dataclass(frozen=True, slots=True)
class FinlandSourceStructuralOccurrence:
    """One revision-local source structural occurrence."""

    revision_id: str
    occurrence_id: str
    parent_occurrence_id: str | None
    ordered_child_ids: tuple[str, ...]
    channel: SourcePopulationChannel
    region: SourceRegionKind
    carrier_marker: SourceCarrierMarker
    wrapper_kind: SourceWrapperKind
    namespace_uri: str
    local_name: str
    source_eid: str | None
    source_path: str
    syntax_unit_id: str


@dataclass(frozen=True, slots=True)
class SourcePopulationPartition:
    """Named partition result: occurrences, residuals, and completeness."""

    occurrences: tuple[FinlandSourceStructuralOccurrence, ...]
    residual_codes: tuple[str, ...]
    partition_complete: bool


def occurrence_leaf(row: FinlandSourceStructuralOccurrence) -> str:
    return leaf_hash(
        "fi.exact_source_topology.occurrence",
        {
            "revision_id": row.revision_id,
            "occurrence_id": row.occurrence_id,
            "parent_occurrence_id": row.parent_occurrence_id,
            "ordered_child_ids_root": seq_root(
                "fi.exact_source_topology.occurrence.children",
                row.ordered_child_ids,
            ),
            "channel": str(row.channel),
            "region": str(row.region),
            "carrier_marker": str(row.carrier_marker),
            "wrapper_kind": str(row.wrapper_kind),
            "namespace_uri": row.namespace_uri,
            "local_name": row.local_name,
            "source_eid": row.source_eid,
            "source_path": row.source_path,
            "syntax_unit_id": row.syntax_unit_id,
        },
    )


def population_root_for(
    *,
    revision_id: str,
    syntax_root: str,
    occurrences: tuple[FinlandSourceStructuralOccurrence, ...],
) -> str:
    return leaf_hash(
        "fi.exact_source_topology.population",
        {
            "revision_id": revision_id,
            "syntax_root": syntax_root,
            "occurrences_root": seq_root(
                "fi.exact_source_topology.population.occurrences",
                [occurrence_leaf(row) for row in occurrences],
            ),
        },
    )
