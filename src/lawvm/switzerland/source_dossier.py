"""Source-complete Swiss transition dossier assembled before semantics."""

import hashlib
from dataclasses import dataclass
from typing import ClassVar, Protocol

from lxml.etree import XMLSyntaxError

from lawvm.switzerland.identity import CHSourceRecordV1
from lawvm.switzerland.required_expression_profile import (
    CHExpressionRole,
    CHRequiredExpressionSourceProfile,
    CHSourceCell,
    CHSourceCellStatus,
    DEFAULT_CH_SOURCE_PROFILE,
)
from lawvm.switzerland.source_tree import CHSourceDocument, CHSourceFinding, parse_source_document
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHLanguage,
    CHLanguageArtifactSet,
    CHTransitionBundle,
)

class CHArchiveReader(Protocol):
    def get(self, locator: str, *, at: object | None = None) -> bytes | None: ...


@dataclass(frozen=True, slots=True)
class CHSourceArtifact:
    record: CHSourceRecordV1
    document: CHSourceDocument | None
    finding_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CHSourceDossier:
    transition: CHTransitionBundle
    artifacts: tuple[CHSourceArtifact, ...]
    cells: tuple[CHSourceCell, ...]
    findings: tuple[CHSourceFinding, ...]
    residual_ids: tuple[str, ...]
    profile_id: str
    profile: CHRequiredExpressionSourceProfile

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    @property
    def source_complete(self) -> bool:
        return self.transition.source_complete and self.profile_complete

    @property
    def profile_complete(self) -> bool:
        return self.profile.is_complete(self.cells)

    def documents_for_artifact(self, artifact: CHArtifactWitness) -> tuple[CHSourceDocument, ...]:
        """Find parsed documents by the committed artifact identity."""
        return tuple(
            item.document for item in self.artifacts
            if item.record.artifact_id == artifact.artifact_id
            and item.document is not None and item.document.artifact.artifact_id == artifact.artifact_id
        )


def _all_artifacts(bundle: CHTransitionBundle) -> tuple[CHArtifactWitness, ...]:
    rows: list[CHArtifactWitness] = list(bundle.affecting_publications)
    for groups in (bundle.before_expressions, bundle.after_expressions, bundle.source_expressions):
        rows.extend(artifact for group in groups for artifact in group.artifacts)
    result: list[CHArtifactWitness] = []
    seen: set[str] = set()
    for artifact in rows:
        if artifact.artifact_id not in seen:
            seen.add(artifact.artifact_id)
            result.append(artifact)
    return tuple(result)


def _resource_context(bundle: CHTransitionBundle) -> dict[str, tuple[str, str]]:
    """Bind v0 artifact work URIs to explicit abstract/resource levels."""

    context: dict[str, tuple[str, str]] = {}
    for groups, version in (
        (bundle.before_expressions, bundle.before_version),
        (bundle.after_expressions, bundle.after_version),
    ):
        if version is None:
            continue
        for group in groups:
            for artifact in group.artifacts:
                context[artifact.artifact_id] = (version.abstract_uri, version.version_uri)
    for group in bundle.source_expressions:
        for artifact in group.artifacts:
            context[artifact.artifact_id] = (artifact.work_uri, artifact.work_uri)
    for artifact in bundle.affecting_publications:
        context[artifact.artifact_id] = (artifact.work_uri, artifact.work_uri)
    return context


def build_source_dossier(
    bundle: CHTransitionBundle,
    archive: CHArchiveReader,
    *,
    profile: CHRequiredExpressionSourceProfile = DEFAULT_CH_SOURCE_PROFILE,
) -> CHSourceDossier:
    """Read exact archived bytes and retain every missing/unreadable cell."""

    if not isinstance(bundle, CHTransitionBundle):
        raise TypeError("bundle must be CHTransitionBundle")
    artifacts: list[CHSourceArtifact] = []
    findings: list[CHSourceFinding] = []
    documents: list[CHSourceDocument] = []
    unreadable_artifact_ids: set[str] = set()
    retained_rendered_artifact_ids: set[str] = set()
    resource_context = _resource_context(bundle)
    for artifact in _all_artifacts(bundle):
        abstract_work_uri, legal_resource_uri = resource_context.get(
            artifact.artifact_id,
            (artifact.work_uri, artifact.work_uri),
        )
        record = CHSourceRecordV1.from_artifact(
            artifact,
            abstract_work_uri=abstract_work_uri,
            legal_resource_uri=legal_resource_uri,
        )
        raw = archive.get(artifact.archive_locator)
        if raw is None:
            finding = CHSourceFinding(
                "ch.source.archive_bytes_missing",
                "artifact manifest row has no exact archived bytes",
                True,
                artifact.archive_locator,
            )
            findings.append(finding)
            artifacts.append(CHSourceArtifact(record, None, (finding.rule_id,)))
            continue
        expected_digest = artifact.sha256.removeprefix("sha256:")
        observed_digest = hashlib.sha256(raw).hexdigest()
        if expected_digest != observed_digest:
            finding = CHSourceFinding(
                "ch.source.archive_digest_mismatch",
                "archived bytes do not match the manifest digest",
                True,
                f"expected={artifact.sha256}; observed=sha256:{observed_digest}",
            )
            findings.append(finding)
            artifacts.append(CHSourceArtifact(record, None, (finding.rule_id,)))
            unreadable_artifact_ids.add(artifact.artifact_id)
            continue
        if artifact.artifact_role is CHArtifactRole.OFFICIAL_RENDERED:
            # Rendered HTML/PDF is a required publication co-witness, not an
            # XML source tree.  Retain its exact digest/bytes in the dossier;
            # do not manufacture an XML parse failure or feed projection text
            # into the semantic parser.
            finding = CHSourceFinding(
                "ch.source.rendered_cowitness_retained",
                "official rendered co-witness retained as bytes; XML parsing is not applicable",
                False,
                artifact.archive_locator,
            )
            findings.append(finding)
            artifacts.append(CHSourceArtifact(record, None, (finding.rule_id,)))
            retained_rendered_artifact_ids.add(artifact.artifact_id)
            continue
        try:
            document = parse_source_document(artifact, raw)
        except (ValueError, OSError, XMLSyntaxError) as exc:
            finding = CHSourceFinding(
                "ch.source.xml_unreadable",
                f"strict source XML parse failed: {type(exc).__name__}",
                True,
                raw[:400].decode("utf-8", "replace"),
            )
            findings.append(finding)
            artifacts.append(CHSourceArtifact(record, None, (finding.rule_id,)))
            unreadable_artifact_ids.add(artifact.artifact_id)
            continue
        documents.append(document)
        findings.extend(document.findings)
        artifacts.append(CHSourceArtifact(record, document, tuple(item.rule_id for item in document.findings)))

    # Keep the four required source cells in their owning bundle compartment.
    # Before/after Classified Compilation artifacts have the same publisher
    # role and language; pooling them by ``(role, language)`` would therefore
    # manufacture an ambiguity and erase the legal-time distinction.
    source_artifacts: list[CHArtifactWitness] = []
    source_artifact_ids: set[str] = set()
    for group in bundle.source_expressions:
        for artifact in group.artifacts:
            if artifact.artifact_id not in source_artifact_ids:
                source_artifact_ids.add(artifact.artifact_id)
                source_artifacts.append(artifact)
    for artifact in bundle.affecting_publications:
        if artifact.artifact_id not in source_artifact_ids:
            source_artifact_ids.add(artifact.artifact_id)
            source_artifacts.append(artifact)

    def compartment_artifacts(
        groups: tuple[CHLanguageArtifactSet, ...],
        *,
        role: CHArtifactRole,
        language: CHLanguage,
    ) -> tuple[CHArtifactWitness, ...]:
        rows: list[CHArtifactWitness] = []
        for group in groups:
            if group.language is not language:
                continue
            rows.extend(
                artifact
                for artifact in group.artifacts
                if artifact.artifact_role is role
            )
        return tuple(rows)

    def source_cell_artifacts(role: CHExpressionRole, language: CHLanguage) -> tuple[CHArtifactWitness, ...]:
        if role is CHExpressionRole.AUTHENTIC_ENACTED_TEXT:
            return tuple(
                artifact
                for artifact in source_artifacts
                if artifact.language is language and artifact.artifact_role is CHArtifactRole.OFFICIAL_XML
            )
        if role is CHExpressionRole.MANDATORY_PUBLICATION_TEXT:
            return tuple(
                artifact
                for artifact in source_artifacts
                if artifact.language is language and artifact.artifact_role is CHArtifactRole.OFFICIAL_RENDERED
            )
        if role is CHExpressionRole.KEEPER_BEFORE_CHECKPOINT:
            return compartment_artifacts(
                bundle.before_expressions,
                role=CHArtifactRole.CLASSIFIED_XML,
                language=language,
            )
        if role is CHExpressionRole.KEEPER_AFTER_CHECKPOINT:
            return compartment_artifacts(
                bundle.after_expressions,
                role=CHArtifactRole.CLASSIFIED_XML,
                language=language,
            )
        return ()

    cells: list[CHSourceCell] = []
    for language in profile.required_languages:
        for role in profile.required_roles:
            candidates = source_cell_artifacts(role, language)
            if len(candidates) > 1:
                finding = CHSourceFinding(
                    "ch.source.role_language_ambiguous",
                    "multiple artifacts occupy one required source role/language cell",
                    True,
                    ", ".join(item.artifact_id for item in candidates)[:400],
                )
                findings.append(finding)
                artifact_ids = tuple(item.artifact_id for item in candidates)
                status = CHSourceCellStatus.AMBIGUOUS
                residual_ids_for_cell = (finding.rule_id,)
            else:
                artifact = candidates[0] if candidates else None
                matching_documents = tuple(
                    item for item in documents if artifact is not None and item.artifact.artifact_id == artifact.artifact_id
                )
                if len(matching_documents) > 1:
                    raise ValueError(f"ch.source.document_ambiguous:{artifact.artifact_id if artifact else ''}")
                document = matching_documents[0] if matching_documents else None
                if document is not None:
                    status = CHSourceCellStatus.PRESENT
                elif artifact is not None and artifact.artifact_id in retained_rendered_artifact_ids:
                    # A rendered publication is a required source co-witness,
                    # not an XML parse target.  Its exact bytes and digest
                    # have already been checked above, so the cell is present
                    # even though it has no ``CHSourceDocument``.
                    status = CHSourceCellStatus.PRESENT
                elif artifact is not None and artifact.artifact_id in unreadable_artifact_ids:
                    status = CHSourceCellStatus.UNREADABLE
                else:
                    status = CHSourceCellStatus.MISSING
                artifact_ids = (artifact.artifact_id,) if artifact else ()
                residual_prefix = "cell_unreadable" if status is CHSourceCellStatus.UNREADABLE else "cell_missing"
                residual_ids_for_cell = () if status is CHSourceCellStatus.PRESENT else (f"ch.source.{residual_prefix}.{language.value}.{role.value}",)
            cells.append(
                CHSourceCell(
                    language=language,
                    role=role,
                    status=status,
                    artifact_ids=artifact_ids,
                    residual_ids=residual_ids_for_cell,
                )
            )
    terminal_cells = profile.terminal_account(tuple(cells))
    residual_ids = tuple(sorted({residual for cell in terminal_cells for residual in cell.residual_ids} | {finding.rule_id for finding in findings}))
    return CHSourceDossier(
        transition=bundle,
        artifacts=tuple(artifacts),
        cells=terminal_cells,
        findings=tuple(findings),
        residual_ids=residual_ids,
        profile_id=profile.profile_id,
        profile=profile,
    )


__all__ = ["CHArchiveReader", "CHSourceArtifact", "CHSourceDossier", "build_source_dossier"]
