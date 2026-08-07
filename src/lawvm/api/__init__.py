"""LawVM Semantic API — public read surface (slice 1).

Layers:
- ``domain`` — versioned DTOs (frozen dataclasses, no framework deps).
- ``service`` — ``LawVMService`` protocol + ``LocalService`` over real seams.
- ``sdk`` — minimal remote client with local/HTTP parity.
- ``app`` — FastAPI transport adapter (imported lazily; requires the ``api`` extra).

See  for the design contract.
"""

from lawvm.api.domain import (
    BatchItem,
    BatchResult,
    BatchResultItem,
    CapabilitiesResult,
    QueryValidationError,
    Readiness,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    ResolvedRef,
    StateQuery,
    StateResult,
    TimelineQuery,
    TimelineResult,
    TimelineVersion,
    WorkSummary,
    canonical_json,
    to_jsonable,
)
from lawvm.api.service import (
    LawVMService,
    LocalService,
    LocalServiceConfig,
    WorkNotFoundError,
    default_release,
)
from lawvm.api.sdk import RemoteService, RemoteServiceError

__all__ = [
    "BatchItem",
    "BatchResult",
    "BatchResultItem",
    "CapabilitiesResult",
    "LawVMService",
    "LocalService",
    "LocalServiceConfig",
    "QueryValidationError",
    "Readiness",
    "ReleaseIdentity",
    "RemoteService",
    "RemoteServiceError",
    "ResolveQuery",
    "ResolveResult",
    "ResolvedRef",
    "StateQuery",
    "StateResult",
    "TimelineQuery",
    "TimelineResult",
    "TimelineVersion",
    "WorkNotFoundError",
    "WorkSummary",
    "canonical_json",
    "default_release",
    "to_jsonable",
]
