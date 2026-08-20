"""UK insertion-target placement accounting (observation-only).

UK source instructions commonly name a section without spelling the enclosing
``Part``/``Chapter``.  The replay resolver may therefore place the inserted
node under a structurally agreeing neighbour while the canonical operation
address remains the source-named leaf (for example ``section:2a`` versus
``part:PART I/section:2A``).  The resulting tree can be source-faithful while
the core timeline still records the canonical path, so a bare timeline
comparison reports a paired ``timeline_without_ir`` / ``ir_without_timeline``
residual.

This module owns the first typed accounting seam for that family.  It projects
the existing ``MutationEvent`` evidence into a small frontend-local witness;
it does not rewrite an operation, alias a timeline, or grant replay authority.
The witness is deliberately structural: the event must be an insertion, carry
one or more created paths, carry the source-named resolved target, and have the
same kind/label leaf at a different *normalised* physical path.  Casing or
whitespace-only spelling differences are presentation, not a lineage delta;
the enclosing route must differ after normalisation.  Text equality, a fuzzy
label match, or a raw source-text predicate cannot create a witness.

The observation is useful even before the eventual placement/lineage model is
promoted: it counts the deterministic resolver family and keeps the paired
timeline residuals explainable instead of allowing a later projection to hide
them.  A future frontend-owned placement carrier may consume this witness to
bind a physical target or emit a migration event; this probe intentionally does
neither.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Iterable

from lawvm.core.mutation_boundary import TreePath
from lawvm.core.mutation_events import MutationEvent
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.uk_legislation.probe_base import (
    ProbeSpec,
    make_probe_observed_adjudication,
    make_probe_skip_adjudication,
    probe_env_enabled,
)

UK_TARGET_PLACEMENT_LINEAGE_GAP_KIND = (
    "uk_replay_target_placement_lineage_gap"
)

_PROBE_SPEC = ProbeSpec(
    env_flag="LAWVM_UK_TARGET_PLACEMENT_PROBE",
    kind=UK_TARGET_PLACEMENT_LINEAGE_GAP_KIND,
    skipped_kind="uk_replay_target_placement_probe_skipped",
    family="target_placement_lineage",
    audit_module_path=(
        "lawvm.uk_legislation.target_placement_probe."
        "derive_uk_insertion_placement_witnesses"
    ),
    witness_prior_art="uk_resolve_insertion_parent_agreeing_neighbor_container",
    core_registry_finding_kind="",
)


@dataclass(frozen=True, slots=True)
class UKInsertionPlacementWitness:
    """Typed evidence that a source-named insert landed at another path."""

    op_id: str
    source_statute: str
    canonical_target_path: TreePath
    placed_path: TreePath
    parent_path: TreePath
    helper: str
    outcome: str
    placement_rule_id: str = "uk_resolve_insertion_parent"

    def __post_init__(self) -> None:
        for field_name, value in (
            ("op_id", self.op_id),
            ("source_statute", self.source_statute),
            ("helper", self.helper),
            ("outcome", self.outcome),
            ("placement_rule_id", self.placement_rule_id),
        ):
            if type(value) is not str:
                raise TypeError(f"placement witness {field_name} must be text")
        if not self.op_id.strip() or not self.outcome.strip():
            raise ValueError("placement witness requires op_id and outcome")
        for field_name, path, allow_root in (
            ("canonical_target_path", self.canonical_target_path, False),
            ("placed_path", self.placed_path, False),
            ("parent_path", self.parent_path, True),
        ):
            if type(path) is not tuple:
                raise TypeError(f"placement witness {field_name} must be a tuple")
            if not path and not allow_root:
                raise ValueError(f"{field_name} must not be the root path")
            for index, step in enumerate(path):
                if (
                    type(step) is not tuple
                    or len(step) != 2
                    or type(step[0]) is not str
                    or type(step[1]) is not str
                ):
                    raise TypeError(
                        f"{field_name}[{index}] must be an exact pair of strings"
                    )
                kind, label = step
                if not kind or kind != kind.strip() or label != label.strip():
                    raise ValueError(
                        f"{field_name}[{index}] must use canonical path text"
                    )


def _normalised_leaf(path: TreePath) -> tuple[str, str] | None:
    if not path:
        return None
    kind, label = path[-1]
    kind_key = " ".join(str(kind or "").strip().lower().split())
    label_key = " ".join(str(label or "").strip().lower().split())
    if not kind_key or not label_key:
        return None
    return kind_key, label_key


def _normalised_path(path: TreePath) -> tuple[tuple[str, str], ...] | None:
    """Return the canonical comparison form for a typed tree path.

    The resolver may preserve publisher casing or incidental whitespace in a
    path segment.  Those spelling differences do not establish a distinct
    physical route, so the placement probe compares every segment using the
    same normalisation as the leaf check.  Malformed segments remain
    unclassified rather than becoming a guessed path.
    """

    normalised: list[tuple[str, str]] = []
    for segment in path:
        if len(segment) != 2:
            return None
        kind, label = segment
        kind_key = " ".join(str(kind or "").strip().lower().split())
        label_key = " ".join(str(label or "").strip().lower().split())
        if not kind_key or not label_key:
            return None
        normalised.append((kind_key, label_key))
    return tuple(normalised)


def _path_text(path: TreePath) -> str:
    return "/".join(f"{kind}:{label}" for kind, label in path)


def derive_uk_insertion_placement_witnesses(
    mutation_events: Iterable[MutationEvent],
) -> tuple[UKInsertionPlacementWitness, ...]:
    """Project structurally proven UK insertion placement differences.

    The function is a pure transform over replay-owned events.  It only emits
    when the target and created paths have an identical normalized leaf kind and
    label but are not the same normalized full path.  Ambiguous/malformed
    events are left unclassified and remain visible to the ordinary
    replay/timeline residuals.
    """

    witnesses: list[UKInsertionPlacementWitness] = []
    for event in mutation_events:
        if str(event.outcome or "").strip() != "inserted_node":
            continue
        target = event.resolved_target_path
        if target is None:
            continue
        target_leaf = _normalised_leaf(target)
        if target_leaf is None:
            continue
        for placed in event.created_paths:
            if not placed or placed == target:
                continue
            if _normalised_leaf(placed) != target_leaf:
                continue
            # Case/whitespace-only spelling differences describe the same
            # canonical address.  Retain genuinely different enclosing routes
            # as placement/lineage evidence.
            if _normalised_path(placed) == _normalised_path(target):
                continue
            witnesses.append(
                UKInsertionPlacementWitness(
                    op_id=str(event.op_id or ""),
                    source_statute=str(event.source_statute or ""),
                    canonical_target_path=tuple(target),
                    placed_path=tuple(placed),
                    parent_path=tuple(
                        event.parent_path
                        if event.parent_path is not None
                        else placed[:-1]
                    ),
                    helper=str(event.helper or ""),
                    outcome=str(event.outcome or ""),
                )
            )
    return tuple(witnesses)


def probe_uk_target_placement(
    mutation_events: Iterable[MutationEvent] | None,
    *,
    adjudications_out: list[CompileAdjudication] | None = None,
    source_statute: str = "",
) -> tuple[UKInsertionPlacementWitness, ...]:
    """Emit one non-blocking observation per proven physical-placement delta."""

    if not probe_env_enabled(_PROBE_SPEC.env_flag):
        return ()
    if mutation_events is None:
        return ()
    statute_id = str(source_statute or "")
    try:
        witnesses = derive_uk_insertion_placement_witnesses(mutation_events)
    # lawvm-failloud: probe failure emits a typed make_probe_skip_adjudication.
    except Exception as exc:  # noqa: BLE001 — probe failure remains audible
        if adjudications_out is not None:
            adjudications_out.append(
                make_probe_skip_adjudication(
                    _PROBE_SPEC,
                    statute_id=statute_id,
                    reason=(
                        f"probe_unexpected_error: {exc.__class__.__name__}: {exc!r}"
                    ),
                )
            )
        return ()

    for witness in witnesses:
        adjudication = make_probe_observed_adjudication(
            _PROBE_SPEC,
            statute_id=statute_id or witness.source_statute,
            op_id=witness.op_id,
            message=(
                "UK replay fold exit: a source-named insertion has a typed "
                "physical placement different from its canonical target path. "
                "The placement is retained as evidence; timeline identity and "
                "replay authority are not silently aliased."
            ),
            extra_detail={
                "reason_code": "insert_target_physical_path_differs",
                "placement_rule_id": witness.placement_rule_id,
                "canonical_target_path": _path_text(witness.canonical_target_path),
                "placed_path": _path_text(witness.placed_path),
                "parent_path": _path_text(witness.parent_path),
                "helper": witness.helper,
                "outcome": witness.outcome,
                "source_statute": witness.source_statute,
                "authority": "observation_only",
            },
        )
        if adjudications_out is not None:
            adjudications_out.append(adjudication)
    return witnesses


__all__ = [
    "UKInsertionPlacementWitness",
    "UK_TARGET_PLACEMENT_LINEAGE_GAP_KIND",
    "derive_uk_insertion_placement_witnesses",
    "probe_uk_target_placement",
]
