"""Transition-bundle assembly from typed Swiss source witnesses.

Grouping is evidence-only.  It establishes the bounded transition subject and
records missing before/after/source expressions, but it never infers an
amendment operation from a consolidation diff.
"""

from __future__ import annotations

from datetime import timedelta

from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHConsolidationVersion,
    CHImpactWitness,
    CHLanguage,
    CHLanguageArtifactSet,
    CHManifestationRelation,
    CHTransitionBundle,
    CHTransitionKey,
    CH_SUPPORTED_LANGUAGES,
)


def _language_set(
    rows: tuple[CHLanguageArtifactSet, ...],
    language: CHLanguage,
) -> CHLanguageArtifactSet | None:
    matches = tuple(row for row in rows if row.language is language)
    if len(matches) > 1:
        raise ValueError(f"ch_transition.language_set_ambiguous:{language.value}")
    return matches[0] if matches else None


def _has_role(
    rows: tuple[CHLanguageArtifactSet, ...],
    language: CHLanguage,
    role: CHArtifactRole,
    *,
    relation: CHManifestationRelation | None = None,
) -> bool:
    row = _language_set(rows, language)
    return row is not None and row.has_role(role, relation=relation)


def _has_publication_role(
    artifacts: tuple[CHArtifactWitness, ...],
    language: CHLanguage,
    role: CHArtifactRole,
) -> bool:
    return any(
        artifact.language is language and artifact.artifact_role is role
        for artifact in artifacts
    )


def assemble_transition_bundle(
    *,
    key: CHTransitionKey,
    impact_witnesses: tuple[CHImpactWitness, ...],
    affecting_publications: tuple[CHArtifactWitness, ...],
    before_expressions: tuple[CHLanguageArtifactSet, ...],
    after_expressions: tuple[CHLanguageArtifactSet, ...],
    source_expressions: tuple[CHLanguageArtifactSet, ...],
    before_version: CHConsolidationVersion | None = None,
    after_version: CHConsolidationVersion | None = None,
) -> CHTransitionBundle:
    """Build a conserved transition bundle and classify source gaps.

    The resulting ``source_complete`` bit is derived from exact artifact roles
    and all three required languages.  It is an evidence summary, not an
    authorization flag.
    """

    if not isinstance(key, CHTransitionKey):
        raise TypeError("assemble_transition_bundle.key must be CHTransitionKey")
    if type(impact_witnesses) is not tuple or not impact_witnesses:
        raise ValueError("assemble_transition_bundle requires at least one impact witness")
    if not all(isinstance(item, CHImpactWitness) for item in impact_witnesses):
        raise TypeError("assemble_transition_bundle.impact_witnesses must be typed")

    reasons: list[str] = []

    def record(reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    for impact in impact_witnesses:
        if impact.impact_date != key.applicability_date:
            record("ch_simultaneous_transition_incomplete")
        resolved_result = impact.resolved_consolidation_uri or impact.consolidated_by_uri
        if resolved_result != key.resulting_consolidation_uri:
            record("ch_resulting_consolidation_mismatch")
        if impact.target_work_uri != key.target_consolidation_abstract_uri:
            record("ch_target_consolidation_mismatch")

    if not affecting_publications:
        record("ch_missing_public_xml")
    for language in CH_SUPPORTED_LANGUAGES:
        if not _has_publication_role(affecting_publications, language, CHArtifactRole.OFFICIAL_XML):
            record(f"ch_publication_xml_missing_{language.value}")
        if not _has_publication_role(
            affecting_publications, language, CHArtifactRole.OFFICIAL_RENDERED
        ):
            record(f"ch_publication_rendered_missing_{language.value}")

    if before_version is None:
        record("ch_before_consolidation_unresolved")
    else:
        if before_version.abstract_uri != key.target_consolidation_abstract_uri:
            record("ch_before_consolidation_mismatch")
        if not before_version.applies_at(key.applicability_date - timedelta(days=1)):
            record("ch_before_consolidation_interval_unresolved")
    if after_version is None:
        record("ch_resulting_consolidation_unresolved")
    else:
        if after_version.abstract_uri != key.target_consolidation_abstract_uri:
            record("ch_resulting_consolidation_mismatch")
        if after_version.version_uri != key.resulting_consolidation_uri:
            record("ch_resulting_consolidation_mismatch")
        if not after_version.applies_at(key.applicability_date):
            record("ch_resulting_consolidation_interval_unresolved")

    for language in CH_SUPPORTED_LANGUAGES:
        if not _has_role(before_expressions, language, CHArtifactRole.CLASSIFIED_XML):
            record(f"ch_before_expression_missing_{language.value}")
        if not _has_role(after_expressions, language, CHArtifactRole.CLASSIFIED_XML):
            record(f"ch_after_expression_missing_{language.value}")
        if not _has_role(source_expressions, language, CHArtifactRole.OFFICIAL_XML):
            record(f"ch_language_expression_missing_{language.value}")
        if not _has_role(source_expressions, language, CHArtifactRole.OFFICIAL_RENDERED):
            record(f"ch_oc_xml_rendered_disagreement_{language.value}")

    return CHTransitionBundle(
        key=key,
        impact_witnesses=impact_witnesses,
        affecting_publications=affecting_publications,
        before_expressions=before_expressions,
        after_expressions=after_expressions,
        source_expressions=source_expressions,
        source_complete=not reasons,
        nonclaim_reasons=tuple(reasons),
        before_version=before_version,
        after_version=after_version,
    )


__all__ = ["assemble_transition_bundle"]
