"""Typed comparison surfaces for replay versus e-Gov checkpoints."""

from __future__ import annotations

from dataclasses import dataclass

from lawvm.core.ir import IRStatute
from lawvm.core import tree_ops


JAPAN_CHECKPOINT_COORDINATE_METADATA_RULE_ID = (
    "japan.checkpoint.coordinate_metadata.v1"
)
_COORDINATE_METADATA_KEYS = frozenset(
    {"effective_date", "revision_id", "source_locator", "source_sha256"}
)


@dataclass(frozen=True, slots=True)
class JPCheckpointComparison:
    body_equal: bool
    supplements_equal: bool
    metadata_equal: bool
    classification: str
    differing_planes: tuple[str, ...]
    comparison_scope: str = "full_body"
    ignored_coordinate_metadata_keys: tuple[str, ...] = ()
    coordinate_metadata_rule_id: str = JAPAN_CHECKPOINT_COORDINATE_METADATA_RULE_ID

    @property
    def exact(self) -> bool:
        return self.body_equal and self.supplements_equal and self.metadata_equal

    def as_dict(self) -> dict[str, object]:
        return {
            "body_equal": self.body_equal,
            "supplements_equal": self.supplements_equal,
            "metadata_equal": self.metadata_equal,
            "classification": self.classification,
            "differing_planes": list(self.differing_planes),
            "comparison_scope": self.comparison_scope,
            "ignored_coordinate_metadata_keys": list(self.ignored_coordinate_metadata_keys),
            "coordinate_metadata_rule_id": self.coordinate_metadata_rule_id,
            "exact": self.exact,
        }


def compare_japanese_checkpoint(
    replayed: IRStatute,
    observed: IRStatute,
    *,
    target_path: tuple[tuple[str, str], ...] | None = None,
) -> JPCheckpointComparison:
    """Compare legal body, supplements and metadata as separate planes.

    A source-derived edge may prove one target region before it owns the
    complete consolidated body.  ``target_path`` therefore narrows only the
    body-plane comparison; supplements and metadata remain independently
    visible.
    """

    if target_path is None:
        body_equal = replayed.body.to_jsonable_dict() == observed.body.to_jsonable_dict()
        comparison_scope = "full_body"
    else:
        replayed_node = tree_ops.resolve(replayed.body, target_path)
        observed_node = tree_ops.resolve(observed.body, target_path)
        body_equal = (
            replayed_node is not None
            and observed_node is not None
            and replayed_node.to_jsonable_dict() == observed_node.to_jsonable_dict()
        )
        comparison_scope = "/".join(f"{kind}:{label}" for kind, label in target_path)
    supplements_equal = tuple(
        supplement.to_jsonable_dict() for supplement in replayed.supplements
    ) == tuple(supplement.to_jsonable_dict() for supplement in observed.supplements)
    replayed_metadata = dict(replayed.metadata)
    observed_metadata = dict(observed.metadata)
    raw_metadata_differences = {
        key
        for key in set(replayed_metadata) | set(observed_metadata)
        if replayed_metadata.get(key) != observed_metadata.get(key)
    }
    ignored_coordinate_metadata_keys = tuple(
        sorted(raw_metadata_differences & _COORDINATE_METADATA_KEYS)
    )
    semantic_metadata_differences = raw_metadata_differences - _COORDINATE_METADATA_KEYS
    metadata_equal = not semantic_metadata_differences
    differing: list[str] = []
    if not body_equal:
        differing.append("target_body")
    if not supplements_equal:
        differing.append("supplementary_projection")
    if not metadata_equal:
        differing.append("metadata")
    if not differing and ignored_coordinate_metadata_keys:
        classification = "coordinate_metadata_projection"
    elif not differing:
        classification = "exact_agreement"
    elif body_equal and not supplements_equal:
        classification = "projection_profile_mismatch"
    elif body_equal and metadata_equal and ignored_coordinate_metadata_keys:
        classification = "coordinate_metadata_projection"
    elif not body_equal:
        classification = "deterministic_or_source_gap"
    else:
        classification = "metadata_or_coordinate_mismatch"
    return JPCheckpointComparison(
        body_equal=body_equal,
        supplements_equal=supplements_equal,
        metadata_equal=metadata_equal,
        classification=classification,
        differing_planes=tuple(differing),
        comparison_scope=comparison_scope,
        ignored_coordinate_metadata_keys=ignored_coordinate_metadata_keys,
    )


__all__ = [
    "JAPAN_CHECKPOINT_COORDINATE_METADATA_RULE_ID",
    "JPCheckpointComparison",
    "compare_japanese_checkpoint",
]
