"""Top-level base compartment kinds and dispositions.

Observation plane only — see ``notes/LAWVM_BASE_ORIGIN_PROGRAM.md`` §3.3.
"""

from enum import StrEnum


class BaseCompartmentKind(StrEnum):
    BODY = "body"
    ATTACHMENT = "attachment"
    SUPPLEMENT = "supplement"
    PUBLICATION_MEDIA = "publication_media"


class BaseCompartmentDisposition(StrEnum):
    INCLUDED_LEGAL_CONTENT = "IncludedLegalContent"
    EVIDENCE_ONLY = "EvidenceOnly"
    PUBLICATION_ONLY = "PublicationOnly"
    OUTSIDE_EXPLICIT_SCOPED_PRODUCT = "OutsideExplicitScopedProduct"
    UNAVAILABLE = "Unavailable"
    UNCLASSIFIED = "Unclassified"
    CONTRADICTED = "Contradicted"


DEFAULT_DECLARED_BASE_COMPARTMENTS: tuple[BaseCompartmentKind, ...] = (
    BaseCompartmentKind.BODY,
    BaseCompartmentKind.ATTACHMENT,
    BaseCompartmentKind.SUPPLEMENT,
    BaseCompartmentKind.PUBLICATION_MEDIA,
)
