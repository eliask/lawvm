"""Inventory and scope classification for Fedlex impact witnesses.

The classifier is deliberately a total, read-only filter: one input impact
always produces one row, including rejected and unresolved rows.  It does not
turn an accepted inventory row into a legal operation; source publication
parsing and a later phase-local dry-run gate still have to prove the payload.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from lawvm.substrate.canonical_json import JsonValue
from lawvm.switzerland.sources import (
    CHFinding,
    CHImpactDisposition,
    CHImpactWitness,
    CH_PUBLICATION_BOUNDARY,
    FEDLEX_LEGICONSO_INFORMATION_SOURCE,
)


# Explicit disposition precedence keeps mixed evidence deterministic.  A
# blocking unresolved/source-sparse fact outranks a non-blocking scope or lane
# classification; the row still retains every finding either way.
_DISPOSITION_PRIORITY: dict[CHImpactDisposition, int] = {
    CHImpactDisposition.ACCEPTED_CANDIDATE: 0,
    CHImpactDisposition.OUT_OF_SCOPE: 1,
    CHImpactDisposition.UNSUPPORTED: 2,
    CHImpactDisposition.SOURCE_SPARSE: 3,
    CHImpactDisposition.UNRESOLVED: 4,
}


@dataclass(frozen=True, slots=True)
class CHImpactInventoryRow:
    """One conserved inventory row and every reason it is or is not claimable."""

    witness: CHImpactWitness
    disposition: CHImpactDisposition
    findings: tuple[CHFinding, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.witness, CHImpactWitness):
            raise TypeError("CHImpactInventoryRow.witness must be CHImpactWitness")
        if not isinstance(self.disposition, CHImpactDisposition):
            raise TypeError("CHImpactInventoryRow.disposition must be CHImpactDisposition")
        if type(self.findings) is not tuple or not all(
            isinstance(item, CHFinding) for item in self.findings
        ):
            raise TypeError("CHImpactInventoryRow.findings must be tuple[CHFinding, ...]")
        if self.disposition is CHImpactDisposition.ACCEPTED_CANDIDATE and self.findings:
            raise ValueError("accepted Swiss impact rows cannot hide findings")
        if self.disposition is not CHImpactDisposition.ACCEPTED_CANDIDATE and not self.findings:
            raise ValueError("non-accepted Swiss impact rows must retain a finding")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.impact_inventory_row.v0",
            "impact_id": self.witness.impact_id,
            "impact": self.witness.to_jsonable(),
            "disposition": self.disposition.value,
            "findings": [item.to_jsonable() for item in self.findings],
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


def _finding(
    *,
    rule_id: str,
    reason: str,
    blocking: bool,
    source_locator: str,
) -> CHFinding:
    return CHFinding(
        rule_id=rule_id,
        phase="inventory",
        family="source_pathology" if blocking else "scope_filter",
        reason=reason,
        blocking=blocking,
        strict_disposition="block" if blocking else "record",
        source_locator=source_locator,
    )


def classify_impact(witness: CHImpactWitness) -> CHImpactInventoryRow:
    """Classify one impact without dropping it from the inventory.

    The accepted lane is intentionally narrow: post-boundary, explicitly
    non-historical, Legiconso-sourced, vocabulary-resolved, subdivision-bound,
    and associated with a resulting consolidation.  Any missing fact remains
    a typed source row rather than a guessed default.
    """

    if not isinstance(witness, CHImpactWitness):
        raise TypeError("classify_impact expects CHImpactWitness")

    findings: list[CHFinding] = []
    disposition = CHImpactDisposition.ACCEPTED_CANDIDATE

    def add(
        rule_id: str,
        reason: str,
        *,
        blocking: bool,
        next_disposition: CHImpactDisposition,
    ) -> None:
        nonlocal disposition
        findings.append(
            _finding(
                rule_id=rule_id,
                reason=reason,
                blocking=blocking,
                source_locator=witness.impact_uri,
            )
        )
        if _DISPOSITION_PRIORITY[next_disposition] > _DISPOSITION_PRIORITY[disposition]:
            disposition = next_disposition

    if witness.impact_date < CH_PUBLICATION_BOUNDARY:
        add(
            "ch_scope_before_2022_05_30",
            "impact effective date is before the initial Swiss publication boundary",
            blocking=False,
            next_disposition=CHImpactDisposition.OUT_OF_SCOPE,
        )
    if witness.historical_impact is True:
        add(
            "ch_historical_impact",
            "historicalImpact is explicitly true",
            blocking=False,
            next_disposition=CHImpactDisposition.OUT_OF_SCOPE,
        )
    elif witness.historical_impact is None:
        add(
            "ch_historical_flag_unresolved",
            "historicalImpact is not explicitly false",
            blocking=True,
            next_disposition=CHImpactDisposition.UNRESOLVED,
        )

    if witness.information_source_uri is None:
        add(
            "ch_information_source_missing",
            "information-source provenance is absent",
            blocking=True,
            next_disposition=CHImpactDisposition.SOURCE_SPARSE,
        )
    elif witness.information_source_uri != FEDLEX_LEGICONSO_INFORMATION_SOURCE:
        add(
            "ch_information_source_not_legiconso",
            "impact is outside the initial data-from-legiconso lane",
            blocking=False,
            next_disposition=CHImpactDisposition.UNSUPPORTED,
        )

    if witness.impact_type_uri is None or witness.impact_type_label is None:
        add(
            "ch_unknown_vocab_concept",
            "impact type vocabulary has not been resolved to a URI and label",
            blocking=True,
            next_disposition=CHImpactDisposition.UNRESOLVED,
        )
    if witness.consolidated_by_uri is None:
        add(
            "ch_resulting_consolidation_unresolved",
            "impact has no resulting Classified Compilation witness",
            blocking=True,
            next_disposition=CHImpactDisposition.SOURCE_SPARSE,
        )
    if witness.target_subdivision_type is None or witness.target_subdivision_label is None:
        add(
            "ch_target_subdivision_unresolved",
            "impact target lacks an explicit subdivision type and label",
            blocking=True,
            next_disposition=CHImpactDisposition.SOURCE_SPARSE,
        )

    return CHImpactInventoryRow(witness, disposition, tuple(findings))


__all__ = ["CHImpactInventoryRow", "classify_impact"]
