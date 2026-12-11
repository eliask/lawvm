"The reason vocabulary the FI assessment producers declare for their wire consumer.\n\n:func:`lawvm.core.assessment_bundle.build_assessment_bundle` emits an ``unresolved`` ledger\nreason per escalated unit, but the reason vocabulary belongs to the bundle's CONSUMER, not to the\njurisdiction-neutral emitter.\n\nEach of those collapses to the honest nearest v1 member and owes a\nprojection-loss receipt at emission; the PRECISE LawVM reason is never fabricated away — it\nsurvives in the producer's lawvm-native census and in the receipt's retained locator.\n\nA new member, or a v1 vocabulary change, is a conscious edit HERE: `ReasonProjection` refuses a\nnon-total table, a silently renamed token and a declared collapse that drops nothing.\n"

from lawvm.core.projection_loss import ReasonProjection
from lawvm.core.source_document.disposition import UnresolvedReason

__all__ = ["ASSESSMENT_V1_REASON_PROJECTION"]

#: The declared projection onto the reason vocabulary the FI assessment consumer profiles accept.
ASSESSMENT_V1_REASON_PROJECTION = ReasonProjection(
    target_schema="lawvm.unresolved_reason.v1",
    target_dimension="lawvm_unresolved_reason",
    mapping_version="lawvm.reason_projection.v1",
    tokens=(
        (UnresolvedReason.WITNESS_DISAGREEMENT.value, "witness_disagreement"),
        (UnresolvedReason.SOURCE_AMBIGUOUS.value, "source_ambiguous"),
        (UnresolvedReason.SOURCE_SEMANTIC_SPLIT.value, "source_semantic_split"),
        (UnresolvedReason.CONTENT_DIFFERENCE.value, "content_difference"),
        (UnresolvedReason.CENSUS_INCOMPLETE.value, "census_incomplete"),
        (UnresolvedReason.OUT_OF_CALIBRATION_DOMAIN.value, "out_of_calibration_domain"),
        (UnresolvedReason.CALIBRATION_INSUFFICIENT.value, "calibration_insufficient"),
        # Source-native XML validation uses this exact disposition token; no collapse occurs.
        (UnresolvedReason.NO_INDEPENDENT_REFERENCE.value, "no_independent_reference"),
        (UnresolvedReason.HUMAN_REQUIRED.value, "human_required"),
        # Collapsed members: no exact v1 token (each emission owes a projection-loss receipt).
        (UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value, "no_verifying_evidence"),
        (UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT.value, "witness_disagreement"),
        (UnresolvedReason.EQUIVALENCE_MASKING_RISK.value, "content_difference"),
        (UnresolvedReason.WITHIN_SOURCE_CONTRADICTION.value, "source_ambiguous"),
        (UnresolvedReason.OWNERSHIP_CONFLICT.value, "source_ambiguous"),
        (UnresolvedReason.POSITION_UNVERIFIED.value, "no_verifying_evidence"),
        (UnresolvedReason.EMPTY_NO_CLAIM.value, "no_verifying_evidence"),
    ),
    collapsed=frozenset(
        {
            UnresolvedReason.INDEPENDENT_PATH_UNAVAILABLE.value,
            UnresolvedReason.INDEPENDENT_APPLY_DISAGREEMENT.value,
            UnresolvedReason.EQUIVALENCE_MASKING_RISK.value,
            UnresolvedReason.WITHIN_SOURCE_CONTRADICTION.value,
            UnresolvedReason.OWNERSHIP_CONFLICT.value,
            UnresolvedReason.POSITION_UNVERIFIED.value,
            UnresolvedReason.EMPTY_NO_CLAIM.value,
        }
    ),
)
