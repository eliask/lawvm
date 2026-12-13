"""LawVM Semantic API — remote client (layer D, minimal).

A thin HTTP client implementing the same :class:`~lawvm.api.service.LawVMService`
protocol so local and remote usage return the same wire data (parity contract).
Requires ``httpx`` (part of the ``api`` extra).

Slice-1 scope: ordinary methods return the canonical envelope ``data`` values
(the same JSON the local service produces via ``to_jsonable`` / the seam
payload). PIT refusal responses are the deliberate exception: their document-waist
materialization refusal account is reconstructed into typed carriers so a
remote consumer cannot silently treat a degraded value as clean. (State
payloads carry the seam's named lossy materialization-integrity projection;
the complete account is conserved in Core alone.) The ergonomic
``open_local``/``connect`` SDK remains deferred to a later iteration.
"""

import hashlib
from dataclasses import dataclass
from collections.abc import Mapping
from typing import Any, Literal, cast, final

from lawvm.api.domain import (
    DETAIL_SUMMARY,
    BatchItem,
    CapabilitiesResult,
    DocumentNodeResult,
    DocumentResult,
    FlatDocumentResult,
    FlatDocumentRow,
    Readiness,
    ReleaseIdentity,
    check_compare_wire_invariant,
    check_state_payload_materialization_invariant,
    frozen_state_payload_snapshot,
    ResolveQuery,
    ResolveResult,
    ProvisionHistoryResult,
    ProvisionHistoryVersion,
    ProvisionTextResult,
    SnapshotInfo,
    StateQuery,
    StateResult,
    TimelineQuery,
    TimelineResult,
    VersionInfo,
    WorkSummary,
    WorkVersionsResult,
    QueryType,
    to_jsonable,
)
from lawvm.core.akn_projection import (
    AKN_CANONICAL_PROFILE,
    AKN_CANONICAL_PROFILE_URI,
    AKN_SOURCE_PROFILE,
    AKN_SOURCE_PROFILE_URI,
    AKN_NS,
    LAWVM_AKN_NS,
    AknDiagnosticMode,
    AknProjectionDiagnostic,
    AknProjectionResult,
)
from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.core.ir import LegalAddress
from lawvm.core.semantic_types import FacetKind
from lawvm.core.temporary_expiry_presence import (
    TEMPORARY_EXPIRY_PRESENCE_RULE_ID,
    TEMPORARY_EXPIRY_PRESENCE_SCHEMA,
    TemporaryExpiryPresenceAccount,
    TemporaryExpiryPresenceDisposition,
    TemporaryExpiryPresenceResidual,
    TemporaryExpiryPresenceResidualCode,
    TemporaryExpiryPresenceRow,
    _recomputed_account_root,
)
from lawvm.core.timeline_results import (
    MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
    MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
    TombstoneRecord,
)
from lawvm.core.timeline_selection import validate_selection_query

def _path_statute_id(statute_id: str) -> str:
    """Map a canonical ``num/year`` statute id to the URL-path dash form ``num-year``."""
    from lawvm.finland.statute_id import canonical_statute_id

    return canonical_statute_id(statute_id).replace("/", "-")


def _payload_mapping(value: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else {}


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _str_value(value: object, fallback: str = "") -> str:
    return value if isinstance(value, str) else fallback


def _str_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _wire_required_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"materialization account field {field_name!r} must be a non-empty string")
    return value


def _wire_required_string(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"materialization account field {field_name!r} must be a string")
    return value


def _wire_field(mapping: Mapping[str, object], key: str, field_name: str) -> object:
    if key not in mapping:
        raise ValueError(f"materialization account field {field_name!r} is missing")
    return mapping[key]


def _wire_mapping(value: object, field_name: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"materialization account field {field_name!r} must be an object")
    return cast(Mapping[str, object], value)


def _wire_closed_mapping(
    value: object,
    field_name: str,
    allowed_keys: frozenset[str],
) -> Mapping[str, object]:
    mapping = _wire_mapping(value, field_name)
    unexpected = tuple(key for key in mapping if key not in allowed_keys)
    if unexpected:
        raise ValueError(
            f"{field_name} contains unsupported fields: {unexpected!r}"
        )
    return mapping


def _wire_optional_text(value: object, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"materialization account field {field_name!r} must be a string or null")
    return value


def _wire_optional_query_type(value: object, field_name: str) -> QueryType | None:
    text = _wire_optional_text(value, field_name)
    return None if text is None else _query_type(text)


def _wire_required_bool(value: object, field_name: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"materialization account field {field_name!r} must be boolean")
    return value


def _wire_required_int(value: object, field_name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"materialization account field {field_name!r} must be a non-negative integer")
    return value


def _wire_required_strings(value: object, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"materialization account field {field_name!r} must be a string sequence")
    result = tuple(item for item in value if isinstance(item, str) and item.strip())
    if len(result) != len(value):
        raise ValueError(f"materialization account field {field_name!r} contains a non-string value")
    return result


def _wire_required_dimensions(value: object, field_name: str) -> tuple[str, ...]:
    dimensions = _wire_required_strings(value, field_name)
    if len(set(dimensions)) != len(dimensions):
        raise ValueError(f"{field_name} must not contain duplicate dimensions")
    return dimensions


def _wire_materialization_status(value: object) -> str:
    status = _wire_required_text(value, "materialization_status")
    if status not in {"materialized", "degraded_missing_scope", "degraded_timeline_issues"}:
        raise ValueError(f"materialization account has unsupported status {status!r}")
    return status


def _wire_sequence(value: object, field_name: str) -> tuple[object, ...]:
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"materialization account field {field_name!r} must be a sequence")
    return tuple(value)


def _wire_optional_int(value: object, field_name: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise ValueError(
            f"materialization account field {field_name!r} must be a non-negative integer or null"
        )
    return value


def _query_type(value: object) -> QueryType:
    if value in {"governing", "in_force"}:
        return cast(QueryType, value)
    raise ValueError(f"remote response had an invalid query_type: {value!r}")


def _document_result(data: object, *, work_id: str, jurisdiction: str, language: str) -> DocumentResult:
    value = _payload_mapping(data)
    tree = _payload_mapping(value.get("tree"))
    return DocumentResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        title=_str_value(value.get("title")),
        node_kinds=_str_tuple(value.get("node_kinds")),
        tree=tree,
        source=str(value.get("source") or "official_source"),
        best_effort=bool(value.get("best_effort", True)),
        as_of=_str_or_none(value.get("as_of")),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
        available=bool(value.get("available", True)),
    )


def _flat_document_result(data: object, *, work_id: str, jurisdiction: str, language: str) -> FlatDocumentResult:
    value = _payload_mapping(data)
    rows: list[FlatDocumentRow] = []
    raw_body = value.get("body")
    if isinstance(raw_body, list):
        for raw_row in raw_body:
            row = _payload_mapping(raw_row)
            rows.append(
                FlatDocumentRow(
                    address=_str_value(row.get("address")),
                    kind=_str_value(row.get("kind")),
                    label=_str_value(row.get("label")),
                    num=_str_value(row.get("num")),
                    heading=_str_value(row.get("heading")),
                    eId=_str_or_none(row.get("eId")),
                    content=_str_value(row.get("content")),
                )
            )
    return FlatDocumentResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        title=_str_value(value.get("title")),
        body=tuple(rows),
        as_of=_str_or_none(value.get("as_of")),
        source=_str_value(value.get("source"), "official_source"),
        best_effort=bool(value.get("best_effort", True)),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
        available=bool(value.get("available", True)),
    )


def _document_node_result(data: object, *, work_id: str, jurisdiction: str, language: str, address: str) -> DocumentNodeResult:
    value = _payload_mapping(data)
    node_value = value.get("node")
    return DocumentNodeResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        address=_str_value(value.get("address"), address),
        found=bool(value.get("found")),
        node=_payload_mapping(node_value) if isinstance(node_value, Mapping) else None,
        source=_str_value(value.get("source"), "official_source"),
        as_of=_str_or_none(value.get("as_of")),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
        available=bool(value.get("available", True)),
    )


def _provision_text_result(data: object, *, work_id: str, jurisdiction: str, language: str, address: str) -> ProvisionTextResult:
    value = _payload_mapping(data)
    return ProvisionTextResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        address=_str_value(value.get("address"), address),
        available=bool(value.get("available")),
        text=_str_value(value.get("text")),
        source=_str_value(value.get("source"), "official_source"),
        as_of=_str_or_none(value.get("as_of")),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
    )


def _provision_history_result(data: object, *, work_id: str, jurisdiction: str, language: str, address: str) -> ProvisionHistoryResult:
    value = _payload_mapping(data)
    versions: list[ProvisionHistoryVersion] = []
    raw_versions = value.get("versions")
    if isinstance(raw_versions, list):
        for raw_version in raw_versions:
            version = _payload_mapping(raw_version)
            versions.append(
                ProvisionHistoryVersion(
                    effective=_str_value(version.get("effective")),
                    expires=_str_or_none(version.get("expires")),
                    content=_str_value(version.get("content")),
                    content_available=bool(version.get("content_available")),
                    content_hash=_str_or_none(version.get("content_hash")),
                    action=_str_or_none(version.get("action")),
                    source_id=_str_or_none(version.get("source_id")),
                    source_title=_str_or_none(version.get("source_title")),
                    published_on=_str_or_none(version.get("published_on")),
                    source_ref=_str_or_none(version.get("source_ref")),
                    transition_id=_str_or_none(version.get("transition_id")),
                )
            )
    return ProvisionHistoryResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        address=_str_value(value.get("address"), address),
        available=bool(value.get("available")),
        versions=tuple(versions),
        note=_str_value(value.get("note")),
        resolved_address=_str_or_none(value.get("resolved_address")),
    )


def _work_versions_result(data: object, *, work_id: str, jurisdiction: str) -> WorkVersionsResult:
    value = _payload_mapping(data)
    versions: list[VersionInfo] = []
    raw_versions = value.get("versions")
    if isinstance(raw_versions, list):
        for raw_version in raw_versions:
            version = _payload_mapping(raw_version)
            versions.append(
                VersionInfo(
                    effective=_str_value(version.get("effective")),
                    kind=_str_value(version.get("kind")),
                    source_id=_str_or_none(version.get("source_id")),
                    title=_str_or_none(version.get("title")),
                    published_on=_str_or_none(version.get("published_on")),
                    source_ref=_str_or_none(version.get("source_ref")),
                )
            )
    snapshots: list[SnapshotInfo] = []
    raw_snapshots = value.get("snapshots")
    if isinstance(raw_snapshots, list):
        for raw_snapshot in raw_snapshots:
            snapshot = _payload_mapping(raw_snapshot)
            snapshots.append(
                SnapshotInfo(
                    id=_str_value(snapshot.get("id")),
                    language=_str_value(snapshot.get("language")),
                    date=_str_or_none(snapshot.get("date")),
                )
            )
    return WorkVersionsResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        title=_str_value(value.get("title")),
        enactment_date=_str_or_none(value.get("enactment_date")),
        published=_str_or_none(value.get("published")),
        commencement=_str_or_none(value.get("commencement")),
        languages=_str_tuple(value.get("languages")),
        versions=tuple(versions),
        snapshots=tuple(snapshots),
        best_effort=bool(value.get("best_effort", True)),
    )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationAddressWire:
    """Wire projection of every identity-bearing address discriminator."""

    path: tuple[tuple[str, str], ...]
    special: str | None
    ordinals: tuple[tuple[int, int], ...]
    root: str | None
    text: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationIssueWire:
    """Typed remote projection of one timeline issue."""

    kind: str
    rule_id: str
    phase: str
    message: str
    address: MaterializationAddressWire | None
    source_statute: str
    witness_event_ids: tuple[str, ...]
    witness_source_statutes: tuple[str, ...]
    witness_execution_dates: tuple[str, ...]
    blocking: bool
    strict_disposition: str
    quirks_disposition: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationCoverageWire:
    as_of: str
    query_type: str
    territory: str | None
    selected_address_count: int
    ambiguous_address_count: int
    required_dimensions: tuple[str, ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationTombstoneWire:
    address: MaterializationAddressWire
    kind: str
    label: str
    source_statute: str
    effective: str
    enacted: str
    variant_kind: str
    op_id: str
    disposition: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationExpiryRowWire:
    row_id: str
    source_address: MaterializationAddressWire
    address: MaterializationAddressWire
    source_statute: str
    effective: str
    enacted: str
    expires: str
    content_hash: str
    version_discriminator: str
    disposition: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationExpiryResidualWire:
    code: str
    detail: str
    address: MaterializationAddressWire | None
    blocking: bool


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationExpiryAccountWire:
    schema: str
    rule_id: str
    work_id: str
    as_of: str
    expiry_horizon: str
    query_type: str
    territory: str | None
    rows: tuple[MaterializationExpiryRowWire, ...]
    residuals: tuple[MaterializationExpiryResidualWire, ...]
    account_root: str
    replay_authorized: bool


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationResidualWire:
    """Typed account residual, including blocking refusal evidence."""

    kind: str
    reason: str
    scope: str
    source_unit_id: str
    char_start: int | None
    char_end: int | None
    text: str
    blocking: bool


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class MaterializationWireAccount:
    """Typed view of the complete PIT account preserved by a remote error."""

    materialization_status: str
    statute_id: str
    as_of: str
    query_type: str | None
    territory: str | None
    required_dimensions: tuple[str, ...]
    ambiguous_addresses: tuple[MaterializationAddressWire, ...]
    issues: tuple[MaterializationIssueWire, ...]
    certificate: MaterializationCoverageWire | None
    tombstones: tuple[MaterializationTombstoneWire, ...]
    temporary_expiry_presence_account: MaterializationExpiryAccountWire | None
    residuals: tuple[MaterializationResidualWire, ...]

    @property
    def blocking_rule_ids(self) -> tuple[str, ...]:
        """Derive blockers from typed issues and residuals."""

        values: list[str] = []
        for issue in self.issues:
            if issue.blocking and issue.rule_id not in values:
                values.append(issue.rule_id)
        for residual in self.residuals:
            if residual.blocking and residual.reason not in values:
                values.append(residual.reason)
        return tuple(values)


def _wire_address(value: object) -> MaterializationAddressWire:
    value = _wire_closed_mapping(
        value,
        "address",
        frozenset({"path", "special", "ordinals", "root", "text"}),
    )
    raw_path = _wire_field(value, "path", "address.path")
    path_values = _wire_sequence(raw_path, "address.path")
    path: list[tuple[str, str]] = []
    for component in path_values:
        component = _wire_mapping(component, "address.path.component")
        kind = _wire_required_text(
            _wire_field(component, "kind", "address.path.kind"), "address.path.kind"
        )
        label = _wire_required_string(
            _wire_field(component, "label", "address.path.label"),
            "address.path.label",
        )
        path.append((kind, label))
    raw_ordinals = _wire_sequence(
        _wire_field(value, "ordinals", "address.ordinals"),
        "address.ordinals",
    )
    ordinals: list[tuple[int, int]] = []
    for ordinal in raw_ordinals:
        ordinal = _wire_mapping(ordinal, "address.ordinal")
        index = _wire_field(ordinal, "path_index", "address.ordinals.path_index")
        number = _wire_field(ordinal, "ordinal", "address.ordinals.ordinal")
        if type(index) is not int or type(number) is not int:
            raise ValueError("materialization account address ordinal needs integer fields")
        if not 0 <= index < len(path) or number < 1:
            raise ValueError("materialization account address ordinal is out of range")
        ordinals.append((index, number))
    special = _wire_optional_text(
        _wire_field(value, "special", "address.special"), "address.special"
    )
    root = _wire_optional_text(
        _wire_field(value, "root", "address.root"), "address.root"
    )
    if root is not None and not root.strip():
        raise ValueError("materialization account address.root must be non-empty")
    text = _wire_required_string(
        _wire_field(value, "text", "address.text"), "address.text"
    )
    try:
        special_kind = FacetKind(special) if special is not None else None
        legal_address = LegalAddress(
            path=tuple(path),
            special=special_kind,
            ordinals=tuple(ordinals),
            root=root,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(f"materialization account address violates Core identity: {exc}") from exc
    if text != str(legal_address):
        raise ValueError(
            "materialization account address.text does not match its typed identity"
        )
    return MaterializationAddressWire(
        path=tuple(path),
        special=special,
        ordinals=tuple(ordinals),
        root=root,
        text=text,
    )


def _wire_address_identity(
    address: MaterializationAddressWire,
) -> tuple[
    tuple[tuple[str, str], ...],
    str | None,
    tuple[tuple[int, int], ...],
    str | None,
]:
    return (address.path, address.special, address.ordinals, address.root)


def _wire_issue(value: object) -> MaterializationIssueWire:
    value = _wire_mapping(value, "issue")
    address_value = _wire_field(value, "address", "issue.address")
    address = _wire_address(address_value) if address_value is not None else None
    return MaterializationIssueWire(
        kind=_wire_required_text(_wire_field(value, "kind", "issue.kind"), "issue.kind"),
        rule_id=_wire_required_text(
            _wire_field(value, "rule_id", "issue.rule_id"), "issue.rule_id"
        ),
        phase=_wire_required_text(_wire_field(value, "phase", "issue.phase"), "issue.phase"),
        message=_wire_required_text(
            _wire_field(value, "message", "issue.message"), "issue.message"
        ),
        address=address,
        source_statute=_wire_required_string(
            _wire_field(value, "source_statute", "issue.source_statute"),
            "issue.source_statute",
        ),
        witness_event_ids=_wire_required_strings(
            _wire_field(value, "witness_event_ids", "issue.witness_event_ids"),
            "issue.witness_event_ids",
        ),
        witness_source_statutes=_wire_required_strings(
            _wire_field(value, "witness_source_statutes", "issue.witness_source_statutes"),
            "issue.witness_source_statutes",
        ),
        witness_execution_dates=_wire_required_strings(
            _wire_field(value, "witness_execution_dates", "issue.witness_execution_dates"),
            "issue.witness_execution_dates",
        ),
        blocking=_wire_required_bool(
            _wire_field(value, "blocking", "issue.blocking"), "issue.blocking"
        ),
        strict_disposition=_wire_required_text(
            _wire_field(value, "strict_disposition", "issue.strict_disposition"),
            "issue.strict_disposition",
        ),
        quirks_disposition=_wire_required_text(
            _wire_field(value, "quirks_disposition", "issue.quirks_disposition"),
            "issue.quirks_disposition",
        ),
    )


def _wire_residual(value: object) -> MaterializationResidualWire:
    value = _wire_mapping(value, "residual")
    return MaterializationResidualWire(
        kind=_wire_required_text(
            _wire_field(value, "kind", "residual.kind"), "residual.kind"
        ),
        reason=_wire_required_text(
            _wire_field(value, "reason", "residual.reason"), "residual.reason"
        ),
        scope=_wire_required_string(
            _wire_field(value, "scope", "residual.scope"), "residual.scope"
        ),
        source_unit_id=_wire_required_string(
            _wire_field(value, "source_unit_id", "residual.source_unit_id"),
            "residual.source_unit_id",
        ),
        char_start=_wire_optional_int(
            _wire_field(value, "char_start", "residual.char_start"),
            "residual.char_start",
        ),
        char_end=_wire_optional_int(
            _wire_field(value, "char_end", "residual.char_end"),
            "residual.char_end",
        ),
        text=_wire_required_string(
            _wire_field(value, "text", "residual.text"), "residual.text"
        ),
        blocking=_wire_required_bool(
            _wire_field(value, "blocking", "residual.blocking"),
            "residual.blocking",
        ),
    )


def _wire_coverage(value: object) -> MaterializationCoverageWire | None:
    if value is None:
        return None
    value = _wire_mapping(value, "certificate")
    as_of = _wire_required_text(
        _wire_field(value, "as_of", "certificate.as_of"), "certificate.as_of"
    )
    query_type = _query_type(
        _wire_required_text(
            _wire_field(value, "query_type", "certificate.query_type"),
            "certificate.query_type",
        )
    )
    try:
        validate_selection_query(as_of=as_of, query_type=query_type)
    except ValueError as exc:
        raise ValueError(f"certificate selector is invalid: {exc}") from exc
    return MaterializationCoverageWire(
        as_of=as_of,
        query_type=query_type,
        territory=_wire_optional_text(
            _wire_field(value, "territory", "certificate.territory"),
            "certificate.territory",
        ),
        selected_address_count=_wire_required_int(
            _wire_field(value, "selected_address_count", "certificate.selected_address_count"),
            "certificate.selected_address_count",
        ),
        ambiguous_address_count=_wire_required_int(
            _wire_field(value, "ambiguous_address_count", "certificate.ambiguous_address_count"),
            "certificate.ambiguous_address_count",
        ),
        required_dimensions=_wire_required_dimensions(
            _wire_field(value, "required_dimensions", "certificate.required_dimensions"),
            "certificate.required_dimensions",
        ),
    )


def _wire_tombstone(value: object) -> MaterializationTombstoneWire:
    value = _wire_mapping(value, "tombstone")
    address_wire = _wire_address(
        _wire_field(value, "address", "tombstone.address")
    )
    kind = _wire_required_text(
        _wire_field(value, "kind", "tombstone.kind"), "tombstone.kind"
    )
    label = _wire_required_string(
        _wire_field(value, "label", "tombstone.label"), "tombstone.label"
    )
    source_statute = _wire_required_text(
        _wire_field(value, "source_statute", "tombstone.source_statute"),
        "tombstone.source_statute",
    )
    effective = _wire_required_string(
        _wire_field(value, "effective", "tombstone.effective"), "tombstone.effective"
    )
    enacted = _wire_required_string(
        _wire_field(value, "enacted", "tombstone.enacted"), "tombstone.enacted"
    )
    variant_kind = _wire_required_text(
        _wire_field(value, "variant_kind", "tombstone.variant_kind"),
        "tombstone.variant_kind",
    )
    op_id = _wire_required_string(
        _wire_field(value, "op_id", "tombstone.op_id"), "tombstone.op_id"
    )
    disposition = _wire_required_text(
        _wire_field(value, "disposition", "tombstone.disposition"),
        "tombstone.disposition",
    )
    typed_variant_kind = cast(Literal["permanent", "temporary"], variant_kind)
    typed_disposition = cast(Literal["repeal", "temporary_expiry"], disposition)
    try:
        special = FacetKind(address_wire.special) if address_wire.special is not None else None
        legal_address = LegalAddress(
            path=address_wire.path,
            special=special,
            ordinals=address_wire.ordinals,
            root=address_wire.root,
        )
        TombstoneRecord(
            address=legal_address,
            kind=kind,
            label=label,
            source_statute=source_statute,
            effective=effective,
            enacted=enacted,
            variant_kind=typed_variant_kind,
            op_id=op_id,
            disposition=typed_disposition,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"materialization account tombstone violates Core identity: {exc}"
        ) from exc
    return MaterializationTombstoneWire(
        address=address_wire,
        kind=kind,
        label=label,
        source_statute=source_statute,
        effective=effective,
        enacted=enacted,
        variant_kind=typed_variant_kind,
        op_id=op_id,
        disposition=typed_disposition,
    )


def _wire_expiry_account(value: object) -> MaterializationExpiryAccountWire | None:
    if value is None:
        return None
    value = _wire_closed_mapping(
        value,
        "temporary_expiry_presence_account",
        frozenset(
            {
                "schema",
                "rule_id",
                "work_id",
                "as_of",
                "expiry_horizon",
                "query_type",
                "territory",
                "rows",
                "residuals",
                "account_root",
                "replay_authorized",
            }
        ),
    )
    schema = _wire_required_text(
        _wire_field(value, "schema", "expiry.schema"), "expiry.schema"
    )
    if schema != TEMPORARY_EXPIRY_PRESENCE_SCHEMA:
        raise ValueError(f"expiry.schema is unsupported: {schema!r}")
    rule_id = _wire_required_text(
        _wire_field(value, "rule_id", "expiry.rule_id"), "expiry.rule_id"
    )
    if rule_id != TEMPORARY_EXPIRY_PRESENCE_RULE_ID:
        raise ValueError(f"expiry.rule_id is unsupported: {rule_id!r}")
    work_id = _wire_required_text(
        _wire_field(value, "work_id", "expiry.work_id"), "expiry.work_id"
    )
    as_of = _wire_required_text(
        _wire_field(value, "as_of", "expiry.as_of"), "expiry.as_of"
    )
    expiry_horizon = _wire_required_text(
        _wire_field(value, "expiry_horizon", "expiry.expiry_horizon"),
        "expiry.expiry_horizon",
    )
    query_type = _query_type(
        _wire_required_text(
            _wire_field(value, "query_type", "expiry.query_type"),
            "expiry.query_type",
        )
    )
    territory = _wire_optional_text(
        _wire_field(value, "territory", "expiry.territory"),
        "expiry.territory",
    )
    account_root = _wire_required_text(
        _wire_field(value, "account_root", "expiry.account_root"),
        "expiry.account_root",
    )
    replay_authorized = _wire_required_bool(
        _wire_field(value, "replay_authorized", "expiry.replay_authorized"),
        "expiry.replay_authorized",
    )
    if replay_authorized:
        raise ValueError("expiry.replay_authorized must be false")
    rows: list[MaterializationExpiryRowWire] = []
    core_rows: list[TemporaryExpiryPresenceRow] = []
    for raw_row in _wire_sequence(
        _wire_field(value, "rows", "expiry.rows"), "expiry.rows"
    ):
        raw_row = _wire_closed_mapping(
            raw_row,
            "expiry.row",
            frozenset(
                {
                    "row_id",
                    "source_address",
                    "address",
                    "source_statute",
                    "effective",
                    "enacted",
                    "expires",
                    "content_hash",
                    "version_discriminator",
                    "disposition",
                }
            ),
        )
        row_id = _wire_required_text(
            _wire_field(raw_row, "row_id", "expiry.row.row_id"),
            "expiry.row.row_id",
        )
        source_address = _wire_address(
            _wire_field(raw_row, "source_address", "expiry.row.source_address")
        )
        address = _wire_address(
            _wire_field(raw_row, "address", "expiry.row.address")
        )
        source_statute = _wire_required_text(
            _wire_field(raw_row, "source_statute", "expiry.row.source_statute"),
            "expiry.row.source_statute",
        )
        effective = _wire_required_text(
            _wire_field(raw_row, "effective", "expiry.row.effective"),
            "expiry.row.effective",
        )
        enacted = _wire_required_string(
            _wire_field(raw_row, "enacted", "expiry.row.enacted"),
            "expiry.row.enacted",
        )
        expires = _wire_required_text(
            _wire_field(raw_row, "expires", "expiry.row.expires"),
            "expiry.row.expires",
        )
        content_hash = _wire_required_text(
            _wire_field(raw_row, "content_hash", "expiry.row.content_hash"),
            "expiry.row.content_hash",
        )
        version_discriminator = _wire_required_text(
            _wire_field(
                raw_row,
                "version_discriminator",
                "expiry.row.version_discriminator",
            ),
            "expiry.row.version_discriminator",
        )
        disposition = _wire_required_text(
            _wire_field(raw_row, "disposition", "expiry.row.disposition"),
            "expiry.row.disposition",
        )
        try:
            core_row = TemporaryExpiryPresenceRow(
                source_address=LegalAddress(
                    path=source_address.path,
                    special=(
                        FacetKind(source_address.special)
                        if source_address.special is not None
                        else None
                    ),
                    ordinals=source_address.ordinals,
                    root=source_address.root,
                ),
                address=LegalAddress(
                    path=address.path,
                    special=(
                        FacetKind(address.special)
                        if address.special is not None
                        else None
                    ),
                    ordinals=address.ordinals,
                    root=address.root,
                ),
                source_statute=source_statute,
                effective=effective,
                enacted=enacted,
                expires=expires,
                content_hash=content_hash,
                disposition=TemporaryExpiryPresenceDisposition(disposition),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"expiry.row violates Core invariants: {exc}") from exc
        if core_row.row_id != row_id:
            raise ValueError("expiry.row.row_id does not match the typed row")
        if core_row.version_discriminator() != version_discriminator:
            raise ValueError(
                "expiry.row.version_discriminator does not match the typed row"
            )
        core_rows.append(core_row)
        rows.append(
            MaterializationExpiryRowWire(
                row_id=row_id,
                source_address=source_address,
                address=address,
                source_statute=source_statute,
                effective=effective,
                enacted=enacted,
                expires=expires,
                content_hash=content_hash,
                version_discriminator=version_discriminator,
                disposition=disposition,
            )
        )
    residuals: list[MaterializationExpiryResidualWire] = []
    core_residuals: list[TemporaryExpiryPresenceResidual] = []
    for raw_residual in _wire_sequence(
        _wire_field(value, "residuals", "expiry.residuals"), "expiry.residuals"
    ):
        raw_residual = _wire_closed_mapping(
            raw_residual,
            "expiry.residual",
            frozenset({"code", "detail", "address", "blocking"}),
        )
        raw_address = _wire_field(raw_residual, "address", "expiry.residual.address")
        code = _wire_required_text(
            _wire_field(raw_residual, "code", "expiry.residual.code"),
            "expiry.residual.code",
        )
        detail = _wire_required_text(
            _wire_field(raw_residual, "detail", "expiry.residual.detail"),
            "expiry.residual.detail",
        )
        address = _wire_address(raw_address) if raw_address is not None else None
        blocking = _wire_required_bool(
            _wire_field(raw_residual, "blocking", "expiry.residual.blocking"),
            "expiry.residual.blocking",
        )
        try:
            core_residuals.append(
                TemporaryExpiryPresenceResidual(
                    code=TemporaryExpiryPresenceResidualCode(code),
                    detail=detail,
                    address=(
                        LegalAddress(
                            path=address.path,
                            special=(
                                FacetKind(address.special)
                                if address.special is not None
                                else None
                            ),
                            ordinals=address.ordinals,
                            root=address.root,
                        )
                        if address is not None
                        else None
                    ),
                    blocking=blocking,
                )
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"expiry.residual violates Core invariants: {exc}") from exc
        residuals.append(
            MaterializationExpiryResidualWire(
                code=code,
                detail=detail,
                address=address,
                blocking=blocking,
            )
        )
    try:
        core_account = TemporaryExpiryPresenceAccount(
            work_id=work_id,
            as_of=as_of,
            expiry_horizon=expiry_horizon,
            query_type=query_type,
            territory=territory,
            account_root=account_root,
            rows=tuple(core_rows),
            residuals=tuple(core_residuals),
            schema=schema,
            replay_authorized=replay_authorized,
        )
        if _recomputed_account_root(core_account) != account_root:
            raise ValueError("expiry.account_root does not match the typed account")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"expiry account violates Core invariants: {exc}") from exc
    return MaterializationExpiryAccountWire(
        schema=schema,
        rule_id=rule_id,
        work_id=work_id,
        as_of=as_of,
        expiry_horizon=expiry_horizon,
        query_type=query_type,
        territory=territory,
        rows=tuple(rows),
        residuals=tuple(residuals),
        account_root=account_root,
        replay_authorized=replay_authorized,
    )


def _wire_materialization_account(value: object) -> MaterializationWireAccount:
    """Parse and validate the nested PIT account before outer reconciliation."""

    value = _wire_mapping(value, "materialization")
    ambiguous = tuple(
        _wire_address(item)
        for item in _wire_sequence(
            _wire_field(value, "ambiguous_addresses", "ambiguous_addresses"),
            "ambiguous_addresses",
        )
    )
    if len({_wire_address_identity(address) for address in ambiguous}) != len(ambiguous):
        raise ValueError(
            "materialization account ambiguous_addresses must have unique addresses"
        )
    issues = tuple(
        _wire_issue(item)
        for item in _wire_sequence(
            _wire_field(value, "issues", "issues"), "issues"
        )
    )
    tombstones = tuple(
        _wire_tombstone(item)
        for item in _wire_sequence(
            _wire_field(value, "tombstones", "tombstones"), "tombstones"
        )
    )
    if (
        len({_wire_address_identity(tombstone.address) for tombstone in tombstones})
        != len(tombstones)
    ):
        raise ValueError(
            "materialization account tombstones must have unique addresses"
        )
    residuals = tuple(
        _wire_residual(item)
        for item in _wire_sequence(
            _wire_field(value, "residuals", "residuals"), "residuals"
        )
    )
    for residual in residuals:
        if residual.kind != "unowned_violation":
            raise ValueError(
                "materialization account residual.kind must be unowned_violation"
            )
        if residual.reason not in {
            MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON,
            MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON,
        }:
            raise ValueError(
                f"unsupported materialization account residual reason {residual.reason!r}"
            )
        if not residual.blocking:
            raise ValueError(
                "materialization account residuals at a refusal boundary must block"
            )
        if (
            residual.char_start is not None
            and residual.char_end is not None
            and residual.char_end < residual.char_start
        ):
            raise ValueError("materialization account residual char range is inverted")
    account = MaterializationWireAccount(
        materialization_status=_wire_materialization_status(
            _wire_field(value, "materialization_status", "materialization_status")
        ),
        statute_id=_wire_required_text(
            _wire_field(value, "statute_id", "statute_id"), "statute_id"
        ),
        as_of=_wire_required_text(
            _wire_field(value, "as_of", "as_of"), "as_of"
        ),
        query_type=_wire_optional_query_type(
            _wire_field(value, "query_type", "query_type"), "query_type"
        ),
        territory=_wire_optional_text(
            _wire_field(value, "territory", "territory"), "territory"
        ),
        required_dimensions=_wire_required_dimensions(
            _wire_field(value, "required_dimensions", "required_dimensions"),
            "required_dimensions",
        ),
        ambiguous_addresses=ambiguous,
        issues=issues,
        certificate=_wire_coverage(
            _wire_field(value, "certificate", "certificate")
        ),
        tombstones=tombstones,
        temporary_expiry_presence_account=_wire_expiry_account(
            _wire_field(
                value,
                "temporary_expiry_presence_account",
                "temporary_expiry_presence_account",
            )
        ),
        residuals=residuals,
    )
    if account.query_type is None:
        raise ValueError("materialization account query_type is required")
    try:
        validate_selection_query(
            as_of=account.as_of,
            query_type=account.query_type,
        )
    except ValueError as exc:
        raise ValueError(f"materialization account selector is invalid: {exc}") from exc
    _validate_materialization_account_shape(account)
    return account


def _validate_materialization_account_shape(
    account: MaterializationWireAccount,
) -> None:
    """Reject an internally inconsistent nested materialization account."""

    certificate = account.certificate
    if certificate is not None:
        if certificate.ambiguous_address_count != len(account.ambiguous_addresses):
            raise ValueError(
                "materialization account certificate ambiguous address count disagrees"
            )
        if certificate.required_dimensions != account.required_dimensions:
            raise ValueError(
                "materialization account certificate required dimensions disagree"
            )
        if certificate.as_of != account.as_of:
            raise ValueError(
                "materialization account certificate as_of disagrees"
            )
        if account.query_type != certificate.query_type:
            raise ValueError(
                "materialization account certificate query_type disagrees"
            )
        if account.territory != certificate.territory:
            raise ValueError(
                "materialization account certificate territory disagrees"
            )
    expiry = account.temporary_expiry_presence_account
    if expiry is not None:
        if expiry.as_of != account.as_of:
            raise ValueError("temporary-expiry account as_of disagrees")
        if expiry.query_type != account.query_type:
            raise ValueError("temporary-expiry account query_type disagrees")
        if expiry.territory != account.territory:
            raise ValueError("temporary-expiry account territory disagrees")
    reasons = {residual.reason for residual in account.residuals}
    if account.materialization_status == "degraded_missing_scope":
        if not account.required_dimensions and not account.ambiguous_addresses:
            raise ValueError(
                "degraded_missing_scope account must name required dimensions"
            )
        if MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON not in reasons:
            raise ValueError(
                "degraded_missing_scope account must carry its blocking residual"
            )
    elif MATERIALIZATION_MISSING_SCOPE_RESIDUAL_REASON in reasons:
        raise ValueError(
            "missing-scope residual cannot accompany another materialization status"
        )
    if account.certificate is None:
        if MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON not in reasons:
            raise ValueError(
                "account without a certificate must carry its blocking residual"
            )
    elif MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON in reasons:
        raise ValueError(
            "coverage-certificate residual cannot accompany a certificate"
        )
    if account.materialization_status == "degraded_timeline_issues":
        if not account.blocking_rule_ids:
            raise ValueError("degraded_timeline_issues account must carry a blocker")
        if not any(issue.blocking for issue in account.issues):
            raise ValueError(
                "degraded_timeline_issues account must carry a blocking issue"
            )
    if account.materialization_status == "materialized" and any(
        reason != MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON
        for reason in account.blocking_rule_ids
    ):
        raise ValueError("materialized account carries an unsupported blocker")


class RemoteServiceError(RuntimeError):
    """A transport/HTTP error from the remote LawVM service."""

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        *,
        payload: Mapping[str, object] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.payload = payload
        super().__init__(f"HTTP {status_code} {code}: {detail}")


class MaterializationRemoteError(RemoteServiceError):
    """Remote PIT refusal retaining its complete materialization account."""

    materialization: MaterializationWireAccount

    def __init__(
        self,
        status_code: int,
        code: str,
        detail: str,
        *,
        payload: Mapping[str, object],
    ) -> None:
        super().__init__(status_code, code, detail, payload=payload)
        self.materialization = _wire_materialization_account(
            _wire_field(payload, "materialization", "materialization")
        )
        outer_status = _wire_materialization_status(
            _wire_field(payload, "materialization_status", "materialization_status")
        )
        outer_statute_id = _wire_required_text(
            _wire_field(payload, "statute_id", "statute_id"), "statute_id"
        )
        outer_as_of = _wire_required_text(
            _wire_field(payload, "as_of", "as_of"), "as_of"
        )
        outer_query_type = _wire_optional_text(
            _wire_field(payload, "query_type", "query_type"), "query_type"
        )
        outer_territory = _wire_optional_text(
            _wire_field(payload, "territory", "territory"), "territory"
        )
        outer_dimensions = _wire_required_dimensions(
            _wire_field(payload, "required_dimensions", "required_dimensions"),
            "required_dimensions",
        )
        outer_ambiguous = tuple(
            _wire_address(item)
            for item in _wire_sequence(
                _wire_field(payload, "ambiguous_addresses", "ambiguous_addresses"),
                "ambiguous_addresses",
            )
        )
        outer_issues = tuple(
            _wire_issue(item)
            for item in _wire_sequence(
                _wire_field(payload, "issues", "issues"), "issues"
            )
        )
        outer_residuals = tuple(
            _wire_residual(item)
            for item in _wire_sequence(
                _wire_field(payload, "residuals", "residuals"), "residuals"
            )
        )
        outer_blockers = _wire_required_strings(
            _wire_field(payload, "blocking_rule_ids", "blocking_rule_ids"),
            "blocking_rule_ids",
        )
        nested = self.materialization
        if outer_status != nested.materialization_status:
            raise ValueError("outer and nested materialization statuses disagree")
        if outer_statute_id != nested.statute_id:
            raise ValueError("outer and nested materialization statute ids disagree")
        if outer_as_of != nested.as_of:
            raise ValueError("outer and nested materialization as_of values disagree")
        if outer_query_type != nested.query_type:
            raise ValueError("outer and nested materialization query types disagree")
        if outer_territory != nested.territory:
            raise ValueError("outer and nested materialization territories disagree")
        if outer_dimensions != nested.required_dimensions:
            raise ValueError("outer and nested materialization dimensions disagree")
        if outer_ambiguous != nested.ambiguous_addresses:
            raise ValueError("outer and nested ambiguous addresses disagree")
        if outer_issues != nested.issues:
            raise ValueError("outer and nested materialization issues disagree")
        if outer_residuals != nested.residuals:
            raise ValueError("outer and nested materialization residuals disagree")
        if outer_blockers != nested.blocking_rule_ids:
            raise ValueError("outer blocking_rule_ids disagree with typed account")
        if code == "LAWVM_MATERIALIZATION_SCOPE_REQUIRED":
            if status_code != 422 or nested.materialization_status != "degraded_missing_scope":
                raise ValueError("scope refusal must be HTTP 422 degraded_missing_scope")
        elif code == "LAWVM_MATERIALIZATION_UNAVAILABLE":
            if status_code != 503:
                raise ValueError("materialization unavailable must be HTTP 503")
            missing_certificate = (
                nested.materialization_status == "materialized"
                and nested.certificate is None
                and MATERIALIZATION_MISSING_COVERAGE_RESIDUAL_REASON
                in nested.blocking_rule_ids
            )
            if (
                nested.materialization_status != "degraded_timeline_issues"
                and not missing_certificate
            ):
                raise ValueError(
                    "HTTP 503 materialization refusal has an unsupported status"
                )
        else:
            raise ValueError(f"unsupported materialization refusal code {code!r}")

    @property
    def materialization_status(self) -> str:
        return self.materialization.materialization_status

    @property
    def required_dimensions(self) -> tuple[str, ...]:
        return self.materialization.required_dimensions

    @property
    def blocking_rule_ids(self) -> tuple[str, ...]:
        return self.materialization.blocking_rule_ids

    @property
    def account(self) -> MaterializationWireAccount:
        return self.materialization


def _remote_error(
    status_code: int,
    code: str,
    detail: str,
    payload: Mapping[str, object] | None,
) -> RemoteServiceError:
    if payload is not None and code in {
        "LAWVM_MATERIALIZATION_SCOPE_REQUIRED",
        "LAWVM_MATERIALIZATION_UNAVAILABLE",
    }:
        try:
            return MaterializationRemoteError(
                status_code,
                code,
                detail,
                payload=payload,
            )
        except (TypeError, ValueError) as exc:
            return RemoteServiceError(
                status_code,
                "LAWVM_MATERIALIZATION_ACCOUNT_INVALID",
                str(exc),
                payload=payload,
            )
    return RemoteServiceError(status_code, code, detail, payload=payload)


@dataclass(frozen=True, slots=True)
class ProjectedDetail:
    """A lossy HTTP detail projection.

    ``data`` is the body the server actually returned. Omitted legal fields are
    absent here; they are not reconstructed as null or empty text on a full
    domain object.
    """

    kind: str
    provided: str
    data: Mapping[str, Any]
    note: str = ""


def _optional_wire_str(value: object, key: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    raise RemoteServiceError(200, "LAWVM_DETAIL_OMITTED", f"timeline {key} was not text or null")


def _envelope_detail(payload: Mapping[str, Any]) -> tuple[str, str]:
    detail = payload.get("detail")
    if not isinstance(detail, Mapping):
        return "standard", ""
    provided = detail.get("provided")
    note = detail.get("note") or ""
    return (str(provided) if isinstance(provided, str) else "standard", str(note))


def _release_from_envelope(payload: Mapping[str, Any]) -> ReleaseIdentity:
    raw = payload.get("release")
    if not isinstance(raw, Mapping):
        raise RemoteServiceError(200, "LAWVM_BAD_ENVELOPE", "response missing release")
    release_id = raw.get("release_id")
    if not isinstance(release_id, str) or not release_id:
        raise RemoteServiceError(200, "LAWVM_BAD_ENVELOPE", "response release has no release_id")
    return ReleaseIdentity(
        release_id=release_id,
        engine=str(raw.get("engine") or ""),
        engine_version=str(raw.get("engine_version") or ""),
        data_snapshot=str(raw.get("data_snapshot") or ""),
        immutable=bool(raw.get("immutable")),
        note=str(raw.get("note") or ""),
    )


def _explicit_calendar_as_of(as_of: str | None, query_type: str) -> str | None:
    """Keep an explicit date on the request.

    ``None`` is the source-document call. An empty string is a date the
    caller set, so it must fail the calendar check instead of being omitted.
    """

    if as_of is None:
        return None
    validate_selection_query(as_of=as_of, query_type=query_type)
    return as_of


class RemoteService:
    """LawVMService over HTTP (same wire data as LocalService)."""

    def __init__(self, base_url: str, *, timeout: float = 300.0, transport: Any = None) -> None:
        import httpx

        self._base_url = base_url.rstrip("/")
        self._http = httpx.Client(base_url=self._base_url, timeout=timeout, transport=transport)

    def _get(self, path: str, **kwargs: Any) -> dict[str, Any]:
        return self._request(self._http.get, path, **kwargs)

    def _post(self, path: str, body: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        return self._request(self._http.post, path, json=body, **kwargs)

    def _request(self, method: Any, path: str, **kwargs: Any) -> dict[str, Any]:
        response = method(path, **kwargs)
        try:
            payload = response.json()
        except ValueError as exc:
            raise RemoteServiceError(response.status_code, "LAWVM_NON_JSON", "response was not JSON") from exc
        if response.status_code >= 400:
            code = str(payload.get("code") or "LAWVM_ERROR") if isinstance(payload, dict) else "LAWVM_ERROR"
            detail = str(payload.get("detail") or "") if isinstance(payload, dict) else ""
            raise _remote_error(
                response.status_code,
                code,
                detail,
                payload if isinstance(payload, Mapping) else None,
            )
        if not isinstance(payload, dict) or "data" not in payload:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_ENVELOPE", "missing envelope data")
        return payload

    def healthz(self) -> Readiness:
        response = self._http.get("/healthz")
        if response.status_code >= 400:
            raise RemoteServiceError(
                response.status_code,
                "LAWVM_HEALTHZ",
                response.text[:400],
            )
        text = response.text.strip()
        return Readiness(ok=text == "ok", checks=(("healthz", text or "empty"),))

    def readyz(self) -> Readiness:
        response = self._http.get("/readyz")
        try:
            payload = response.json()
        except ValueError as exc:
            raise RemoteServiceError(
                response.status_code, "LAWVM_NON_JSON", "readyz response was not JSON"
            ) from exc
        if not isinstance(payload, dict) or "ok" not in payload or "checks" not in payload:
            raise RemoteServiceError(
                response.status_code,
                "LAWVM_BAD_ENVELOPE",
                "readyz body must be {ok, checks} with no envelope data",
            )
        raw_checks = payload.get("checks")
        if not isinstance(raw_checks, list):
            raise RemoteServiceError(
                response.status_code, "LAWVM_BAD_ENVELOPE", "readyz checks must be a list"
            )
        checks: list[tuple[str, str]] = []
        for item in raw_checks:
            if not isinstance(item, dict) or "name" not in item or "status" not in item:
                raise RemoteServiceError(
                    response.status_code,
                    "LAWVM_BAD_ENVELOPE",
                    "readyz check must carry name and status",
                )
            checks.append((str(item["name"]), str(item["status"])))
        if response.status_code not in (200, 503):
            raise RemoteServiceError(
                response.status_code,
                "LAWVM_READYZ",
                "unexpected readyz status",
            )
        return Readiness(ok=bool(payload.get("ok")) and response.status_code == 200, checks=tuple(checks))

    def capabilities(self) -> CapabilitiesResult:
        payload = self._get("/v1/capabilities")
        data = payload["data"]
        return CapabilitiesResult(
            api_version=str(data.get("api_version") or "v1"),
            jurisdictions=tuple(str(x) for x in data.get("jurisdictions") or ()),
            languages=tuple(str(x) for x in data.get("languages") or ()),
            selection_profiles=tuple(str(x) for x in data.get("selection_profiles") or ()),
            operations=tuple((str(o), str(m)) for o, m in data.get("operations") or ()),
        )

    def current_release(self) -> ReleaseIdentity:
        payload = self._get("/v1/releases/current")
        data = payload["data"]
        return ReleaseIdentity(
            release_id=str(data.get("release_id") or ""),
            engine=str(data.get("engine") or ""),
            engine_version=str(data.get("engine_version") or ""),
            data_snapshot=str(data.get("data_snapshot") or ""),
            immutable=bool(data.get("immutable")),
            note=str(data.get("note") or ""),
        )

    def resolve(self, query: ResolveQuery) -> ResolveResult:
        payload = self._post("/v1/resolve", {"reference": query.reference, "jurisdiction": query.jurisdiction, "work": query.work})
        data = payload["data"]
        from lawvm.api.domain import ResolvedRef

        outcome_data = data.get("outcome")
        if not isinstance(outcome_data, dict):
            outcome_data = {}
        outcome = ResolvedRef(
            kind=str(outcome_data.get("kind") or ""),
            status=str(outcome_data.get("status") or ""),
            canonical_id=outcome_data.get("canonical_id"),
            engine_id=outcome_data.get("engine_id"),
            address=outcome_data.get("address"),
            display=str(outcome_data.get("display") or ""),
            note=str(outcome_data.get("note") or ""),
        )
        return ResolveResult(
            reference=str(data.get("reference") or query.reference),
            jurisdiction=str(data.get("jurisdiction") or query.jurisdiction),
            outcome=outcome,
        )

    def state(self, query: StateQuery) -> StateResult | ProjectedDetail:
        payload = self._post(
            "/v1/state/query",
            {
                "statute_id": query.statute_id,
                "provision": query.provision,
                "as_of": query.as_of,
                "jurisdiction": query.jurisdiction,
                "query_type": query.query_type,
                "territory": query.territory,
                "include_ir": query.include_ir,
                "detail": query.detail,
            },
        )
        provided, note = _envelope_detail(payload)
        data = payload["data"]
        if provided == DETAIL_SUMMARY:
            if not isinstance(data, Mapping):
                raise RemoteServiceError(200, "LAWVM_BAD_ENVELOPE", "state summary data must be an object")
            return ProjectedDetail(kind="state", provided=provided, data=data, note=note)
        # A full state body may carry the release on the envelope. Callers
        # that already resolved ``current_release`` (and tests that stub it)
        # keep that identity when the envelope omits the object.
        raw_release = payload.get("release")
        release = (
            _release_from_envelope(payload)
            if isinstance(raw_release, Mapping)
            else self.current_release()
        )
        return StateResult(query=query, release=release, payload=data)

    def timeline(self, query: TimelineQuery) -> TimelineResult | ProjectedDetail:
        body = to_jsonable(query)
        if not isinstance(body, dict):
            raise AssertionError("invariant violated: isinstance(body, dict)")
        payload = self._post("/v1/timeline/query", body)
        provided, note = _envelope_detail(payload)
        data = payload["data"]
        if not isinstance(data, Mapping):
            raise RemoteServiceError(200, "LAWVM_BAD_ENVELOPE", "timeline data must be an object")
        if provided != "standard":
            # summary omits fields; audit_unavailable keeps the standard body
            # and the note. Reconstructing TimelineResult would drop the note.
            return ProjectedDetail(kind="timeline", provided=provided, data=data, note=note)
        from lawvm.api.domain import TimelineVersion

        raw_versions = data.get("versions")
        if not isinstance(raw_versions, list):
            raise RemoteServiceError(200, "LAWVM_DETAIL_OMITTED", "timeline versions were omitted")
        versions: list[TimelineVersion] = []
        for raw in raw_versions:
            if not isinstance(raw, Mapping):
                raise RemoteServiceError(200, "LAWVM_BAD_ENVELOPE", "timeline version must be an object")
            for key in (
                "effective",
                "expires",
                "content_hash",
                "content_state",
                "action",
                "source_id",
                "source_ref",
                "transition_id",
            ):
                if key not in raw:
                    raise RemoteServiceError(
                        200,
                        "LAWVM_DETAIL_OMITTED",
                        f"timeline version omitted {key}; refusing to default it",
                    )
            effective = raw["effective"]
            content_state = raw["content_state"]
            if not isinstance(effective, str) or not isinstance(content_state, str):
                raise RemoteServiceError(
                    200, "LAWVM_DETAIL_OMITTED", "timeline effective/content_state must be text"
                )
            versions.append(
                TimelineVersion(
                    effective=effective,
                    expires=_optional_wire_str(raw["expires"], "expires"),
                    content_hash=_optional_wire_str(raw["content_hash"], "content_hash"),
                    content_state=content_state,
                    action=_optional_wire_str(raw["action"], "action"),
                    source_id=_optional_wire_str(raw["source_id"], "source_id"),
                    source_ref=_optional_wire_str(raw["source_ref"], "source_ref"),
                    transition_id=_optional_wire_str(raw["transition_id"], "transition_id"),
                )
            )
        if "derived" not in data or not isinstance(data.get("statute_id"), str) or not isinstance(
            data.get("provision"), str
        ):
            raise RemoteServiceError(
                200, "LAWVM_DETAIL_OMITTED", "timeline omitted statute_id, provision, or derived"
            )
        change_dates = data.get("change_dates")
        if not isinstance(change_dates, list) or any(not isinstance(item, str) for item in change_dates):
            raise RemoteServiceError(200, "LAWVM_DETAIL_OMITTED", "timeline change_dates were omitted")
        derived = data["derived"]
        if not isinstance(derived, bool):
            raise RemoteServiceError(200, "LAWVM_DETAIL_OMITTED", "timeline derived must be a boolean")
        return TimelineResult(
            statute_id=data["statute_id"],
            provision=data["provision"],
            change_dates=tuple(change_dates),
            versions=tuple(versions),
            derived=derived,
        )

    def work(self, statute_id: str, jurisdiction: str) -> WorkSummary | None:
        try:
            payload = self._get(f"/v1/works/{_path_statute_id(statute_id)}", params={"jurisdiction": jurisdiction})
        except RemoteServiceError as exc:
            if exc.status_code == 404:
                return None
            raise
        data = payload["data"]
        return WorkSummary(
            statute_id=str(data.get("statute_id") or ""),
            engine_id=str(data.get("engine_id") or ""),
            title=str(data.get("title") or ""),
            jurisdiction=str(data.get("jurisdiction") or ""),
            change_dates=tuple(str(d) for d in data.get("change_dates") or ()),
            current_url=str(data.get("current_url") or ""),
            amendment_url=str(data.get("amendment_url") or ""),
            languages=_str_tuple(data.get("languages")),
        )

    def batch(self, items: tuple[BatchItem, ...]) -> Mapping[str, Any]:
        # Validation is correlated by the SUBMITTED key→op mapping, never by
        # the response's own op label: a mislabelled response item cannot
        # opt out of the §7.5 invariant. The boundary is freeze-first and
        # strict: exactly one result per submitted key, no duplicates, no
        # extras, no silently tolerated malformed members, and the EXACT
        # validated snapshot is what the caller receives.
        submitted_ops = {i.key: i.op for i in items}
        if len(submitted_ops) != len(items):
            raise ValueError("batch keys must be unique for response correlation")
        release = self.current_release()
        payload = self._post(
            "/v1/batch",
            {
                "release": release.release_id,
                "items": [{"key": i.key, "op": i.op, "query": to_jsonable(i.query)} for i in items],
            },
            headers={"X-LawVM-Release-Id": release.release_id},
        )
        raw = payload["data"]
        if not isinstance(raw, Mapping):
            raise ValueError("batch response data must be an object")
        data = frozen_state_payload_snapshot(cast("Mapping[str, Any]", raw))
        raw_items = data.get("items")
        # The frozen snapshot admits only the closed JSON carrier grammar, so
        # a sequence here is exactly a rebuilt tuple — a caller-owned custom
        # Sequence was already rejected at the freeze boundary.
        if type(raw_items) is not tuple:
            raise ValueError("batch response items must be a list")
        seen_keys: set[str] = set()
        for raw_item in raw_items:
            if not isinstance(raw_item, Mapping):
                raise ValueError("every batch response item must be an object")
            item = cast("Mapping[str, object]", raw_item)
            raw_key = item.get("key")
            if not isinstance(raw_key, str) or raw_key not in submitted_ops:
                raise ValueError(
                    f"batch response carries an unrequested item key {raw_key!r}"
                )
            key = raw_key
            if key in seen_keys:
                raise ValueError(
                    f"batch response carries a duplicate item key {key!r}"
                )
            seen_keys.add(key)
            ok = item.get("ok")
            if not isinstance(ok, bool):
                raise ValueError("every batch response item must carry ok as a Boolean")
            item_data = item.get("data")
            if ok:
                if not isinstance(item_data, Mapping):
                    raise ValueError(
                        "a successful batch item must carry an object payload"
                    )
                item_detail = item.get("detail")
                provided = "standard"
                if isinstance(item_detail, Mapping):
                    raw_provided = cast("Mapping[str, object]", item_detail).get("provided")
                    if isinstance(raw_provided, str):
                        provided = raw_provided
                # A summary is not the seam payload. audit_unavailable is a
                # note on a derived projection, not a state account.
                if submitted_ops[key] == "state" and provided in {"standard", "audit"}:
                    check_state_payload_materialization_invariant(
                        cast("Mapping[str, object]", item_data)
                    )
            elif item_data is not None and not isinstance(item_data, Mapping):
                raise ValueError("a failed batch item may carry only an object payload")
        missing = set(submitted_ops) - seen_keys
        if missing:
            raise ValueError(
                f"batch response is missing submitted item keys {sorted(missing)!r}"
            )
        return data

    # -- slice 2/3: wire-data accessors (typed reconstruction deferred, Q10) --

    def structure(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        if not isinstance(body, dict):
            raise AssertionError("invariant violated: isinstance(body, dict)")
        return self._post("/v1/structure/query", body)["data"]

    def compare(self, query: Any) -> Mapping[str, Any] | ProjectedDetail:
        body = to_jsonable(query)
        if not isinstance(body, dict):
            raise AssertionError("invariant violated: isinstance(body, dict)")
        payload = self._post("/v1/compare", body)
        provided, note = _envelope_detail(payload)
        data = payload["data"]
        if provided != "standard":
            if not isinstance(data, Mapping):
                raise RemoteServiceError(200, "LAWVM_BAD_ENVELOPE", "compare data must be an object")
            # Summary replaces change_atoms with atom_count. audit_unavailable
            # keeps the standard body; the note must stay on this object.
            return ProjectedDetail(kind="compare", provided=provided, data=data, note=note)
        # Raw-dict boundary (typed reconstruction deferred): the same
        # status/diff/sides/account invariants as CompareResult construction.
        # Freeze-first: the validator snapshots once and the caller receives
        # that EXACT validated snapshot, never the original live Mapping.
        return check_compare_wire_invariant(data)

    def documents(self, reference: str | None = None) -> dict[str, Any]:
        payload = self._post("/v1/documents/query", {"reference": reference})
        return payload["data"]

    def document_effects(self, document_id: str) -> dict[str, Any]:
        return self._get(f"/v1/documents/{_path_statute_id(document_id)}/effects")["data"]

    def document_provision_links(self, document_id: str) -> dict[str, Any]:
        return self._get(f"/v1/documents/{_path_statute_id(document_id)}/provision-links")["data"]

    def effect_set(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        if not isinstance(body, dict):
            raise AssertionError("invariant violated: isinstance(body, dict)")
        return self._post("/v1/effect-sets/resolve", body)["data"]

    def search(self, query: Any) -> Mapping[str, Any] | ProjectedDetail:
        """Return search data, retaining a non-standard detail projection.

        Summary pagination and an ``audit_unavailable`` note live outside a
        bare data dict. Dropping the envelope would lose both.
        """
        body = to_jsonable(query)
        if not isinstance(body, dict):
            raise AssertionError("invariant violated: isinstance(body, dict)")
        payload = self._post("/v1/search/diachronic", body)
        provided, note = _envelope_detail(payload)
        data = payload["data"]
        if not isinstance(data, Mapping):
            raise RemoteServiceError(200, "LAWVM_BAD_ENVELOPE", "search data must be an object")
        if provided != "standard":
            return ProjectedDetail(kind="search", provided=provided, data=data, note=note)
        return data

    def events(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        if not isinstance(body, dict):
            raise AssertionError("invariant violated: isinstance(body, dict)")
        params = {
            k: v
            for k, v in body.items()
            if k in {"jurisdiction", "since_date", "cursor", "limit"}
        }
        return self._get("/v1/events", params=params)["data"]

    def upcoming_effects(self, as_of: str, *, jurisdiction: str = "fi") -> dict[str, Any]:
        return self._get("/v1/upcoming-effects", params={"as_of": as_of, "jurisdiction": jurisdiction})["data"]

    def effects_by_proposal_citation(self, reference: str, *, jurisdiction: str = "fi") -> dict[str, Any]:
        return self._get(
            "/v1/effects/by-proposal-citation",
            params={"reference": reference, "jurisdiction": jurisdiction},
        )["data"]

    def exports(self) -> dict[str, Any]:
        return self._get("/v1/exports")["data"]

    def regimes(self) -> dict[str, Any]:
        return self._get("/v1/regimes")["data"]

    def regime(self, regime_id: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}")["data"]

    def regime_transitions(self, regime_id: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}/transitions")["data"]

    def regime_effects(self, regime_id: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}/effects")["data"]

    def regime_correspondence(
        self, regime_id: str, *, boundary_id: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        params: dict[str, str] = {"limit": str(limit)}
        if boundary_id:
            params["boundary_id"] = boundary_id
        return self._get(f"/v1/regimes/{regime_id}/correspondence", params=params)["data"]

    def regime_at_date(self, regime_id: str, as_of: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}/at-date", params={"as_of": as_of})["data"]

    def regime_component_lineage(
        self,
        regime_id: str,
        *,
        work_id: str | None = None,
        address: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if work_id is not None:
            params["work_id"] = work_id
        if address is not None:
            params["address"] = address
        return self._get(f"/v1/regimes/{regime_id}/component-lineage", params=params)["data"]

    # -- jurisdiction-neutral multilingual document surface ------------------

    def document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"jurisdiction": jurisdiction, "language": language}
        checked_as_of = _explicit_calendar_as_of(as_of, query_type)
        if checked_as_of is not None:
            params["as_of"] = checked_as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
        )["data"]

    def document_node(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        address: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {
            "jurisdiction": jurisdiction,
            "language": language,
            "address": address,
        }
        checked_as_of = _explicit_calendar_as_of(as_of, query_type)
        if checked_as_of is not None:
            params["as_of"] = checked_as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
        )["data"]

    def flat_document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"jurisdiction": jurisdiction, "language": language, "format": "flat"}
        checked_as_of = _explicit_calendar_as_of(as_of, query_type)
        if checked_as_of is not None:
            params["as_of"] = checked_as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
        )["data"]

    def provision_history(
        self, work_id: str, *, jurisdiction: str, language: str, address: str
    ) -> dict[str, Any]:
        return self._post(
            f"/v1/works/{_path_statute_id(work_id)}/provisions/history",
            {"jurisdiction": jurisdiction, "language": language, "address": address},
        )["data"]

    def akn_document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
        diagnostic_mode: AknDiagnosticMode | None = None,
        format: Literal["akn", "source"] = "akn",
    ) -> AknProjectionResult:
        """Fetch the negotiated AKN source/PIT representation."""
        if diagnostic_mode not in {None, "all"}:
            raise ValueError(f"unsupported AKN diagnostic mode: {diagnostic_mode!r}")
        if format not in {"akn", "source"}:
            raise ValueError(f"unsupported AKN format: {format!r}")
        params: dict[str, str] = {
            "jurisdiction": jurisdiction,
            "language": language,
            "format": format,
        }
        checked_as_of = _explicit_calendar_as_of(as_of, query_type)
        if checked_as_of is not None:
            params["as_of"] = checked_as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        if diagnostic_mode == "all":
            params["diagnostics"] = "all"
        response = self._http.get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
            headers={
                "Accept": (
                    "application/vnd.lawvm.source+xml"
                    if format == "source"
                    else "application/akn+xml"
                )
            },
        )
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            code = str(payload.get("code") or "LAWVM_ERROR") if isinstance(payload, dict) else "LAWVM_ERROR"
            detail = str(payload.get("detail") or "") if isinstance(payload, dict) else response.text[:400]
            raise _remote_error(
                response.status_code,
                code,
                detail,
                payload if isinstance(payload, Mapping) else None,
            )
        content = bytes(response.content)
        etag = response.headers.get("etag", "").strip('"')
        digest = etag if len(etag) == 64 else hashlib.sha256(content).hexdigest()
        status_header = response.headers.get("x-lawvm-projection-status", "qualified")
        status = "complete" if status_header == "complete" else "qualified"
        from lxml.etree import XMLSyntaxError

        try:
            root = parse_corpus_xml(content)
        except XMLSyntaxError as exc:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_AKN", "response was not valid XML") from exc
        projection = root.find(f".//{{{LAWVM_AKN_NS}}}projection")
        if projection is None:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_AKN", "response lacked LawVM projection metadata")
        projection_kind = projection.get("kind")
        kind = "pit" if projection_kind == "pit" else "source"
        statute_id_node = projection.find(f"{{{LAWVM_AKN_NS}}}statuteId")
        language_node = projection.find(f"{{{LAWVM_AKN_NS}}}language")
        as_of_node = projection.find(f"{{{LAWVM_AKN_NS}}}asOf")
        diagnostics = tuple(
            AknProjectionDiagnostic(
                code=str(node.get("code") or "AKN.UNKNOWN_DIAGNOSTIC"),
                path=str(node.get("path") or ""),
                detail=node.text or "",
                blocking=node.get("blocking") == "true",
            )
            for node in projection.findall(f"{{{LAWVM_AKN_NS}}}diagnostic")
        )
        projection_diagnostic_mode = projection.get("diagnostics")
        returned_diagnostic_mode: AknDiagnosticMode | None = (
            "all" if projection_diagnostic_mode == "all" or response.headers.get("x-lawvm-projection-diagnostics-mode") == "all" else None
        )
        body = root.find(f".//{{{AKN_NS}}}body")
        node_count = max(0, sum(1 for _node in body.iter()) - 1) if body is not None else 0
        returned_query_type = projection.get("queryType", "governing")
        if returned_query_type not in {"governing", "in_force"}:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_AKN", "response had an invalid PIT query type")
        returned_territory = projection.get("territory")
        return AknProjectionResult(
            xml=content,
            profile=response.headers.get(
                "x-lawvm-projection-profile",
                AKN_SOURCE_PROFILE if format == "source" else AKN_CANONICAL_PROFILE,
            ),
            profile_uri=response.headers.get("link", "").split(";", 1)[0].strip("<>")
            or (AKN_SOURCE_PROFILE_URI if format == "source" else AKN_CANONICAL_PROFILE_URI),
            kind=kind,
            statute_id=statute_id_node.text if statute_id_node is not None and statute_id_node.text else work_id,
            language=language_node.text if language_node is not None and language_node.text else language,
            as_of=as_of_node.text if as_of_node is not None and as_of_node.text else as_of,
            status=status,
            diagnostics=diagnostics,
            node_count=node_count,
            content_sha256=digest,
            diagnostic_mode=returned_diagnostic_mode,
            query_type=returned_query_type,
            territory=returned_territory,
        )

    def source_akn(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        diagnostic_mode: AknDiagnosticMode | None = None,
    ) -> AknProjectionResult:
        """Fetch the repaired source-document AKN projection."""

        return self.akn_document(
            work_id,
            jurisdiction=jurisdiction,
            language=language,
            diagnostic_mode=diagnostic_mode,
            format="source",
        )

    def source_xml(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
    ) -> bytes:
        """Fetch repaired ``lawvm.source`` projection bytes."""

        response = self._http.get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params={
                "jurisdiction": jurisdiction,
                "language": language,
                "format": "source",
            },
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            code = str(payload.get("code") or "LAWVM_ERROR") if isinstance(payload, dict) else "LAWVM_ERROR"
            detail = str(payload.get("detail") or "") if isinstance(payload, dict) else response.text[:400]
            raise RemoteServiceError(response.status_code, code, detail)
        return bytes(response.content)

    def provision_text(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        address: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"jurisdiction": jurisdiction, "language": language, "address": address}
        checked_as_of = _explicit_calendar_as_of(as_of, query_type)
        if checked_as_of is not None:
            body["as_of"] = checked_as_of
        if query_type != "governing":
            body["query_type"] = query_type
        if territory:
            body["territory"] = territory
        return self._post(
            f"/v1/works/{_path_statute_id(work_id)}/provisions/text",
            body,
        )["data"]

    def work_versions(self, work_id: str, *, jurisdiction: str) -> dict[str, Any]:
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/versions",
            params={"jurisdiction": jurisdiction},
        )["data"]
