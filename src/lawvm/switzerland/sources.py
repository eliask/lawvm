"""Typed source and transition witnesses for the Swiss frontend.

This module owns no legal-state mutation.  It records the exact Fedlex source
identity chain, graph impact evidence, applicability intervals, and the
source-completeness facts needed by a later dry-run.  Missing or conflicting
facts remain represented as optional fields and findings; they are never
silently converted into an executable operation.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import ClassVar, Final
from urllib.parse import urlsplit

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

CH_JURISDICTION_CODE: Final[str] = "ch"
CH_DISPLAY_SCOPE: Final[str] = "Switzerland — Federal law"
CH_INTERNAL_AUTHORITY_LEVEL: Final[str] = "federal"
CH_PUBLICATION_BOUNDARY: Final[date] = date(2022, 5, 30)
FEDLEX_BASE_URI: Final[str] = "https://fedlex.data.admin.ch/"
FEDLEX_SPARQL_ENDPOINT: Final[str] = "https://fedlex.data.admin.ch/sparqlendpoint"
FEDLEX_LEGICONSO_INFORMATION_SOURCE: Final[str] = (
    "https://fedlex.data.admin.ch/vocabulary/information-source/"
    "data-from-legiconso"
)
FEDLEX_OC_PREFIX: Final[str] = "https://fedlex.data.admin.ch/eli/oc/"
FEDLEX_CC_PREFIX: Final[str] = "https://fedlex.data.admin.ch/eli/cc/"


class CHSourceContractError(ValueError):
    """Malformed or internally inconsistent Swiss source-contract data."""


class CHLanguage(StrEnum):
    """Federal authoritative expressions required by the initial scope."""

    DE = "de"
    FR = "fr"
    IT = "it"
    RM = "rm"
    EN = "en"


# Assigned after the enum declaration so the exported tuple is immutable and
# cannot accidentally include auxiliary Romansh/English witnesses.
CH_SUPPORTED_LANGUAGES: Final[tuple[CHLanguage, ...]] = (
    CHLanguage.DE,
    CHLanguage.FR,
    CHLanguage.IT,
)


class CHManifestationRelation(StrEnum):
    CURRENT = "current"
    PREVIOUS = "previous"


class CHRenderedFormat(StrEnum):
    """Explicit publication co-witness format selected for a source run.

    Fedlex can expose HTML, PDF-A, and PDF for one expression/relation.  A
    source run may select one format as its rendered co-witness, but the
    default remains unresolved when more than one candidate exists; URL order
    is never a resolver.
    """

    HTML = "html"
    PDF_A = "pdf-a"
    PDF = "pdf"


class CHSourceRole(StrEnum):
    ONTOLOGY = "ontology"
    VOCABULARY = "vocabulary"
    IMPACT_GRAPH = "impact_graph"
    OFFICIAL_COMPILATION_XML = "official_compilation_xml"
    OFFICIAL_COMPILATION_RENDERED = "official_compilation_rendered"
    CLASSIFIED_COMPILATION_XML = "classified_compilation_xml"
    AUXILIARY = "auxiliary"


class CHArtifactRole(StrEnum):
    """Artifact role used by transition completeness checks."""

    OFFICIAL_XML = "official_xml"
    OFFICIAL_RENDERED = "official_rendered"
    CLASSIFIED_XML = "classified_xml"
    ONTOLOGY = "ontology"
    VOCABULARY = "vocabulary"
    IMPACT_GRAPH = "impact_graph"
    AUXILIARY = "auxiliary"


class CHVocabularyConceptKind(StrEnum):
    """Typed provenance for a vocabulary row; labels never authorize replay."""

    SKOS_CONCEPT = "skos_concept"


class CHImpactDisposition(StrEnum):
    ACCEPTED_CANDIDATE = "accepted_candidate"
    SOURCE_SPARSE = "source_sparse"
    UNSUPPORTED = "unsupported"
    OUT_OF_SCOPE = "out_of_scope"
    UNRESOLVED = "unresolved"


def _required_text(value: object, field_name: str) -> str:
    if type(value) is not str or not value.strip():
        raise CHSourceContractError(f"ch_source_contract.required_text:{field_name}")
    if value != value.strip():
        raise CHSourceContractError(f"ch_source_contract.untrimmed_text:{field_name}")
    return value


def _optional_text(value: object, field_name: str) -> str | None:
    if value is None:
        return None
    return _required_text(value, field_name)


def _uri(value: object, field_name: str) -> str:
    text = _required_text(value, field_name)
    parsed = urlsplit(text)
    if parsed.scheme not in {"http", "https", "farchive", "file"} or (
        parsed.scheme in {"http", "https"} and not parsed.netloc
    ):
        raise CHSourceContractError(f"ch_source_contract.invalid_uri:{field_name}")
    return text


def _fedlex_uri(value: object, field_name: str) -> str:
    text = _uri(value, field_name)
    if not text.startswith(FEDLEX_BASE_URI):
        raise CHSourceContractError(f"ch_source_contract.non_fedlex_uri:{field_name}")
    return text


def _sha256(value: object, field_name: str) -> str:
    text = _required_text(value, field_name)
    if len(text) != 71 or not text.startswith("sha256:"):
        raise CHSourceContractError(f"ch_source_contract.invalid_sha256:{field_name}")
    if any(char not in "0123456789abcdef" for char in text[7:]):
        raise CHSourceContractError(f"ch_source_contract.invalid_sha256:{field_name}")
    return text


def _nonnegative(value: object, field_name: str) -> int:
    if type(value) is not int or value < 0:
        raise CHSourceContractError(f"ch_source_contract.nonnegative_int:{field_name}")
    return value


def _iso_datetime(value: object, field_name: str) -> str:
    text = _required_text(value, field_name)
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CHSourceContractError(f"ch_source_contract.invalid_datetime:{field_name}") from exc
    return text


def _date_text(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _tuple_text(values: Iterable[object], field_name: str) -> tuple[str, ...]:
    result = tuple(_required_text(value, f"{field_name}[]") for value in values)
    if len(set(result)) != len(result):
        raise CHSourceContractError(f"ch_source_contract.duplicate_value:{field_name}")
    return result


@dataclass(frozen=True, slots=True)
class CHSourceSnapshot:
    """Exact bytes for a non-legal graph source (ontology, vocabulary, or query).

    A graph snapshot is evidence about acquisition state only.  It is kept
    separate from ``CHArtifactWitness`` because ontology/vocabulary URIs do
    not have a Fedlex Work → Expression → Manifestation chain and therefore
    must not be smuggled into a legal-artifact carrier.
    """

    source_uri: str
    source_role: CHSourceRole
    archive_locator: str
    retrieved_at: str
    sha256: str
    byte_length: int
    snapshot_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _uri(self.source_uri, "snapshot.source_uri")
        if self.source_role not in {
            CHSourceRole.ONTOLOGY,
            CHSourceRole.VOCABULARY,
            CHSourceRole.IMPACT_GRAPH,
            CHSourceRole.AUXILIARY,
        }:
            raise CHSourceContractError("ch_source_contract.snapshot_role_not_graph_source")
        _uri(self.archive_locator, "snapshot.archive_locator")
        _iso_datetime(self.retrieved_at, "snapshot.retrieved_at")
        _sha256(self.sha256, "snapshot.sha256")
        _nonnegative(self.byte_length, "snapshot.byte_length")
        object.__setattr__(self, "snapshot_id", leaf_hash("ch_source_snapshot", self._identity_dict()))

    def _identity_dict(self) -> dict[str, JsonValue]:
        return {
            "source_uri": self.source_uri,
            "source_role": self.source_role.value,
            "sha256": self.sha256,
            "byte_length": self.byte_length,
        }

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.source_snapshot.v0",
            **self._identity_dict(),
            "archive_locator": self.archive_locator,
            "retrieved_at": self.retrieved_at,
            "snapshot_id": self.snapshot_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHVocabularyConcept:
    """One SKOS concept row retained without URI-suffix interpretation."""

    scheme_uri: str
    concept_uri: str
    notation: str | None
    label: str | None
    label_language: str | None
    snapshot_id: str
    concept_kind: CHVocabularyConceptKind = CHVocabularyConceptKind.SKOS_CONCEPT
    concept_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _uri(self.scheme_uri, "vocabulary.scheme_uri")
        _uri(self.concept_uri, "vocabulary.concept_uri")
        if self.notation is not None:
            _required_text(self.notation, "vocabulary.notation")
        if self.label is not None:
            _required_text(self.label, "vocabulary.label")
        if self.label_language is not None:
            _required_text(self.label_language, "vocabulary.label_language")
        _required_text(self.snapshot_id, "vocabulary.snapshot_id")
        if not isinstance(self.concept_kind, CHVocabularyConceptKind):
            raise CHSourceContractError("ch_source_contract.invalid_enum:vocabulary.concept_kind")
        object.__setattr__(self, "concept_id", leaf_hash("ch_vocabulary_concept", self._identity_dict()))

    def _identity_dict(self) -> dict[str, JsonValue]:
        return {
            "scheme_uri": self.scheme_uri,
            "concept_uri": self.concept_uri,
            "notation": self.notation,
            "label": self.label,
            "label_language": self.label_language,
            "snapshot_id": self.snapshot_id,
            "concept_kind": self.concept_kind.value,
        }

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.vocabulary_concept.v0",
            **self._identity_dict(),
            "concept_id": self.concept_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHArtifactWitness:
    """One exact Fedlex exemplar/file and its archived byte witness."""

    work_uri: str
    expression_uri: str
    manifestation_uri: str
    exemplar_uri: str
    exemplar_relation: CHManifestationRelation
    language: CHLanguage
    media_type: str
    source_role: CHSourceRole
    artifact_role: CHArtifactRole
    retrieved_at: str
    archive_locator: str
    sha256: str
    byte_length: int
    artifact_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("work_uri", self.work_uri),
            ("expression_uri", self.expression_uri),
            ("manifestation_uri", self.manifestation_uri),
            ("exemplar_uri", self.exemplar_uri),
        ):
            _fedlex_uri(value, f"artifact.{field_name}")
        if not isinstance(self.exemplar_relation, CHManifestationRelation):
            raise CHSourceContractError("ch_source_contract.invalid_enum:artifact.exemplar_relation")
        if not isinstance(self.language, CHLanguage):
            raise CHSourceContractError("ch_source_contract.invalid_enum:artifact.language")
        if not isinstance(self.source_role, CHSourceRole):
            raise CHSourceContractError("ch_source_contract.invalid_enum:artifact.source_role")
        if not isinstance(self.artifact_role, CHArtifactRole):
            raise CHSourceContractError("ch_source_contract.invalid_enum:artifact.artifact_role")
        expected_source_roles: dict[CHArtifactRole, CHSourceRole] = {
            CHArtifactRole.OFFICIAL_XML: CHSourceRole.OFFICIAL_COMPILATION_XML,
            CHArtifactRole.OFFICIAL_RENDERED: CHSourceRole.OFFICIAL_COMPILATION_RENDERED,
            CHArtifactRole.CLASSIFIED_XML: CHSourceRole.CLASSIFIED_COMPILATION_XML,
            CHArtifactRole.ONTOLOGY: CHSourceRole.ONTOLOGY,
            CHArtifactRole.VOCABULARY: CHSourceRole.VOCABULARY,
            CHArtifactRole.IMPACT_GRAPH: CHSourceRole.IMPACT_GRAPH,
            CHArtifactRole.AUXILIARY: CHSourceRole.AUXILIARY,
        }
        if self.source_role is not expected_source_roles[self.artifact_role]:
            raise CHSourceContractError("ch_source_contract.artifact_role_source_mismatch")
        _required_text(self.media_type, "artifact.media_type")
        _iso_datetime(self.retrieved_at, "artifact.retrieved_at")
        _uri(self.archive_locator, "artifact.archive_locator")
        _sha256(self.sha256, "artifact.sha256")
        _nonnegative(self.byte_length, "artifact.byte_length")
        if not self.work_uri.startswith((FEDLEX_OC_PREFIX, FEDLEX_CC_PREFIX)):
            raise CHSourceContractError("ch_source_contract.unsupported_work_namespace:artifact.work_uri")
        object.__setattr__(self, "artifact_id", leaf_hash("ch_artifact_witness", self._identity_dict()))

    def _identity_dict(self) -> dict[str, JsonValue]:
        return {
            "work_uri": self.work_uri,
            "expression_uri": self.expression_uri,
            "manifestation_uri": self.manifestation_uri,
            "exemplar_uri": self.exemplar_uri,
            "exemplar_relation": self.exemplar_relation.value,
            "language": self.language.value,
            "media_type": self.media_type,
            "source_role": self.source_role.value,
            "artifact_role": self.artifact_role.value,
            "sha256": self.sha256,
            "byte_length": self.byte_length,
        }

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.artifact_witness.v0",
            **self._identity_dict(),
            "retrieved_at": self.retrieved_at,
            "archive_locator": self.archive_locator,
            "artifact_id": self.artifact_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHFinding:
    """A source/inventory finding retained with its concrete witness."""

    rule_id: str
    phase: str
    family: str
    reason: str
    blocking: bool
    strict_disposition: str
    source_locator: str
    source_excerpt: str = ""

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for field_name, value in (
            ("rule_id", self.rule_id),
            ("phase", self.phase),
            ("family", self.family),
            ("reason", self.reason),
            ("strict_disposition", self.strict_disposition),
            ("source_locator", self.source_locator),
        ):
            _required_text(value, f"finding.{field_name}")
        if type(self.blocking) is not bool:
            raise CHSourceContractError("ch_source_contract.invalid_bool:finding.blocking")
        if type(self.source_excerpt) is not str:
            raise CHSourceContractError("ch_source_contract.invalid_text:finding.source_excerpt")
        if self.blocking and self.strict_disposition not in {"block", "reject", "fail"}:
            raise CHSourceContractError("ch_source_contract.blocking_finding_not_strict:finding")
        if len(self.source_excerpt) > 400:
            raise CHSourceContractError("ch_source_contract.source_excerpt_too_long:finding")

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "rule_id": self.rule_id,
            "phase": self.phase,
            "family": self.family,
            "reason": self.reason,
            "blocking": self.blocking,
            "strict_disposition": self.strict_disposition,
            "source_locator": self.source_locator,
            "source_excerpt": self.source_excerpt,
        }


@dataclass(frozen=True, slots=True)
class CHImpactWitness:
    """Structured Fedlex LegalResourceImpact evidence, not an executable op."""

    impact_uri: str
    source_node_uri: str
    source_work_uri: str
    target_node_uri: str
    target_work_uri: str
    impact_date: date
    impact_type_uri: str | None
    impact_type_label: str | None
    information_source_uri: str | None
    consolidated_by_uri: str | None
    historical_impact: bool | None
    target_subdivision_type: str | None
    target_subdivision_label: str | None
    raw_response_locator: str
    resolved_consolidation_uri: str | None = None
    impact_type_labels: tuple[tuple[str, str], ...] = ()
    impact_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _fedlex_uri(self.impact_uri, "impact.impact_uri")
        for field_name, value in (
            ("source_node_uri", self.source_node_uri),
            ("source_work_uri", self.source_work_uri),
            ("target_node_uri", self.target_node_uri),
            ("target_work_uri", self.target_work_uri),
        ):
            _fedlex_uri(value, f"impact.{field_name}")
        if not self.source_work_uri.startswith(FEDLEX_OC_PREFIX):
            raise CHSourceContractError("ch_source_contract.source_not_oc:impact.source_work_uri")
        if not self.target_work_uri.startswith(FEDLEX_CC_PREFIX):
            raise CHSourceContractError("ch_source_contract.target_not_cc:impact.target_work_uri")
        if type(self.impact_date) is not date:
            raise CHSourceContractError("ch_source_contract.invalid_date:impact.impact_date")
        for field_name, value in (
            ("impact_type_uri", self.impact_type_uri),
            ("information_source_uri", self.information_source_uri),
            ("consolidated_by_uri", self.consolidated_by_uri),
        ):
            if value is not None:
                _fedlex_uri(value, f"impact.{field_name}")
        if self.consolidated_by_uri is not None and not self.consolidated_by_uri.startswith(
            FEDLEX_CC_PREFIX
        ):
            raise CHSourceContractError(
                "ch_source_contract.consolidated_by_not_cc:impact.consolidated_by_uri"
            )
        if self.resolved_consolidation_uri is not None:
            _fedlex_uri(self.resolved_consolidation_uri, "impact.resolved_consolidation_uri")
            if not self.resolved_consolidation_uri.startswith(FEDLEX_CC_PREFIX):
                raise CHSourceContractError(
                    "ch_source_contract.resolved_consolidation_not_cc:impact.resolved_consolidation_uri"
                )
        for field_name, value in (
            ("impact_type_label", self.impact_type_label),
            ("target_subdivision_type", self.target_subdivision_type),
            ("target_subdivision_label", self.target_subdivision_label),
        ):
            if value is not None:
                _required_text(value, f"impact.{field_name}")
        previous_language: str | None = None
        for language, label in self.impact_type_labels:
            _required_text(language, "impact.impact_type_labels[].language")
            _required_text(label, "impact.impact_type_labels[].label")
            if previous_language is not None and language <= previous_language:
                raise CHSourceContractError("ch_source_contract.impact_type_labels_not_sorted")
            previous_language = language
        if self.historical_impact is not None and type(self.historical_impact) is not bool:
            raise CHSourceContractError("ch_source_contract.invalid_bool:impact.historical_impact")
        _uri(self.raw_response_locator, "impact.raw_response_locator")
        object.__setattr__(self, "impact_id", leaf_hash("ch_impact_witness", self._identity_dict()))

    def _identity_dict(self) -> dict[str, JsonValue]:
        # Identity is the graph impact itself.  ``resolved_consolidation_uri``
        # is a later join result and ``impact_type_labels`` are multilingual
        # enrichment; neither may re-key an already archived impact when a
        # resolver or label lane is rerun.  Keeping both outside the identity
        # is what makes the v0 witness ID stable across enrichment epochs.
        return {
            "impact_uri": self.impact_uri,
            "source_node_uri": self.source_node_uri,
            "source_work_uri": self.source_work_uri,
            "target_node_uri": self.target_node_uri,
            "target_work_uri": self.target_work_uri,
            "impact_date": self.impact_date.isoformat(),
            "impact_type_uri": self.impact_type_uri,
            "information_source_uri": self.information_source_uri,
            "consolidated_by_uri": self.consolidated_by_uri,
            "historical_impact": self.historical_impact,
            "target_subdivision_type": self.target_subdivision_type,
            "target_subdivision_label": self.target_subdivision_label,
        }

    @property
    def legacy_impact_id(self) -> str:
        """The transitional v0 ID used by enriched pre-stability manifests.

        A short-lived acquisition tranche hashed the derived consolidation
        join and multilingual labels into the witness ID.  Those fields are
        now explicitly enrichment, but old rows remain evidence and must be
        admitted through a named crosswalk rather than discarded.  New rows
        must use :attr:`impact_id`.
        """

        identity = self._identity_dict()
        identity["resolved_consolidation_uri"] = self.resolved_consolidation_uri
        identity["impact_type_labels"] = [
            {"language": language, "label": label}
            for language, label in self.impact_type_labels
        ]
        return leaf_hash("ch_impact_witness", identity)

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.impact_witness.v0",
            **self._identity_dict(),
            "impact_type_label": self.impact_type_label,
            "impact_type_labels": [
                {"language": language, "label": label}
                for language, label in self.impact_type_labels
            ],
            "resolved_consolidation_uri": self.resolved_consolidation_uri,
            "raw_response_locator": self.raw_response_locator,
            "impact_id": self.impact_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHConsolidationVersion:
    """One Classified Compilation version and its applicability interval."""

    version_uri: str
    abstract_uri: str
    applicable_from: date
    applicable_through: date | None
    published: date | None
    expression_artifact_ids: tuple[str, ...]
    version_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _fedlex_uri(self.version_uri, "version.version_uri")
        _fedlex_uri(self.abstract_uri, "version.abstract_uri")
        if not self.version_uri.startswith(FEDLEX_CC_PREFIX):
            raise CHSourceContractError("ch_source_contract.version_not_cc:version.version_uri")
        if not self.abstract_uri.startswith(FEDLEX_CC_PREFIX):
            raise CHSourceContractError("ch_source_contract.abstract_not_cc:version.abstract_uri")
        if type(self.applicable_from) is not date:
            raise CHSourceContractError("ch_source_contract.invalid_date:version.applicable_from")
        if self.applicable_through is not None and self.applicable_through < self.applicable_from:
            raise CHSourceContractError("ch_source_contract.invalid_interval:version")
        if self.published is not None and type(self.published) is not date:
            raise CHSourceContractError("ch_source_contract.invalid_date:version.published")
        ids = _tuple_text(self.expression_artifact_ids, "version.expression_artifact_ids")
        object.__setattr__(self, "expression_artifact_ids", ids)
        object.__setattr__(self, "version_id", leaf_hash("ch_consolidation_version", self._identity_dict()))

    def _identity_dict(self) -> dict[str, JsonValue]:
        """Return intrinsic graph/time identity, excluding enrichment rows.

        Expression artifacts are independently content-addressed evidence.  A
        later manifestation lane may add or repair one without creating a new
        Classified Compilation version, so those IDs must not participate in
        the version's semantic identity.
        """
        return {
            "version_uri": self.version_uri,
            "abstract_uri": self.abstract_uri,
            "applicable_from": self.applicable_from.isoformat(),
            "applicable_through": _date_text(self.applicable_through),
            "published": _date_text(self.published),
        }

    def _legacy_identity_dict(self) -> dict[str, JsonValue]:
        """Reproduce the pre-migration ID for an explicit persisted crosswalk."""

        return {
            **self._identity_dict(),
            "expression_artifact_ids": list(self.expression_artifact_ids),
        }

    @property
    def legacy_version_id(self) -> str:
        """The artifact-sensitive identity used by the earlier v0 writer."""

        return leaf_hash("ch_consolidation_version", self._legacy_identity_dict())

    def applies_at(self, instant: date) -> bool:
        if instant < self.applicable_from:
            return False
        return self.applicable_through is None or instant <= self.applicable_through

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.consolidation_version.v0",
            **self._identity_dict(),
            "expression_artifact_ids": list(self.expression_artifact_ids),
            "version_id": self.version_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHLanguageArtifactSet:
    """All archived artifacts for one authoritative language branch."""

    language: CHLanguage
    artifacts: tuple[CHArtifactWitness, ...]

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.language, CHLanguage):
            raise CHSourceContractError("ch_source_contract.invalid_enum:language_set.language")
        if type(self.artifacts) is not tuple or not all(
            isinstance(item, CHArtifactWitness) for item in self.artifacts
        ):
            raise CHSourceContractError("ch_source_contract.invalid_tuple:language_set.artifacts")
        seen: set[tuple[CHArtifactRole, CHManifestationRelation]] = set()
        for artifact in self.artifacts:
            if artifact.language is not self.language:
                raise CHSourceContractError("ch_source_contract.language_mismatch:language_set")
            key = (artifact.artifact_role, artifact.exemplar_relation)
            if key in seen:
                raise CHSourceContractError("ch_source_contract.duplicate_artifact_role:language_set")
            seen.add(key)

    def has_role(
        self,
        role: CHArtifactRole,
        *,
        relation: CHManifestationRelation | None = None,
    ) -> bool:
        return any(
            artifact.artifact_role is role
            and (relation is None or artifact.exemplar_relation is relation)
            for artifact in self.artifacts
        )

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "language": self.language.value,
            "artifacts": [artifact.to_jsonable() for artifact in self.artifacts],
        }


@dataclass(frozen=True, slots=True)
class CHTransitionKey:
    """Stable transition grouping key from the Fedlex consolidation witness."""

    target_consolidation_abstract_uri: str
    resulting_consolidation_uri: str
    applicability_date: date
    transition_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _fedlex_uri(self.target_consolidation_abstract_uri, "transition_key.target_consolidation_abstract_uri")
        _fedlex_uri(self.resulting_consolidation_uri, "transition_key.resulting_consolidation_uri")
        if not self.target_consolidation_abstract_uri.startswith(FEDLEX_CC_PREFIX):
            raise CHSourceContractError("ch_source_contract.abstract_not_cc:transition_key")
        if not self.resulting_consolidation_uri.startswith(FEDLEX_CC_PREFIX):
            raise CHSourceContractError("ch_source_contract.resulting_consolidation_not_cc:transition_key")
        if type(self.applicability_date) is not date:
            raise CHSourceContractError("ch_source_contract.invalid_date:transition_key")
        object.__setattr__(self, "transition_id", leaf_hash("ch_transition_key", self._identity_dict()))

    def _identity_dict(self) -> dict[str, JsonValue]:
        return {
            "target_consolidation_abstract_uri": self.target_consolidation_abstract_uri,
            "resulting_consolidation_uri": self.resulting_consolidation_uri,
            "applicability_date": self.applicability_date.isoformat(),
        }

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.transition_key.v0",
            **self._identity_dict(),
            "transition_id": self.transition_id,
        }


def _language_map(rows: tuple[CHLanguageArtifactSet, ...], field_name: str) -> dict[CHLanguage, CHLanguageArtifactSet]:
    result: dict[CHLanguage, CHLanguageArtifactSet] = {}
    for row in rows:
        if row.language in result:
            raise CHSourceContractError(f"ch_source_contract.duplicate_language:{field_name}")
        result[row.language] = row
    return result


@dataclass(frozen=True, slots=True)
class CHTransitionBundle:
    """Source-complete transition evidence; never a replay permit."""

    key: CHTransitionKey
    impact_witnesses: tuple[CHImpactWitness, ...]
    affecting_publications: tuple[CHArtifactWitness, ...]
    before_expressions: tuple[CHLanguageArtifactSet, ...]
    after_expressions: tuple[CHLanguageArtifactSet, ...]
    source_expressions: tuple[CHLanguageArtifactSet, ...]
    source_complete: bool
    nonclaim_reasons: tuple[str, ...] = ()
    before_version: CHConsolidationVersion | None = field(default=None, kw_only=True)
    after_version: CHConsolidationVersion | None = field(default=None, kw_only=True)
    bundle_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.key, CHTransitionKey):
            raise CHSourceContractError("ch_source_contract.invalid_type:transition_bundle.key")
        if type(self.impact_witnesses) is not tuple or not self.impact_witnesses:
            raise CHSourceContractError("ch_source_contract.nonempty_tuple:transition_bundle.impact_witnesses")
        if not all(isinstance(item, CHImpactWitness) for item in self.impact_witnesses):
            raise CHSourceContractError("ch_source_contract.invalid_tuple:transition_bundle.impact_witnesses")
        if type(self.affecting_publications) is not tuple or not all(
            isinstance(item, CHArtifactWitness) for item in self.affecting_publications
        ):
            raise CHSourceContractError("ch_source_contract.invalid_tuple:transition_bundle.affecting_publications")
        for field_name, rows in (
            ("before_expressions", self.before_expressions),
            ("after_expressions", self.after_expressions),
            ("source_expressions", self.source_expressions),
        ):
            if type(rows) is not tuple or not all(isinstance(item, CHLanguageArtifactSet) for item in rows):
                raise CHSourceContractError(f"ch_source_contract.invalid_tuple:transition_bundle.{field_name}")
            _language_map(rows, field_name)
        if type(self.source_complete) is not bool:
            raise CHSourceContractError("ch_source_contract.invalid_bool:transition_bundle.source_complete")
        for field_name, version in (
            ("before_version", self.before_version),
            ("after_version", self.after_version),
        ):
            if version is not None and not isinstance(version, CHConsolidationVersion):
                raise CHSourceContractError(f"ch_source_contract.invalid_type:transition_bundle.{field_name}")
        reasons = _tuple_text(self.nonclaim_reasons, "transition_bundle.nonclaim_reasons")
        object.__setattr__(self, "nonclaim_reasons", reasons)
        if not self.source_complete and not reasons:
            raise CHSourceContractError("ch_source_contract.incomplete_bundle_without_reason:transition_bundle")
        before = _language_map(self.before_expressions, "before_expressions")
        after = _language_map(self.after_expressions, "after_expressions")
        source = _language_map(self.source_expressions, "source_expressions")
        if self.source_complete:
            if reasons:
                raise CHSourceContractError("ch_source_contract.complete_bundle_has_nonclaim:transition_bundle")
            if self.before_version is None or self.after_version is None:
                raise CHSourceContractError("ch_source_contract.complete_bundle_missing_versions:transition_bundle")
            if self.before_version.abstract_uri != self.key.target_consolidation_abstract_uri:
                raise CHSourceContractError("ch_source_contract.complete_bundle_before_abstract_mismatch:transition_bundle")
            if self.after_version.abstract_uri != self.key.target_consolidation_abstract_uri:
                raise CHSourceContractError("ch_source_contract.complete_bundle_after_abstract_mismatch:transition_bundle")
            if self.after_version.version_uri != self.key.resulting_consolidation_uri:
                raise CHSourceContractError("ch_source_contract.complete_bundle_after_uri_mismatch:transition_bundle")
            if not self.before_version.applies_at(self.key.applicability_date - timedelta(days=1)):
                raise CHSourceContractError("ch_source_contract.complete_bundle_before_interval_mismatch:transition_bundle")
            if not self.after_version.applies_at(self.key.applicability_date):
                raise CHSourceContractError("ch_source_contract.complete_bundle_after_interval_mismatch:transition_bundle")
            impact_source_work_uris = {impact.source_work_uri for impact in self.impact_witnesses}
            if any(
                artifact.artifact_role in {
                    CHArtifactRole.OFFICIAL_XML,
                    CHArtifactRole.OFFICIAL_RENDERED,
                }
                and artifact.work_uri not in impact_source_work_uris
                for artifact in self.affecting_publications
            ):
                raise CHSourceContractError(
                    "ch_source_contract.complete_bundle_publication_work_mismatch:transition_bundle"
                )
            for impact in self.impact_witnesses:
                if impact.impact_date != self.key.applicability_date:
                    raise CHSourceContractError("ch_source_contract.complete_bundle_impact_date_mismatch:transition_bundle")
                resolved_result = impact.resolved_consolidation_uri or impact.consolidated_by_uri
                if resolved_result != self.key.resulting_consolidation_uri:
                    raise CHSourceContractError("ch_source_contract.complete_bundle_impact_consolidation_mismatch:transition_bundle")
                if impact.target_work_uri != self.key.target_consolidation_abstract_uri:
                    raise CHSourceContractError("ch_source_contract.complete_bundle_impact_target_mismatch:transition_bundle")
            for language in CH_SUPPORTED_LANGUAGES:
                if not any(
                    artifact.language is language and artifact.artifact_role is CHArtifactRole.OFFICIAL_XML
                    for artifact in self.affecting_publications
                ):
                    raise CHSourceContractError("ch_source_contract.complete_bundle_missing_publication_xml:transition_bundle")
                if not any(
                    artifact.language is language and artifact.artifact_role is CHArtifactRole.OFFICIAL_RENDERED
                    for artifact in self.affecting_publications
                ):
                    raise CHSourceContractError("ch_source_contract.complete_bundle_missing_publication_rendered:transition_bundle")
            for language in CH_SUPPORTED_LANGUAGES:
                if language not in before or not before[language].has_role(CHArtifactRole.CLASSIFIED_XML):
                    raise CHSourceContractError("ch_source_contract.complete_bundle_missing_before_language:transition_bundle")
                if language not in after or not after[language].has_role(CHArtifactRole.CLASSIFIED_XML):
                    raise CHSourceContractError("ch_source_contract.complete_bundle_missing_after_language:transition_bundle")
                if language not in source or not source[language].has_role(CHArtifactRole.OFFICIAL_XML):
                    raise CHSourceContractError("ch_source_contract.complete_bundle_missing_source_language:transition_bundle")
                if not source[language].has_role(CHArtifactRole.OFFICIAL_RENDERED):
                    raise CHSourceContractError("ch_source_contract.complete_bundle_missing_rendered_language:transition_bundle")
                if any(
                    artifact.artifact_role is CHArtifactRole.CLASSIFIED_XML
                    and artifact.work_uri != self.before_version.version_uri
                    for artifact in before[language].artifacts
                ):
                    raise CHSourceContractError(
                        "ch_source_contract.complete_bundle_before_expression_work_mismatch:transition_bundle"
                    )
                if any(
                    artifact.artifact_role is CHArtifactRole.CLASSIFIED_XML
                    and artifact.work_uri != self.after_version.version_uri
                    for artifact in after[language].artifacts
                ):
                    raise CHSourceContractError(
                        "ch_source_contract.complete_bundle_after_expression_work_mismatch:transition_bundle"
                    )
                if any(
                    artifact.artifact_role in {
                        CHArtifactRole.OFFICIAL_XML,
                        CHArtifactRole.OFFICIAL_RENDERED,
                    }
                    and artifact.work_uri not in impact_source_work_uris
                    for artifact in source[language].artifacts
                ):
                    raise CHSourceContractError(
                        "ch_source_contract.complete_bundle_source_expression_work_mismatch:transition_bundle"
                    )
        object.__setattr__(self, "bundle_id", leaf_hash("ch_transition_bundle", self._identity_dict()))

    def _identity_dict(self) -> dict[str, JsonValue]:
        def language_set_identity(rows: tuple[CHLanguageArtifactSet, ...]) -> list[JsonValue]:
            return [
                {
                    "language": row.language.value,
                    "artifact_ids": sorted(artifact.artifact_id for artifact in row.artifacts),
                }
                for row in sorted(rows, key=lambda item: item.language.value)
            ]

        return {
            "key": self.key.to_jsonable(),
            "impact_ids": [item.impact_id for item in self.impact_witnesses],
            "affecting_publication_ids": [item.artifact_id for item in self.affecting_publications],
            "before_expressions": language_set_identity(self.before_expressions),
            "after_expressions": language_set_identity(self.after_expressions),
            "source_expressions": language_set_identity(self.source_expressions),
            "source_complete": self.source_complete,
            "nonclaim_reasons": list(self.nonclaim_reasons),
            "before_version_id": self.before_version.version_id if self.before_version else None,
            "after_version_id": self.after_version.version_id if self.after_version else None,
        }

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.transition_bundle.v0",
            "bundle_id": self.bundle_id,
            "key": self.key.to_jsonable(),
            "impact_witnesses": [item.to_jsonable() for item in self.impact_witnesses],
            "affecting_publications": [item.to_jsonable() for item in self.affecting_publications],
            "before_expressions": [item.to_jsonable() for item in self.before_expressions],
            "after_expressions": [item.to_jsonable() for item in self.after_expressions],
            "source_expressions": [item.to_jsonable() for item in self.source_expressions],
            "source_complete": self.source_complete,
            "nonclaim_reasons": list(self.nonclaim_reasons),
            "before_version": self.before_version.to_jsonable() if self.before_version else None,
            "after_version": self.after_version.to_jsonable() if self.after_version else None,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }
