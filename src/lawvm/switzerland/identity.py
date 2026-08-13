"""Swiss Work/Expression identity and source-record crosswalks.

The Fedlex URI graph is evidence footing.  This module adapts it to the core
``LegalWorkRef``/``LegalExpressionRef`` waist without using URL order, XML
ordinals, or publisher ``eId`` values as legal identity.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar
from urllib.parse import urlsplit

from lawvm.core.expression_account import LanguageTag, LegalExpressionRef, LegalWorkRef
from lawvm.substrate.roots import leaf_hash
from lawvm.switzerland.sources import (
    CHArtifactWitness,
    CHLanguage,
    CHSourceContractError,
    FEDLEX_CC_PREFIX,
    FEDLEX_OC_PREFIX,
)


class CHWorkKind(StrEnum):
    OFFICIAL_COMPILATION = "official_compilation"
    CLASSIFIED_COMPILATION = "classified_compilation"
    UNKNOWN = "unknown"


def _fedlex_path(uri: str) -> tuple[str, str]:
    if not isinstance(uri, str) or not uri.strip():
        raise CHSourceContractError("ch_identity.empty_work_uri")
    parsed = urlsplit(uri)
    if parsed.scheme != "https" or parsed.netloc != "fedlex.data.admin.ch":
        raise CHSourceContractError("ch_identity.non_fedlex_work_uri")
    if uri.startswith(FEDLEX_OC_PREFIX):
        return "oc", uri.removeprefix(FEDLEX_OC_PREFIX).rstrip("/")
    if uri.startswith(FEDLEX_CC_PREFIX):
        return "cc", uri.removeprefix(FEDLEX_CC_PREFIX).rstrip("/")
    raise CHSourceContractError("ch_identity.unsupported_fedlex_work_kind")


def adapt_work_ref(work_uri: str, *, work_kind: CHWorkKind | None = None) -> LegalWorkRef:
    """Adapt one abstract OC/CC URI to a reversible core work reference."""

    prefix, local_id = _fedlex_path(work_uri)
    inferred = (
        work_kind
        if work_kind is not None
        else CHWorkKind.OFFICIAL_COMPILATION
        if prefix == "oc"
        else CHWorkKind.CLASSIFIED_COMPILATION
    )
    if not isinstance(inferred, CHWorkKind):
        raise TypeError("work_kind must be CHWorkKind")
    canonical_id = f"ch:{prefix}:{local_id}"
    return LegalWorkRef(
        jurisdiction="ch",
        work_kind=inferred.value,
        local_id=local_id,
        canonical_id=canonical_id,
    )


def adapt_expression_ref(work_uri: str, language: CHLanguage) -> LegalExpressionRef:
    """Return the expression identity ``work + language``."""

    if language not in {CHLanguage.DE, CHLanguage.FR, CHLanguage.IT, CHLanguage.RM, CHLanguage.EN}:
        raise TypeError("language must be CHLanguage")
    return LegalExpressionRef(adapt_work_ref(work_uri), LanguageTag(language.value))


@dataclass(frozen=True, slots=True)
class CHSourceRecordV1:
    """Versioned source identity record separating graph resource levels."""

    abstract_work_uri: str
    legal_resource_uri: str
    expression_uri: str
    manifestation_uri: str
    exemplar_uri: str
    artifact_id: str
    artifact_digest: str
    archive_locator: str
    language: CHLanguage
    identity_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        abstract_prefix, _ = _fedlex_path(self.abstract_work_uri)
        resource_prefix, _ = _fedlex_path(self.legal_resource_uri)
        if abstract_prefix != resource_prefix:
            raise CHSourceContractError("ch_identity.abstract_resource_kind_mismatch")
        for name in (
            "expression_uri",
            "manifestation_uri",
            "exemplar_uri",
            "artifact_id",
            "artifact_digest",
            "archive_locator",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise CHSourceContractError(f"ch_identity.required_text:{name}")
        if not isinstance(self.language, CHLanguage):
            raise TypeError("language must be CHLanguage")
        object.__setattr__(
            self,
            "identity_id",
            leaf_hash(
                "ch_source_record_v1",
                {
                    "abstract_work_uri": self.abstract_work_uri,
                    "legal_resource_uri": self.legal_resource_uri,
                    "expression_uri": self.expression_uri,
                    "manifestation_uri": self.manifestation_uri,
                    "exemplar_uri": self.exemplar_uri,
                    "artifact_id": self.artifact_id,
                    "artifact_digest": self.artifact_digest,
                    "language": self.language.value,
                },
            ),
        )

    @classmethod
    def from_artifact(
        cls,
        artifact: CHArtifactWitness,
        *,
        abstract_work_uri: str | None = None,
        legal_resource_uri: str | None = None,
    ) -> "CHSourceRecordV1":
        """Upgrade a v0 artifact witness without changing its evidence."""

        abstract = abstract_work_uri or artifact.work_uri
        resource = legal_resource_uri or artifact.work_uri
        return cls(
            abstract_work_uri=abstract,
            legal_resource_uri=resource,
            expression_uri=artifact.expression_uri,
            manifestation_uri=artifact.manifestation_uri,
            exemplar_uri=artifact.exemplar_uri,
            artifact_id=artifact.artifact_id,
            artifact_digest=artifact.sha256,
            archive_locator=artifact.archive_locator,
            language=artifact.language,
        )

    def to_jsonable(self) -> dict[str, object]:
        return {
            "schema": "lawvm.ch.source_record.v1",
            "abstract_work_uri": self.abstract_work_uri,
            "legal_resource_uri": self.legal_resource_uri,
            "expression_uri": self.expression_uri,
            "manifestation_uri": self.manifestation_uri,
            "exemplar_uri": self.exemplar_uri,
            "artifact_id": self.artifact_id,
            "artifact_digest": self.artifact_digest,
            "archive_locator": self.archive_locator,
            "language": self.language.value,
            "identity_id": self.identity_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHIdentityCrosswalk:
    """Explicit v0→v1 identity crosswalk; collisions remain blocking."""

    old_artifact_id: str
    new_identity_id: str
    semantic_equivalence_proved: bool
    evidence_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.old_artifact_id or not self.new_identity_id:
            raise ValueError("crosswalk IDs must be non-empty")
        if type(self.semantic_equivalence_proved) is not bool:
            raise TypeError("semantic_equivalence_proved must be bool")
        if not self.semantic_equivalence_proved and not self.evidence_refs:
            raise ValueError("an unproved crosswalk requires an evidence reference")


__all__ = [
    "CHIdentityCrosswalk",
    "CHSourceRecordV1",
    "CHWorkKind",
    "adapt_expression_ref",
    "adapt_work_ref",
]
