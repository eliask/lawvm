"""Finland E2 index projector — field-preserving projection only.

Structurally incapable of source parse, target resolve, op execute,
temporal/dependency planning, migration infer, oracle interpret, fold
reconciliation, or calling timeline compilers, PIT materializers,
frontend apply, or tree mutation helpers.  Observation ≠ authority.
"""

from dataclasses import dataclass, field
from typing import ClassVar, Protocol

from lawvm.core.ir import IRNode
from lawvm.finland.e2_shadow_history import (
    FinlandE2ContentEntry,
    FinlandE2IndexDisposition,
    FinlandE2ShadowHistory,
)
from lawvm.substrate.roots import leaf_hash

_PROJECTION_DOMAIN = "fi.e2_index_projection.v1"
_VERSION_DOMAIN = "fi.e2_projected_version.v1"
_PIT_DOMAIN = "fi.e2_projected_pit_selection.v1"

FINLAND_E2_INDEX_PROJECTOR_RULE_ID = (
    "fi.e2_index_projector.exact_whole_section_replace.v1"
)


class FinlandE2ContentResolver(Protocol):
    """Confined content resolver over the committed retention domain only."""

    def resolve(self, content_ref: str) -> IRNode:
        """Return typed content for ``content_ref`` or raise."""


@dataclass(frozen=True, slots=True)
class FinlandE2ConfinedContentResolver:
    """Resolver that fails closed outside the committed retention domain."""

    domain: dict[str, FinlandE2ContentEntry]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def resolve(self, content_ref: str) -> IRNode:
        if type(content_ref) is not str or not content_ref.startswith("sha256:"):
            raise ValueError("e2_content_reference_unavailable: malformed content ref")
        entry = self.domain.get(content_ref)
        if entry is None:
            raise ValueError(
                "e2_content_reference_unavailable: content ref outside retention domain"
            )
        return entry.content


@dataclass(frozen=True, slots=True)
class FinlandE2ProjectedVersion:
    """One projected timeline version row (non-serving)."""

    address_path: tuple[tuple[str, str], ...]
    label: str
    effective: str | None
    enacted: str | None
    expires: str | None
    content_ref: str
    content: IRNode
    source_statute_id: str | None
    operation_sequence: int | None
    outcome_root: str
    delta_root: str
    version_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "version_root",
            leaf_hash(
                _VERSION_DOMAIN,
                {
                    "address_path": [list(step) for step in self.address_path],
                    "label": self.label,
                    "effective": self.effective,
                    "enacted": self.enacted,
                    "expires": self.expires,
                    "content_ref": self.content_ref,
                    "source_statute_id": self.source_statute_id,
                    "operation_sequence": self.operation_sequence,
                    "outcome_root": self.outcome_root,
                    "delta_root": self.delta_root,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2ProjectedPitSelection:
    """Query selection over already-committed validity rails (non-semantic)."""

    as_of: str
    address_path: tuple[tuple[str, str], ...]
    selected_version_root: str | None
    selected_content_ref: str | None
    selection_status: str
    detail: str
    selection_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "selection_root",
            leaf_hash(
                _PIT_DOMAIN,
                {
                    "as_of": self.as_of,
                    "address_path": [list(step) for step in self.address_path],
                    "selected_version_root": self.selected_version_root,
                    "selected_content_ref": self.selected_content_ref,
                    "selection_status": self.selection_status,
                    "detail": self.detail,
                },
            ),
        )


@dataclass(frozen=True, slots=True)
class FinlandE2IndexProjectionResult:
    """Projected index + residuals/findings/coverage (non-granting)."""

    versions: tuple[FinlandE2ProjectedVersion, ...]
    residuals: tuple[str, ...]
    findings: tuple[str, ...]
    coverage_emit_version: int
    coverage_non_indexed: int
    coverage_missing_content: int
    projection_root: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "projection_root",
            leaf_hash(
                _PROJECTION_DOMAIN,
                {
                    "version_roots": [version.version_root for version in self.versions],
                    "residuals": list(self.residuals),
                    "findings": list(self.findings),
                    "coverage_emit_version": self.coverage_emit_version,
                    "coverage_non_indexed": self.coverage_non_indexed,
                    "coverage_missing_content": self.coverage_missing_content,
                    "rule_id": FINLAND_E2_INDEX_PROJECTOR_RULE_ID,
                },
            ),
        )


def project_e2_index(
    shadow_history: FinlandE2ShadowHistory,
    content_resolver: FinlandE2ContentResolver,
) -> FinlandE2IndexProjectionResult:
    """Project a timeline-index value from sealed shadow history only."""

    if type(shadow_history) is not FinlandE2ShadowHistory:
        raise TypeError("shadow_history must be exactly FinlandE2ShadowHistory")
    versions: list[FinlandE2ProjectedVersion] = []
    residuals: list[str] = []
    findings: list[str] = []
    emit_count = 0
    non_indexed = 0
    missing_content = 0

    for wave in shadow_history.waves:
        for delta in wave.index_deltas:
            if delta.index_disposition is FinlandE2IndexDisposition.NON_INDEXED:
                non_indexed += 1
                continue
            if delta.index_disposition is FinlandE2IndexDisposition.EMIT_TOMBSTONE:
                findings.append("tombstone_not_in_replace_slice")
                continue
            if delta.index_disposition is not FinlandE2IndexDisposition.EMIT_VERSION:
                residuals.append(f"unknown_index_disposition:{delta.index_disposition.value}")
                continue
            emit_count += 1
            if delta.after_content_ref is None:
                missing_content += 1
                residuals.append(
                    f"e2_content_reference_unavailable:label={delta.label}"
                )
                continue
            try:
                content = content_resolver.resolve(delta.after_content_ref)
            except ValueError as error:
                missing_content += 1
                residuals.append(str(error))
                continue
            versions.append(
                FinlandE2ProjectedVersion(
                    address_path=delta.address_path,
                    label=delta.label,
                    effective=delta.effective,
                    enacted=delta.enacted,
                    expires=delta.expires,
                    content_ref=delta.after_content_ref,
                    content=content,
                    source_statute_id=delta.source_statute_id,
                    operation_sequence=delta.operation_sequence,
                    outcome_root=delta.outcome_root,
                    delta_root=delta.delta_root,
                )
            )

    return FinlandE2IndexProjectionResult(
        versions=tuple(versions),
        residuals=tuple(residuals),
        findings=tuple(findings),
        coverage_emit_version=emit_count,
        coverage_non_indexed=non_indexed,
        coverage_missing_content=missing_content,
    )


def project_e2_pit_selection(
    projection: FinlandE2IndexProjectionResult,
    *,
    address_path: tuple[tuple[str, str], ...],
    as_of: str,
) -> FinlandE2ProjectedPitSelection:
    """Select a committed version by already-decided effective rails only."""

    if type(projection) is not FinlandE2IndexProjectionResult:
        raise TypeError("projection must be exactly FinlandE2IndexProjectionResult")
    if type(as_of) is not str or len(as_of) != 10:
        raise ValueError("as_of must be YYYY-MM-DD")
    candidates = [
        version
        for version in projection.versions
        if version.address_path == address_path
    ]
    if not candidates:
        return FinlandE2ProjectedPitSelection(
            as_of=as_of,
            address_path=address_path,
            selected_version_root=None,
            selected_content_ref=None,
            selection_status="no_projected_version",
            detail="no projected emit_version for address",
        )
    eligible: list[FinlandE2ProjectedVersion] = []
    for version in candidates:
        if version.effective is None:
            return FinlandE2ProjectedPitSelection(
                as_of=as_of,
                address_path=address_path,
                selected_version_root=None,
                selected_content_ref=None,
                selection_status="missing_history_field",
                detail="projected version lacks committed effective coordinate",
            )
        if version.effective <= as_of:
            eligible.append(version)
    if not eligible:
        return FinlandE2ProjectedPitSelection(
            as_of=as_of,
            address_path=address_path,
            selected_version_root=None,
            selected_content_ref=None,
            selection_status="before_first_amendment",
            detail="as_of precedes all committed effective coordinates",
        )
    # Stable selection: highest operation_sequence among eligible, then root.
    eligible.sort(
        key=lambda version: (
            version.operation_sequence if version.operation_sequence is not None else -1,
            version.version_root,
        )
    )
    selected = eligible[-1]
    return FinlandE2ProjectedPitSelection(
        as_of=as_of,
        address_path=address_path,
        selected_version_root=selected.version_root,
        selected_content_ref=selected.content_ref,
        selection_status="selected",
        detail="selected by committed effective rail and operation_sequence",
    )


def content_resolver_from_shadow(
    shadow_history: FinlandE2ShadowHistory,
) -> FinlandE2ConfinedContentResolver:
    """Build a confined resolver over the shadow retention domain only."""

    domain = {entry.content_ref: entry for entry in shadow_history.content_entries}
    return FinlandE2ConfinedContentResolver(domain=domain)
