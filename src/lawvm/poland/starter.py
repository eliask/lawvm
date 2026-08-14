"""Conservative blocked surface for source units outside Polish v1.

The typed Polish AST/lowering/replay vertical handles admitted families.  This
legacy P5 adapter remains useful for an inventory lane whose source unit has
not yet been classified: it preserves the unit as evidence and emits no
canonical effect or replay claim.
"""

from __future__ import annotations

from collections.abc import Iterable

from jurisdiction_starter.p5_runtime_scaffold import (
    StarterP5RuntimeScaffold,
    StarterP5SourceUnit,
    build_blocked_p5_runtime_scaffold,
)


FRONTEND_ID = "poland"


def build_blocked_clause_surface(
    *,
    run_id: str,
    source_id: str,
    source_units: Iterable[StarterP5SourceUnit],
    base_id: str | None = None,
) -> StarterP5RuntimeScaffold:
    """Preserve inventoried source units as non-claim P5 evidence."""

    return build_blocked_p5_runtime_scaffold(
        frontend_id=FRONTEND_ID,
        run_id=run_id,
        source_id=source_id,
        base_id=base_id,
        source_units=source_units,
        blocked_reason=(
            "Polish source unit is outside the admitted v1 grammar; preserve "
            "it as a typed residual until a source-owned production exists."
        ),
    )


__all__ = ["FRONTEND_ID", "build_blocked_clause_surface"]
