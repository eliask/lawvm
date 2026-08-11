"""FI replay-product adapter for the read-only CNF dossier seam.

This module owns no replay, source, selection, or operation semantics.  It
packages the already-produced ``ReplayResult`` materialization, lineage, and
timeline evidence into the core CNF replay dossier.  FI currently has no
owner-supplied intrinsic node binding or selected-state/account-head roots, so
the resulting dossier remains a typed prerequisite report rather than a
positive CNF projection.
"""

from __future__ import annotations

from lawvm.core.cnf_replay_dossier import (
    CNFReplayContextEvidence,
    CNFReplayDossier,
)
from lawvm.core.cnf_owner_frontier import (
    CNFReplayOwnerFrontier,
    qualify_cnf_replay_owner_frontier,
)
from lawvm.core.cnf_selected_state_qualification import (
    CNFSelectedStateOwnerEvidence,
)
from lawvm.finland.statute import ReplayResult


def replay_result_to_cnf_dossier(replay: ReplayResult) -> CNFReplayDossier:
    """Bind one completed FI replay product to the CNF prerequisite seam.

    Only fields that FI's typed replay product actually owns are populated:
    work identity, materialization horizon, materialized IR, migration ledger,
    and address-keyed timeline evidence.  Missing selection/account heads and
    node identity/occupancy bindings are deliberately left absent for the
    core qualification gate to report.
    """

    if type(replay) is not ReplayResult:
        raise TypeError("replay must be exactly ReplayResult")
    products = replay.products
    timelines = tuple(products.timelines.values()) if products.timelines else ()
    as_of = (
        products.materialization_spec.as_of
        if products.materialization_spec is not None
        else None
    )
    return CNFReplayDossier(
        owner=CNFSelectedStateOwnerEvidence(
            owner_name="lawvm.finland.ReplayProducts",
            materialized_root=products.materialized_state.ir,
            lineage_ledger=products.identity_ledger,
            timeline_rows=timelines,
        ),
        context_evidence=CNFReplayContextEvidence(
            jurisdiction="fi",
            frontend_id="finland-replay-products",
            work_id=replay.id,
            as_of=as_of,
        ),
    )


def replay_result_to_cnf_owner_frontier(
    replay: ReplayResult,
) -> CNFReplayOwnerFrontier:
    """Expose FI's identity/occupancy/account-head owner frontier.

    ``ReplayProducts.identity_ledger`` and address-keyed timelines are passed
    through as evidence.  The helper never turns those carriers into an
    intrinsic binding, occupancy proof, selected-state root, or account head.
    """

    dossier = replay_result_to_cnf_dossier(replay)
    return qualify_cnf_replay_owner_frontier(
        dossier.owner,
        context_evidence=dossier.context_evidence,
        selected_state_root=dossier.selected_state_root,
    )


__all__ = [
    "replay_result_to_cnf_dossier",
    "replay_result_to_cnf_owner_frontier",
]
