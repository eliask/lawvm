"""UK replay-state adapter for the CNF owner-frontier audit.

The UK replay executor returns an immutable ``IRStatute`` and can emit typed
mutation/migration and timeline-snapshot side channels.  Those products do
not yet expose selected-state identity/incarnation, occupancy/tombstone, or
exact account-head owners.  This adapter reports that frontier without
replaying, selecting, hashing a guessed state root, or reading labels/text as
identity.
"""

from __future__ import annotations

from collections.abc import Sequence

from lawvm.core.cnf_owner_frontier import (
    CNFReplayOwnerFrontier,
    qualify_cnf_replay_owner_frontier,
)
from lawvm.core.cnf_replay_dossier import CNFReplayContextEvidence
from lawvm.core.cnf_selected_state_qualification import (
    CNFSelectedStateOwnerEvidence,
)
from lawvm.core.identity_ledger import IdentityLedger
from lawvm.core.ir import IRNode, IRStatute, ProvisionTimeline
from lawvm.core.provenance import MigrationEvent


def replay_state_to_cnf_owner_frontier(
    replayed: IRStatute,
    *,
    migration_events: Sequence[MigrationEvent] = (),
    timeline_rows: Sequence[ProvisionTimeline] = (),
    context_evidence: CNFReplayContextEvidence | None = None,
    selected_state_root: str | None = None,
) -> CNFReplayOwnerFrontier:
    """Qualify only owner evidence already exposed by UK replay.

    ``IRStatute.body`` is used as the ephemeral materialized-tree input.  The
    supplements compartment remains outside this narrow selected-state join;
    no synthetic wrapper/root is created for it.  Migration events and
    address-keyed timeline rows remain evidence-only in the returned report.
    """

    if type(replayed) is not IRStatute:
        raise TypeError("replayed must be exactly IRStatute")
    migration_values = tuple(migration_events)
    if any(type(event) is not MigrationEvent for event in migration_values):
        raise TypeError("migration_events must contain exact MigrationEvent values")
    timeline_values = tuple(timeline_rows)
    if any(type(row) is not ProvisionTimeline for row in timeline_values):
        raise TypeError("timeline_rows must contain exact ProvisionTimeline values")
    body = replayed.body
    if type(body) is not IRNode:
        raise TypeError("replayed.body must be exactly IRNode")
    owner = CNFSelectedStateOwnerEvidence(
        owner_name="lawvm.uk_legislation.UKReplayExecutor",
        materialized_root=body,
        lineage_ledger=IdentityLedger.from_events(migration_values),
        timeline_rows=timeline_values,
    )
    return qualify_cnf_replay_owner_frontier(
        owner,
        context_evidence=context_evidence,
        selected_state_root=selected_state_root,
    )


__all__ = ["replay_state_to_cnf_owner_frontier"]
