"""Finite base-source role denominator and role terminals.

Observation plane only — see ``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §3.1.
"""

from enum import StrEnum


class BaseSourceRole(StrEnum):
    METADATA_EXPRESSION = "metadata_expression"
    BODY_STRUCTURE_EXPRESSION = "body_structure_expression"
    BODY_TEXT_EXPRESSION = "body_text_expression"
    ATTACHMENT_SOURCE = "attachment_source"
    EVIDENCE_ONLY_SOURCE = "evidence_only_source"


class BaseSourceRoleTerminal(StrEnum):
    BOUND = "Bound"
    UNRESOLVED_OWNED = "UnresolvedOwned"
    NOT_APPLICABLE = "NotApplicable"
    UNAVAILABLE = "Unavailable"
    AMBIGUOUS = "Ambiguous"
    CONTRADICTED = "Contradicted"


# Roles that may close as NotApplicable when no selected use is supplied.
OPTIONAL_BASE_SOURCE_ROLES: frozenset[BaseSourceRole] = frozenset(
    {
        BaseSourceRole.ATTACHMENT_SOURCE,
        BaseSourceRole.EVIDENCE_ONLY_SOURCE,
    }
)

# Required roles for a Produced full-work base-source-set observation.
REQUIRED_BASE_SOURCE_ROLES: frozenset[BaseSourceRole] = frozenset(
    {
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    }
)

# Default Finland original-enactment observation denominator.
DEFAULT_DECLARED_BASE_SOURCE_ROLES: tuple[BaseSourceRole, ...] = (
    BaseSourceRole.METADATA_EXPRESSION,
    BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
    BaseSourceRole.BODY_TEXT_EXPRESSION,
    BaseSourceRole.ATTACHMENT_SOURCE,
    BaseSourceRole.EVIDENCE_ONLY_SOURCE,
)
