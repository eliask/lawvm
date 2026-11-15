"""ParseWitness — provenance record for every parsed operation.

Every op produced by the parser should be explainable: which construction
rule fired, which source spans were consumed, and which resolution rule
(if any) supplied inherited context.

This is the "universal debugging/evidence/UI substrate" from the Pro PEG3
review.  With witnesses:
  - every op knows which source spans justified it
  - effect intents know which clause spans produced them
  - UI can highlight source spans directly
  - review tools can say "this chapter renumber came from this consequence clause"

Architecture:
    parser → ParseWitness per op → attached to SurfaceTarget / ClauseAST / LegalOperation
    witnesses flow through the entire pipeline, never lost or reconstructed

Design:
    - Immutable (frozen dataclass)
    - References rule IDs from rule_registry.py (fi.* namespace)
    - Carries source span (token indices in filtered stream)
    - Optionally carries resolution context (for resolver-produced ops)

API tier
--------
Stable provenance substrate. This is intended to survive frontend migrations
and remain the cross-cutting witness contract.
"""

from dataclasses import dataclass
from typing import TypedDict
from collections.abc import Mapping

from lawvm.core.frozen_values import freeze_mapping
from lawvm.core.projection_rows import require_mapping_string
from lawvm.substrate.canonical_json import JsonValue

def _normalized_token_span(span: tuple[int, int] | list[int] | None, *, field_name: str) -> tuple[int, int] | None:
    if span is None:
        return None
    normalized = tuple(span)
    if len(normalized) != 2:
        raise ValueError(f"{field_name} must be a two-item half-open token span")
    start, end = normalized
    if type(start) is not int or type(end) is not int or start < 0 or end <= start:
        raise ValueError(f"{field_name} must be a non-empty half-open token span")
    return (start, end)


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ParseWitness:
    """Provenance record for a single parsed operation.

    Attributes:
        rule_id:     Parse rule that produced this op (e.g. "fi.section_ref").
                     References IDs from rule_registry.py.
        source_span: (start, end) token indices in the filtered stream that were
                     consumed to produce this op.  Half-open: [start, end).
        resolution:  If this op came from a resolution pass (backref, valiotsikko ref,
                     anaphoric), records the resolution rule and context.
    """
    rule_id: str
    source_span: tuple[int, int] | None = None
    resolution: ResolutionWitness | None = None

    def __post_init__(self) -> None:
        if not self.rule_id:
            raise ValueError("ParseWitness.rule_id must be non-empty")
        object.__setattr__(
            self,
            "source_span",
            _normalized_token_span(self.source_span, field_name="ParseWitness.source_span"),
        )
        if self.resolution is not None and not isinstance(self.resolution, ResolutionWitness):
            raise ValueError("ParseWitness.resolution must be a ResolutionWitness when provided")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ResolutionWitness:
    """Records how a resolution rule produced an op.

    Attributes:
        resolver_rule_id: The resolution rule that fired (e.g. "resolution.backref_singular").
        antecedent_span:  Source span of the ops that the resolution referenced
                          (the preceding section ops for a backref).
    context:          Optional structured context (e.g. {"is_singular": True}).
    """
    resolver_rule_id: str
    antecedent_span: tuple[int, int] | None = None
    context: Mapping[str, JsonValue] | None = None

    def __post_init__(self) -> None:
        if not self.resolver_rule_id:
            raise ValueError("ResolutionWitness.resolver_rule_id must be non-empty")
        object.__setattr__(
            self,
            "antecedent_span",
            _normalized_token_span(
                self.antecedent_span,
                field_name="ResolutionWitness.antecedent_span",
            ),
        )
        if self.context is not None:
            object.__setattr__(self, "context", freeze_mapping(self.context))


class ResolutionWitnessProjection(TypedDict):
    resolver_rule_id: str
    antecedent_span: list[int] | None
    context: dict[str, JsonValue] | None


class ParseWitnessProjection(TypedDict):
    rule_id: str
    source_span: list[int] | None
    resolution: ResolutionWitnessProjection | None


def _projection_span(value: list[int] | None, *, field_name: str) -> tuple[int, int] | None:
    if value is None:
        return None
    if len(value) != 2:
        raise ValueError(f"{field_name} must be a two-item token span")
    return (value[0], value[1])


def parse_witness_to_dict(witness: ParseWitness) -> ParseWitnessProjection:
    """Project a parse witness without losing its typed provenance fields."""
    if not isinstance(witness, ParseWitness):
        raise ValueError("parse_witness_to_dict requires a ParseWitness")
    resolution = witness.resolution
    return {
        "rule_id": witness.rule_id,
        "source_span": list(witness.source_span) if witness.source_span else None,
        "resolution": None
        if resolution is None
        else {
            "resolver_rule_id": resolution.resolver_rule_id,
            "antecedent_span": (
                list(resolution.antecedent_span)
                if resolution.antecedent_span
                else None
            ),
            "context": (
                dict(resolution.context)
                if resolution.context is not None
                else None
            ),
        },
    }


def parse_witness_from_dict(value: ParseWitnessProjection) -> ParseWitness:
    """Restore the typed witness carried by a serialized phase-boundary row."""
    if not isinstance(value, Mapping):
        raise ValueError("serialized parse witness must be a mapping")
    resolution_value = value.get("resolution")
    resolution: ResolutionWitness | None = None
    if resolution_value is not None:
        if not isinstance(resolution_value, Mapping):
            raise ValueError("serialized parse witness resolution must be a mapping")
        context = resolution_value.get("context")
        if context is not None and not isinstance(context, Mapping):
            raise ValueError("serialized parse witness resolution context must be a mapping")
        resolution = ResolutionWitness(
            resolver_rule_id=require_mapping_string(
                resolution_value.get("resolver_rule_id"),
                owner="ResolutionWitness",
                field_name="resolver_rule_id",
                required=False,
            ),
            antecedent_span=_projection_span(
                resolution_value.get("antecedent_span"),
                field_name="serialized parse witness antecedent_span",
            ),
            context=context,
        )
    return ParseWitness(
        rule_id=require_mapping_string(
            value.get("rule_id"),
            owner="ParseWitness",
            field_name="rule_id",
            required=False,
        ),
        source_span=_projection_span(
            value.get("source_span"),
            field_name="serialized parse witness source_span",
        ),
        resolution=resolution,
    )
