"""Exact whole-node REPLACE reference semantics + translation validation.

Internal.v0, non-authorizing.  Owns a constructive reference cut that is
deliberately different from ``lawvm.core.exact_node_replace_check`` (no root
recomputation; closed subject-cone footprint algebra) and an account that
differentially compares the two cuts.

Acceptance / agreement never grants mutation, replay, portable permit,
publication, or serving authority.  Lean Packet 4 soundness is out of scope.
"""

from lawvm.core.exact_node_replace_translation.carriers import (
    PROTOCOL_ID,
    REFERENCE_ID,
    SCHEMA_ID,
    VALIDATOR_ID,
    ClosedReplaceReferenceExpectation,
    ExactNodeReplaceTranslationAccount,
    ReferenceHolds,
    ReferenceMatchResult,
    ReferenceReject,
    TranslationBothReject,
    TranslationCutDivergence,
    TranslationCutsAgree,
    TranslationValidationResult,
)
from lawvm.core.exact_node_replace_translation.reference import (
    derive_closed_replace_reference_expectation,
    match_transition_to_closed_replace_reference,
)
from lawvm.core.exact_node_replace_translation.validate import (
    ExactNodeReplaceTranslationRejected,
    compose_translation_validation,
    require_translation_cuts_agree,
    translation_validate_exact_node_replace_transition,
)

__all__ = [
    "PROTOCOL_ID",
    "REFERENCE_ID",
    "SCHEMA_ID",
    "VALIDATOR_ID",
    "ClosedReplaceReferenceExpectation",
    "ExactNodeReplaceTranslationAccount",
    "ExactNodeReplaceTranslationRejected",
    "ReferenceHolds",
    "ReferenceMatchResult",
    "ReferenceReject",
    "TranslationBothReject",
    "TranslationCutDivergence",
    "TranslationCutsAgree",
    "TranslationValidationResult",
    "compose_translation_validation",
    "derive_closed_replace_reference_expectation",
    "match_transition_to_closed_replace_reference",
    "require_translation_cuts_agree",
    "translation_validate_exact_node_replace_transition",
]
