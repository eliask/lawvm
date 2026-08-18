"""Independent checker for a Finland member-effect population.

Reconstructs identity, correspondence, Replace commitments, coverage, and
roots from detached facts.  It must not import the population builder,
incumbent lowerer, resolver, executor, timeline, PIT, oracle, or parser.
"""

from __future__ import annotations

from lawvm.core.canonical_intent import IntentKind, NodeTarget, Replace
from lawvm.finland.amendment_member_effect import (
    SEEDED_MEMBER_LABELS,
    FinlandAmendmentMemberDisposition,
    FinlandAmendmentMemberEffectPopulation,
    FinlandMemberPayloadCorrespondence,
)
from lawvm.finland.source_formula_carriage import (
    validate_finland_source_formula_occurrence_request,
)
from lawvm.substrate.roots import leaf_hash


def check_finland_amendment_member_effect_population(
    population: FinlandAmendmentMemberEffectPopulation,
) -> None:
    """Raise if the detached population is not internally reconstructible."""

    if type(population) is not FinlandAmendmentMemberEffectPopulation:
        raise TypeError(
            "population must be exactly FinlandAmendmentMemberEffectPopulation"
        )
    validate_finland_source_formula_occurrence_request(population.request)
    if population.authorizes_mutation is not False:
        raise ValueError("member-effect population cannot authorize mutation")
    if tuple(member.label for member in population.members) != SEEDED_MEMBER_LABELS:
        raise ValueError("checker requires the seeded two-member source order")
    identities = [member.member_identity for member in population.members]
    if len(set(identities)) != 2:
        raise ValueError("checker rejects collapsed member identities")
    owned = 0
    for member in population.members:
        if member.authorizes_mutation is not False:
            raise ValueError("member effect cannot authorize mutation")
        if member.disposition is FinlandAmendmentMemberDisposition.ACCEPTED:
            owned += 1
            if type(member.correspondence) is not FinlandMemberPayloadCorrespondence:
                raise ValueError("accepted member lost its correspondence")
            if type(member.action) is not Replace:
                raise ValueError("accepted member lost CanonicalIntent.Replace")
            if member.action.kind is not IntentKind.REPLACE:
                raise ValueError("accepted member action is not Replace")
            if (
                type(member.action.target) is not NodeTarget
                or member.action.target.address.path != (("section", member.label),)
            ):
                raise ValueError("Replace target does not match the member label")
            if member.correspondence.correspondence_root != leaf_hash(
                "fi.amendment_member_payload_correspondence.v1",
                {
                    "source_artifact_id": member.correspondence.source_artifact_id,
                    "source_revision_id": member.correspondence.source_revision_id,
                    "payload_source_path": [
                        list(step) for step in member.correspondence.payload_source_path
                    ],
                    "semantic_ir_path": [
                        list(step) for step in member.correspondence.semantic_ir_path
                    ],
                    "semantic_ir_hash": member.correspondence.semantic_ir_hash,
                    "producer_rule_id": member.correspondence.producer_rule_id,
                },
            ):
                raise ValueError("correspondence root is not reproducible")
        elif member.action is not None or member.correspondence is not None:
            raise ValueError("residual member must not carry action or correspondence")
        recomputed = leaf_hash(
            "fi.amendment_member_effect.v1",
            {
                "label": member.label,
                "member_identity": member.member_identity,
                "source_byte_span": (
                    list(member.source_byte_span)
                    if member.source_byte_span is not None
                    else None
                ),
                "quote_hash": member.quote_hash,
                "correspondence_root": (
                    None
                    if member.correspondence is None
                    else member.correspondence.correspondence_root
                ),
                "action_kind": None if member.action is None else member.action.kind.value,
                "disposition": member.disposition.value,
                "detail": member.detail,
            },
        )
        if member.effect_root != recomputed:
            raise ValueError("member effect root is not reproducible")
    if owned != population.coverage_owned:
        raise ValueError("owned coverage does not match accepted members")
    if population.coverage_owned + population.coverage_residual != 2:
        raise ValueError("coverage does not partition the two seeded members")
    expected_root = leaf_hash(
        "fi.amendment_member_effect_population.v1",
        {
            "formula_account_root": population.formula_account_root,
            "member_effect_roots": [member.effect_root for member in population.members],
            "coverage_total": population.coverage_total,
            "coverage_owned": population.coverage_owned,
            "coverage_residual": population.coverage_residual,
        },
    )
    if population.population_root != expected_root:
        raise ValueError("population root is not reproducible")
