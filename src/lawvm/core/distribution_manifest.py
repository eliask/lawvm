"""Distribution / licensing / privacy manifest.

A distributable pack or public release needs a detached but reliance-bound
``DistributionManifest`` covering licences, provenance, privacy classification,
external-service use, and permitted publication scope.

This module owns the typed carrier and the committed repo-level declaration
loader.  It does **not** mint mutation, replay, or publication authority: the
manifest is an accounting surface for distributability claims.  GitHub/host
branch-protection settings are not faked here; required semantic-gate
retention is owned by :mod:`lawvm.core.required_semantic_gates` and enforced
through ``scripts/release_hygiene.sh`` / CI.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import ClassVar, Final

from lawvm.substrate.canonical_json import JsonValue, nfc
from lawvm.substrate.roots import leaf_hash

SCHEMA_LICENSE_ENTRY: Final[str] = "lawvm.distribution.license_entry.internal.v0"
SCHEMA_PROVENANCE_ENTRY: Final[str] = "lawvm.distribution.provenance_entry.internal.v0"
SCHEMA_EXTERNAL_SERVICE: Final[str] = "lawvm.distribution.external_service.internal.v0"
SCHEMA_DISTRIBUTION_MANIFEST: Final[str] = "lawvm.distribution.manifest.internal.v0"

_DOMAIN_LICENSE: Final[str] = "distribution_license_entry"
_DOMAIN_PROVENANCE: Final[str] = "distribution_provenance_entry"
_DOMAIN_EXTERNAL_SERVICE: Final[str] = "distribution_external_service"
_DOMAIN_MANIFEST: Final[str] = "distribution_manifest"

REPO_DISTRIBUTION_MANIFEST_PATH: Final[str] = "docs/distribution_manifest.json"


class DistributionManifestError(ValueError):
    """Malformed or incomplete distribution manifest."""


class PrivacyClassification(StrEnum):
    """Closed privacy posture for material covered by the manifest."""

    PUBLIC = "public"
    INTERNAL = "internal"
    SENSITIVE_PERSONAL = "sensitive_personal"
    RESTRICTED_CONTRACTUAL = "restricted_contractual"
    MIXED = "mixed"
    UNKNOWN_BLOCKING = "unknown_blocking"


class PublicationScope(StrEnum):
    """Closed permitted publication scope."""

    PUBLIC_SOURCE_TREE = "public_source_tree"
    RESEARCH_PREVIEW_PACKAGE = "research_preview_package"
    DISTRIBUTABLE_PACK = "distributable_pack"
    PRIVATE_ONLY = "private_only"
    NOT_DECLARED = "not_declared"


def _text(value: object, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != nfc(value):
        raise DistributionManifestError(f"{field_name} must be canonical NFC text")
    if value != value.strip():
        raise DistributionManifestError(
            f"{field_name} must not carry surrounding whitespace"
        )
    return value


def _optional_text(value: object, field_name: str) -> str | None:
    if value is None:
        return None
    return _text(value, field_name)


@dataclass(frozen=True, slots=True, match_args=False)
class LicenseEntry:
    """One licence / redistribution constraint row."""

    component_id: str
    spdx_expression: str
    applies_to: str
    redistribution_notes: str
    schema: str = field(default=SCHEMA_LICENSE_ENTRY)
    entry_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "component_id", _text(self.component_id, "component_id"))
        object.__setattr__(
            self, "spdx_expression", _text(self.spdx_expression, "spdx_expression")
        )
        object.__setattr__(self, "applies_to", _text(self.applies_to, "applies_to"))
        object.__setattr__(
            self,
            "redistribution_notes",
            _text(self.redistribution_notes, "redistribution_notes"),
        )
        if self.schema != SCHEMA_LICENSE_ENTRY:
            raise DistributionManifestError(
                f"unsupported license entry schema: {self.schema!r}"
            )
        object.__setattr__(
            self,
            "entry_root",
            leaf_hash(_DOMAIN_LICENSE, self.to_canonical_dict(include_root=False)),
        )

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "applies_to": self.applies_to,
            "component_id": self.component_id,
            "redistribution_notes": self.redistribution_notes,
            "schema": self.schema,
            "spdx_expression": self.spdx_expression,
        }
        if include_root:
            body["entry_root"] = self.entry_root
        return body


@dataclass(frozen=True, slots=True, match_args=False)
class ProvenanceEntry:
    """One provenance / build-reproducibility or retained-artifact row."""

    entry_id: str
    kind: str
    description: str
    locator: str | None = None
    schema: str = field(default=SCHEMA_PROVENANCE_ENTRY)
    entry_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "entry_id", _text(self.entry_id, "entry_id"))
        object.__setattr__(self, "kind", _text(self.kind, "kind"))
        object.__setattr__(self, "description", _text(self.description, "description"))
        object.__setattr__(
            self, "locator", _optional_text(self.locator, "locator")
        )
        if self.schema != SCHEMA_PROVENANCE_ENTRY:
            raise DistributionManifestError(
                f"unsupported provenance entry schema: {self.schema!r}"
            )
        object.__setattr__(
            self,
            "entry_root",
            leaf_hash(_DOMAIN_PROVENANCE, self.to_canonical_dict(include_root=False)),
        )

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "description": self.description,
            "entry_id": self.entry_id,
            "kind": self.kind,
            "schema": self.schema,
        }
        if self.locator is not None:
            body["locator"] = self.locator
        if include_root:
            body["entry_root"] = self.entry_root
        return body


@dataclass(frozen=True, slots=True, match_args=False)
class ExternalServiceRecord:
    """One external model/API/service used by the declared distribution subject."""

    service_id: str
    purpose: str
    data_leaving_boundary: str
    required_for_deterministic_core: bool
    schema: str = field(default=SCHEMA_EXTERNAL_SERVICE)
    entry_root: str = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "service_id", _text(self.service_id, "service_id"))
        object.__setattr__(self, "purpose", _text(self.purpose, "purpose"))
        object.__setattr__(
            self,
            "data_leaving_boundary",
            _text(self.data_leaving_boundary, "data_leaving_boundary"),
        )
        if type(self.required_for_deterministic_core) is not bool:
            raise DistributionManifestError(
                "required_for_deterministic_core must be a bool"
            )
        if self.schema != SCHEMA_EXTERNAL_SERVICE:
            raise DistributionManifestError(
                f"unsupported external service schema: {self.schema!r}"
            )
        object.__setattr__(
            self,
            "entry_root",
            leaf_hash(
                _DOMAIN_EXTERNAL_SERVICE, self.to_canonical_dict(include_root=False)
            ),
        )

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "data_leaving_boundary": self.data_leaving_boundary,
            "purpose": self.purpose,
            "required_for_deterministic_core": self.required_for_deterministic_core,
            "schema": self.schema,
            "service_id": self.service_id,
        }
        if include_root:
            body["entry_root"] = self.entry_root
        return body


@dataclass(frozen=True, slots=True, match_args=False)
class DistributionManifest:
    """``lawvm.distribution.manifest.internal.v0`` — distributability account.

    Detached from legal-state hashes.  ``subject_binding`` may cite a pack id,
    reliance certificate root, or repo label so the account can be bound into a
    reliance envelope without becoming mutation authority.
    """

    subject_binding: str
    licenses: tuple[LicenseEntry, ...]
    provenance: tuple[ProvenanceEntry, ...]
    privacy_classification: PrivacyClassification
    privacy_notes: str
    external_services: tuple[ExternalServiceRecord, ...]
    permitted_publication_scope: PublicationScope
    publication_constraints: tuple[str, ...]
    schema: str = field(default=SCHEMA_DISTRIBUTION_MANIFEST)
    manifest_root: str = field(init=False)
    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "subject_binding", _text(self.subject_binding, "subject_binding")
        )
        if not self.licenses:
            raise DistributionManifestError("licenses must be non-empty")
        if type(self.licenses) is not tuple or any(
            type(row) is not LicenseEntry for row in self.licenses
        ):
            raise DistributionManifestError("licenses must be LicenseEntry tuples")
        license_ids = tuple(row.component_id for row in self.licenses)
        if len(set(license_ids)) != len(license_ids):
            raise DistributionManifestError("license component_id values must be unique")
        if sorted(license_ids) != list(license_ids):
            raise DistributionManifestError(
                "licenses must be sorted by component_id"
            )
        if type(self.provenance) is not tuple or any(
            type(row) is not ProvenanceEntry for row in self.provenance
        ):
            raise DistributionManifestError("provenance must be ProvenanceEntry tuples")
        if not self.provenance:
            raise DistributionManifestError("provenance must be non-empty")
        prov_ids = tuple(row.entry_id for row in self.provenance)
        if len(set(prov_ids)) != len(prov_ids):
            raise DistributionManifestError("provenance entry_id values must be unique")
        if sorted(prov_ids) != list(prov_ids):
            raise DistributionManifestError("provenance must be sorted by entry_id")
        if type(self.privacy_classification) is not PrivacyClassification:
            raise DistributionManifestError(
                "privacy_classification must be PrivacyClassification"
            )
        if self.privacy_classification is PrivacyClassification.UNKNOWN_BLOCKING:
            raise DistributionManifestError(
                "privacy_classification UNKNOWN_BLOCKING blocks distribution claims"
            )
        object.__setattr__(
            self, "privacy_notes", _text(self.privacy_notes, "privacy_notes")
        )
        if type(self.external_services) is not tuple or any(
            type(row) is not ExternalServiceRecord for row in self.external_services
        ):
            raise DistributionManifestError(
                "external_services must be ExternalServiceRecord tuples"
            )
        service_ids = tuple(row.service_id for row in self.external_services)
        if len(set(service_ids)) != len(service_ids):
            raise DistributionManifestError("external service_id values must be unique")
        if sorted(service_ids) != list(service_ids):
            raise DistributionManifestError(
                "external_services must be sorted by service_id"
            )
        if type(self.permitted_publication_scope) is not PublicationScope:
            raise DistributionManifestError(
                "permitted_publication_scope must be PublicationScope"
            )
        if self.permitted_publication_scope is PublicationScope.NOT_DECLARED:
            raise DistributionManifestError(
                "permitted_publication_scope NOT_DECLARED blocks distribution claims"
            )
        if type(self.publication_constraints) is not tuple or any(
            type(item) is not str for item in self.publication_constraints
        ):
            raise DistributionManifestError(
                "publication_constraints must be a tuple of strings"
            )
        constraints = tuple(_text(item, "publication_constraints") for item in self.publication_constraints)
        if sorted(constraints) != list(constraints):
            raise DistributionManifestError(
                "publication_constraints must be sorted lexicographically"
            )
        object.__setattr__(self, "publication_constraints", constraints)
        if self.schema != SCHEMA_DISTRIBUTION_MANIFEST:
            raise DistributionManifestError(
                f"unsupported distribution manifest schema: {self.schema!r}"
            )
        object.__setattr__(
            self,
            "manifest_root",
            leaf_hash(_DOMAIN_MANIFEST, self.to_canonical_dict(include_root=False)),
        )

    def to_canonical_dict(self, *, include_root: bool = True) -> dict[str, JsonValue]:
        body: dict[str, JsonValue] = {
            "external_services": [
                row.to_canonical_dict() for row in self.external_services
            ],
            "licenses": [row.to_canonical_dict() for row in self.licenses],
            "permitted_publication_scope": self.permitted_publication_scope.value,
            "privacy_classification": self.privacy_classification.value,
            "privacy_notes": self.privacy_notes,
            "provenance": [row.to_canonical_dict() for row in self.provenance],
            "publication_constraints": list(self.publication_constraints),
            "schema": self.schema,
            "subject_binding": self.subject_binding,
        }
        if include_root:
            body["manifest_root"] = self.manifest_root
        return body


def _mapping_row(value: object, *, label: str) -> dict[str, object]:
    if type(value) is not dict:
        raise DistributionManifestError(f"{label} must be an object")
    out: dict[str, object] = {}
    for key, item in value.items():
        if type(key) is not str:
            raise DistributionManifestError(f"{label} keys must be strings")
        out[key] = item
    return out


def _require_row_text(row: dict[str, object], key: str, *, label: str) -> str:
    if key not in row:
        raise DistributionManifestError(f"{label} missing field {key!r}")
    return _text(row[key], f"{label}.{key}")


def distribution_manifest_from_mapping(raw: Mapping[str, object]) -> DistributionManifest:
    """Parse a plain mapping into a validated :class:`DistributionManifest`."""
    if raw.get("schema") != SCHEMA_DISTRIBUTION_MANIFEST:
        raise DistributionManifestError(
            f"expected schema {SCHEMA_DISTRIBUTION_MANIFEST!r}, got {raw.get('schema')!r}"
        )
    licenses_raw = raw.get("licenses")
    if type(licenses_raw) is not list:
        raise DistributionManifestError("licenses must be a list")
    licenses: list[LicenseEntry] = []
    for index, item in enumerate(licenses_raw):
        row = _mapping_row(item, label=f"licenses[{index}]")
        licenses.append(
            LicenseEntry(
                component_id=_require_row_text(row, "component_id", label=f"licenses[{index}]"),
                spdx_expression=_require_row_text(
                    row, "spdx_expression", label=f"licenses[{index}]"
                ),
                applies_to=_require_row_text(row, "applies_to", label=f"licenses[{index}]"),
                redistribution_notes=_require_row_text(
                    row, "redistribution_notes", label=f"licenses[{index}]"
                ),
            )
        )
    provenance_raw = raw.get("provenance")
    if type(provenance_raw) is not list:
        raise DistributionManifestError("provenance must be a list")
    provenance: list[ProvenanceEntry] = []
    for index, item in enumerate(provenance_raw):
        row = _mapping_row(item, label=f"provenance[{index}]")
        locator_value = row.get("locator")
        provenance.append(
            ProvenanceEntry(
                entry_id=_require_row_text(row, "entry_id", label=f"provenance[{index}]"),
                kind=_require_row_text(row, "kind", label=f"provenance[{index}]"),
                description=_require_row_text(
                    row, "description", label=f"provenance[{index}]"
                ),
                locator=None
                if locator_value is None
                else _text(locator_value, f"provenance[{index}].locator"),
            )
        )
    services_raw = raw.get("external_services")
    if type(services_raw) is not list:
        raise DistributionManifestError("external_services must be a list")
    services: list[ExternalServiceRecord] = []
    for index, item in enumerate(services_raw):
        row = _mapping_row(item, label=f"external_services[{index}]")
        required_raw = row.get("required_for_deterministic_core")
        if type(required_raw) is not bool:
            raise DistributionManifestError(
                f"external_services[{index}].required_for_deterministic_core must be a bool"
            )
        services.append(
            ExternalServiceRecord(
                service_id=_require_row_text(
                    row, "service_id", label=f"external_services[{index}]"
                ),
                purpose=_require_row_text(row, "purpose", label=f"external_services[{index}]"),
                data_leaving_boundary=_require_row_text(
                    row, "data_leaving_boundary", label=f"external_services[{index}]"
                ),
                required_for_deterministic_core=required_raw,
            )
        )
    constraints_raw = raw.get("publication_constraints")
    if type(constraints_raw) is not list:
        raise DistributionManifestError("publication_constraints must be a list")
    return DistributionManifest(
        subject_binding=_text(raw.get("subject_binding"), "subject_binding"),
        licenses=tuple(licenses),
        provenance=tuple(provenance),
        privacy_classification=PrivacyClassification(
            _text(raw.get("privacy_classification"), "privacy_classification")
        ),
        privacy_notes=_text(raw.get("privacy_notes"), "privacy_notes"),
        external_services=tuple(services),
        permitted_publication_scope=PublicationScope(
            _text(raw.get("permitted_publication_scope"), "permitted_publication_scope")
        ),
        publication_constraints=tuple(
            _text(item, f"publication_constraints[{index}]")
            for index, item in enumerate(constraints_raw)
        ),
    )


def load_distribution_manifest(path: Path) -> DistributionManifest:
    """Load and validate a distribution manifest JSON file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise DistributionManifestError("manifest root must be a JSON object")
    return distribution_manifest_from_mapping(raw)


def load_repo_distribution_manifest(repo_root: Path | None = None) -> DistributionManifest:
    """Load the committed repo-level distribution manifest."""
    root = repo_root if repo_root is not None else Path.cwd()
    return load_distribution_manifest(root / REPO_DISTRIBUTION_MANIFEST_PATH)


def check_distribution_manifest(manifest: DistributionManifest) -> None:
    """Fail loud on blocking distributability postures.

    Validation already runs in ``__post_init__``; this entry point exists so
    release hygiene and tests share one named gate.
    """
    if manifest.authorizes_mutation or manifest.replay_authorized or manifest.grants_execution_permit:
        raise DistributionManifestError(
            "distribution manifest must not grant mutation/replay/permit authority"
        )
    if not manifest.manifest_root.startswith("sha256:"):
        raise DistributionManifestError("manifest_root must be a sha256 leaf hash")


def check_repo_distribution_manifest(repo_root: Path | None = None) -> DistributionManifest:
    """Load the committed repo manifest and run the release gate."""
    manifest = load_repo_distribution_manifest(repo_root)
    check_distribution_manifest(manifest)
    return manifest
