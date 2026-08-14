from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import hashlib

import pytest

from lawvm.switzerland.acquisition import (
    CHArtifactAcquisitionRequest,
    CHAcquisitionStatus,
    CHHttpResponse,
    CHStorageClass,
    acquire_artifact,
    archive_sparql_snapshot,
    build_sparql_url,
    storage_class_for_media_type,
)
from lawvm.switzerland.inventory import CHImpactDisposition, classify_impact
from lawvm.switzerland.sources import (
    CHArtifactRole,
    CHArtifactWitness,
    CHConsolidationVersion,
    CHImpactWitness,
    CHLanguage,
    CHLanguageArtifactSet,
    CHManifestationRelation,
    CHSourceContractError,
    CHSourceRole,
    CHTransitionKey,
    CHTransitionBundle,
    FEDLEX_LEGICONSO_INFORMATION_SOURCE,
)


def test_consolidation_version_identity_excludes_artifact_enrichment() -> None:
    kwargs = {
        "version_uri": "https://fedlex.data.admin.ch/eli/cc/1984/1122/20250401",
        "abstract_uri": "https://fedlex.data.admin.ch/eli/cc/1984/1122",
        "applicable_from": date(2025, 4, 1),
        "applicable_through": None,
        "published": date(2025, 3, 1),
    }
    bare = CHConsolidationVersion(expression_artifact_ids=(), **kwargs)
    enriched = CHConsolidationVersion(
        expression_artifact_ids=("sha256:" + "a" * 64,),
        **kwargs,
    )

    assert bare.version_id == enriched.version_id
    assert enriched.legacy_version_id != enriched.version_id
from lawvm.switzerland.source_dossier import build_source_dossier
from lawvm.switzerland.strict_profile import CHStrictGateStatus, evaluate_strict_profile
from lawvm.switzerland.transitions import assemble_transition_bundle


_OC_WORK = "https://fedlex.data.admin.ch/eli/oc/2025/178"
_CC_WORK = "https://fedlex.data.admin.ch/eli/cc/2022/491"
_CC_VERSION = f"{_CC_WORK}/20250401"
_IMPACT = f"{_OC_WORK}/legal-analysis/LegalResourceImpact/28"
_DATE = date(2025, 4, 1)


def _artifact(
    language: CHLanguage,
    role: CHArtifactRole,
    *,
    work_uri: str = _CC_WORK,
    source_role: CHSourceRole = CHSourceRole.CLASSIFIED_COMPILATION_XML,
    relation: CHManifestationRelation = CHManifestationRelation.CURRENT,
    suffix: str = "x",
) -> CHArtifactWitness:
    return CHArtifactWitness(
        work_uri=work_uri,
        expression_uri=f"{work_uri}/{language.value}",
        manifestation_uri=f"{work_uri}/{language.value}/xml",
        exemplar_uri=f"{work_uri}/{language.value}/xml/{suffix}",
        exemplar_relation=relation,
        language=language,
        media_type="application/xml",
        source_role=source_role,
        artifact_role=role,
        retrieved_at="2026-08-11T10:00:00+00:00",
        archive_locator=f"farchive://ch/{language.value}/{role.value}/{suffix}",
        sha256="sha256:" + ("a" * 64),
        byte_length=10,
    )


def _impact(
    *,
    historical: bool | None = False,
    information_source: str | None = FEDLEX_LEGICONSO_INFORMATION_SOURCE,
    impact_type: bool = True,
    consolidated: str | None = _CC_VERSION,
    resolved_consolidation: str | None = None,
    subdivision: bool = True,
    impact_date: date = _DATE,
) -> CHImpactWitness:
    return CHImpactWitness(
        impact_uri=_IMPACT,
        source_node_uri=f"{_OC_WORK}/legal-analysis/source/1",
        source_work_uri=_OC_WORK,
        target_node_uri=f"{_CC_WORK}/article/61",
        target_work_uri=_CC_WORK,
        impact_date=impact_date,
        impact_type_uri=(
            "https://fedlex.data.admin.ch/vocabulary/impact-type/amendment"
            if impact_type
            else None
        ),
        impact_type_label="amendment" if impact_type else None,
        information_source_uri=information_source,
        consolidated_by_uri=consolidated,
        resolved_consolidation_uri=resolved_consolidation,
        historical_impact=historical,
        target_subdivision_type="article" if subdivision else None,
        target_subdivision_label="61" if subdivision else None,
        raw_response_locator="farchive://ch/impact/28",
    )


@dataclass(frozen=True, slots=True)
class _ImpactCase:
    historical: bool | None = False
    information_source: str | None = FEDLEX_LEGICONSO_INFORMATION_SOURCE
    impact_type: bool = True
    consolidated: str | None = _CC_VERSION
    subdivision: bool = True
    impact_date: date = _DATE


def _complete_bundle_for_subject_tests(
    *,
    publication_work: str = _OC_WORK,
    before_expression_work: str | None = None,
    source_expression_work: str = _OC_WORK,
) -> CHTransitionBundle:
    before_uri = f"{_CC_WORK}/20250101"
    before_version = CHConsolidationVersion(
        version_uri=before_uri,
        abstract_uri=_CC_WORK,
        applicable_from=date(2025, 1, 1),
        applicable_through=date(2025, 3, 31),
        published=date(2025, 1, 1),
        expression_artifact_ids=(),
    )
    after_version = CHConsolidationVersion(
        version_uri=_CC_VERSION,
        abstract_uri=_CC_WORK,
        applicable_from=_DATE,
        applicable_through=None,
        published=_DATE,
        expression_artifact_ids=(),
    )
    publications = tuple(
        artifact
        for language in CHLanguage
        for artifact in (
            _artifact(
                language,
                CHArtifactRole.OFFICIAL_XML,
                work_uri=publication_work,
                source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
                suffix=f"publication-xml-{language.value}",
            ),
            _artifact(
                language,
                CHArtifactRole.OFFICIAL_RENDERED,
                work_uri=publication_work,
                source_role=CHSourceRole.OFFICIAL_COMPILATION_RENDERED,
                suffix=f"publication-rendered-{language.value}",
            ),
        )
    )
    before_sets = tuple(
        CHLanguageArtifactSet(
            language,
            (
                _artifact(
                    language,
                    CHArtifactRole.CLASSIFIED_XML,
                    work_uri=before_expression_work or before_uri,
                    suffix=f"before-{language.value}",
                ),
            ),
        )
        for language in CHLanguage
    )
    after_sets = tuple(
        CHLanguageArtifactSet(
            language,
            (
                _artifact(
                    language,
                    CHArtifactRole.CLASSIFIED_XML,
                    work_uri=_CC_VERSION,
                    suffix=f"after-{language.value}",
                ),
            ),
        )
        for language in CHLanguage
    )
    source_sets = tuple(
        CHLanguageArtifactSet(
            language,
            (
                _artifact(
                    language,
                    CHArtifactRole.OFFICIAL_XML,
                    work_uri=source_expression_work,
                    source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
                    suffix=f"source-xml-{language.value}",
                ),
                _artifact(
                    language,
                    CHArtifactRole.OFFICIAL_RENDERED,
                    work_uri=source_expression_work,
                    source_role=CHSourceRole.OFFICIAL_COMPILATION_RENDERED,
                    suffix=f"source-rendered-{language.value}",
                ),
            ),
        )
        for language in CHLanguage
    )
    return CHTransitionBundle(
        key=CHTransitionKey(_CC_WORK, _CC_VERSION, _DATE),
        impact_witnesses=(_impact(resolved_consolidation=_CC_VERSION),),
        affecting_publications=publications,
        before_expressions=before_sets,
        after_expressions=after_sets,
        source_expressions=source_sets,
        source_complete=True,
        before_version=before_version,
        after_version=after_version,
    )


def test_artifact_identity_is_exact_and_non_authorizing() -> None:
    first = _artifact(CHLanguage.DE, CHArtifactRole.CLASSIFIED_XML, suffix="one")
    second = CHArtifactWitness(
        work_uri=first.work_uri,
        expression_uri=first.expression_uri,
        manifestation_uri=first.manifestation_uri,
        exemplar_uri=first.exemplar_uri,
        exemplar_relation=first.exemplar_relation,
        language=first.language,
        media_type=first.media_type,
        source_role=first.source_role,
        artifact_role=first.artifact_role,
        retrieved_at="2026-08-12T11:00:00+00:00",
        archive_locator="farchive://ch/retrieved-again",
        sha256=first.sha256,
        byte_length=first.byte_length,
    )
    assert first.artifact_id == second.artifact_id
    assert first.authorizes_mutation is False
    assert first.replay_authorized is False
    assert first.to_jsonable()["sha256"] == first.sha256


def test_artifact_rejects_non_fedlex_work() -> None:
    with pytest.raises(CHSourceContractError, match="non_fedlex_uri|unsupported_work_namespace"):
        _artifact(CHLanguage.DE, CHArtifactRole.CLASSIFIED_XML, work_uri="https://example.test/work")


def test_impact_inventory_accepts_only_source_complete_graph_facts() -> None:
    row = classify_impact(_impact())
    assert row.disposition is CHImpactDisposition.ACCEPTED_CANDIDATE
    assert row.findings == ()
    assert row.authorizes_mutation is False


def test_inventory_blocking_unknowns_override_nonblocking_scope_labels() -> None:
    row = classify_impact(_impact(impact_date=date(2022, 5, 29), historical=None))
    assert row.disposition is CHImpactDisposition.UNRESOLVED
    assert {finding.rule_id for finding in row.findings} >= {
        "ch_scope_before_2022_05_30",
        "ch_historical_flag_unresolved",
    }


def test_transition_identity_includes_source_artifact_ids() -> None:
    key = CHTransitionKey(_CC_WORK, _CC_VERSION, _DATE)
    first = assemble_transition_bundle(
        key=key,
        impact_witnesses=(_impact(),),
        affecting_publications=(),
        before_expressions=(
            CHLanguageArtifactSet(
                CHLanguage.DE,
                (_artifact(CHLanguage.DE, CHArtifactRole.CLASSIFIED_XML, suffix="first"),),
            ),
        ),
        after_expressions=(),
        source_expressions=(),
    )
    second = assemble_transition_bundle(
        key=key,
        impact_witnesses=(_impact(),),
        affecting_publications=(),
        before_expressions=(
            CHLanguageArtifactSet(
                CHLanguage.DE,
                (_artifact(CHLanguage.DE, CHArtifactRole.CLASSIFIED_XML, suffix="second"),),
            ),
        ),
        after_expressions=(),
        source_expressions=(),
    )
    assert first.bundle_id != second.bundle_id


@pytest.mark.parametrize(
    ("case", "disposition", "rule_id"),
    [
        (_ImpactCase(historical=None), CHImpactDisposition.UNRESOLVED, "ch_historical_flag_unresolved"),
        (_ImpactCase(information_source="https://fedlex.data.admin.ch/vocabulary/information-source/data-from-mutation"), CHImpactDisposition.UNSUPPORTED, "ch_information_source_not_legiconso"),
        (_ImpactCase(consolidated=None), CHImpactDisposition.SOURCE_SPARSE, "ch_resulting_consolidation_unresolved"),
        (_ImpactCase(impact_date=date(2022, 5, 29)), CHImpactDisposition.OUT_OF_SCOPE, "ch_scope_before_2022_05_30"),
    ],
)
def test_impact_inventory_never_drops_rejected_or_unresolved_rows(
    case: _ImpactCase,
    disposition: CHImpactDisposition,
    rule_id: str,
) -> None:
    row = classify_impact(
        _impact(
            historical=case.historical,
            information_source=case.information_source,
            impact_type=case.impact_type,
            consolidated=case.consolidated,
            subdivision=case.subdivision,
            impact_date=case.impact_date,
        )
    )
    assert row.witness.impact_id
    assert row.disposition is disposition
    assert rule_id in {finding.rule_id for finding in row.findings}
    assert row.to_jsonable()["impact_id"] == row.witness.impact_id


def test_transition_assembler_keeps_multilingual_gap_as_nonclaim() -> None:
    key = CHTransitionKey(_CC_WORK, _CC_VERSION, _DATE)
    de_before = CHLanguageArtifactSet(
        CHLanguage.DE,
        (_artifact(CHLanguage.DE, CHArtifactRole.CLASSIFIED_XML),),
    )
    bundle = assemble_transition_bundle(
        key=key,
        impact_witnesses=(_impact(),),
        affecting_publications=(_artifact(CHLanguage.DE, CHArtifactRole.OFFICIAL_XML, work_uri=_OC_WORK, source_role=CHSourceRole.OFFICIAL_COMPILATION_XML),),
        before_expressions=(de_before,),
        after_expressions=(),
        source_expressions=(),
    )
    assert bundle.source_complete is False
    assert "ch_after_expression_missing_de" in bundle.nonclaim_reasons
    assert bundle.replay_authorized is False


def test_transition_assembler_uses_enclosing_version_witness() -> None:
    key = CHTransitionKey(_CC_WORK, _CC_VERSION, _DATE)
    bundle = assemble_transition_bundle(
        key=key,
        impact_witnesses=(
            _impact(
                consolidated=f"{_CC_WORK}/art_61/20250401",
                resolved_consolidation=_CC_VERSION,
            ),
        ),
        affecting_publications=(),
        before_expressions=(),
        after_expressions=(),
        source_expressions=(),
    )
    assert "ch_resulting_consolidation_mismatch" not in bundle.nonclaim_reasons


def test_complete_transition_rejects_publication_from_unbound_source_work() -> None:
    with pytest.raises(CHSourceContractError, match="publication_work_mismatch"):
        _complete_bundle_for_subject_tests(
            publication_work="https://fedlex.data.admin.ch/eli/oc/2025/foreign"
        )


def test_complete_transition_rejects_expression_from_wrong_version_work() -> None:
    with pytest.raises(CHSourceContractError, match="before_expression_work_mismatch"):
        _complete_bundle_for_subject_tests(
            before_expression_work="https://fedlex.data.admin.ch/eli/cc/1984/other/20250101"
        )


@dataclass
class _Stored:
    body: bytes
    metadata: dict[str, str]


class _Archive:
    def __init__(self, existing: bytes | None = None) -> None:
        self.rows: dict[str, _Stored] = {}
        self.storage_classes: dict[str, str | None] = {}
        if existing is not None:
            self.rows["farchive://ch/de/official_xml/one"] = _Stored(existing, {})

    def get(self, locator: str, *, at: object | None = None) -> bytes | None:
        row = self.rows.get(locator)
        return row.body if row else None

    def store(
        self,
        locator: str,
        data: bytes,
        *,
        observed_at: object | None = None,
        storage_class: str | None = None,
        series_key: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str:
        self.rows[locator] = _Stored(data, metadata or {})
        self.storage_classes[locator] = storage_class
        return "sha256:archive"

    def close(self) -> None:
        return None


def test_source_dossier_retains_rendered_cowitness_without_xml_failure() -> None:
    html = b"<html><body>rendered witness</body></html>"
    rendered = CHArtifactWitness(
        work_uri=_OC_WORK,
        expression_uri=f"{_OC_WORK}/de",
        manifestation_uri=f"{_OC_WORK}/de/html",
        exemplar_uri=f"{_OC_WORK}/de/html/current",
        exemplar_relation=CHManifestationRelation.CURRENT,
        language=CHLanguage.DE,
        media_type="text/html",
        source_role=CHSourceRole.OFFICIAL_COMPILATION_RENDERED,
        artifact_role=CHArtifactRole.OFFICIAL_RENDERED,
        retrieved_at="2026-08-12T10:00:00+00:00",
        archive_locator="farchive://ch/test/rendered",
        sha256="sha256:" + hashlib.sha256(html).hexdigest(),
        byte_length=len(html),
    )
    bundle = CHTransitionBundle(
        key=CHTransitionKey(_CC_WORK, _CC_VERSION, _DATE),
        impact_witnesses=(_impact(),),
        affecting_publications=(rendered,),
        before_expressions=(),
        after_expressions=(),
        source_expressions=(),
        source_complete=False,
        nonclaim_reasons=("test_source_incomplete",),
    )
    archive = _Archive()
    archive.rows[rendered.archive_locator] = _Stored(html, {})
    dossier = build_source_dossier(bundle, archive)
    assert "ch.source.xml_unreadable" not in {finding.rule_id for finding in dossier.findings}
    retained = next(item for item in dossier.artifacts if item.record.artifact_id == rendered.artifact_id)
    assert retained.document is None
    assert "ch.source.rendered_cowitness_retained" in retained.finding_ids
    strict = evaluate_strict_profile(dossier)
    assert strict.status is CHStrictGateStatus.BLOCKED
    assert "ch.strict.policy_cells_missing" in strict.blocking_residual_ids


class _Transport:
    def __init__(self, response: CHHttpResponse) -> None:
        self.response = response
        self.calls: list[tuple[str, str, float]] = []

    def get(self, url: str, *, accept: str, timeout_s: float) -> CHHttpResponse:
        self.calls.append((url, accept, timeout_s))
        return self.response


def _request() -> CHArtifactAcquisitionRequest:
    return CHArtifactAcquisitionRequest(
        work_uri=_OC_WORK,
        expression_uri=f"{_OC_WORK}/de",
        manifestation_uri=f"{_OC_WORK}/de/xml",
        exemplar_uri=f"{_OC_WORK}/de/xml/file",
        exemplar_relation=CHManifestationRelation.CURRENT,
        language=CHLanguage.DE,
        source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
        artifact_role=CHArtifactRole.OFFICIAL_XML,
        archive_locator="farchive://ch/de/official_xml/one",
        accept="application/xml",
        expected_media_type="application/xml",
        storage_class="xml",
    )


def test_storage_class_is_format_shaped_and_derived_from_media_type() -> None:
    assert storage_class_for_media_type("application/xml; charset=utf-8") == "xml"
    assert storage_class_for_media_type("application/pdf") == "pdf"
    assert storage_class_for_media_type("text/html") == "html"
    assert storage_class_for_media_type("application/sparql-results+json") == "json"
    request = CHArtifactAcquisitionRequest(
        work_uri=_OC_WORK,
        expression_uri=f"{_OC_WORK}/de",
        manifestation_uri=f"{_OC_WORK}/de/xml",
        exemplar_uri=f"{_OC_WORK}/de/xml/file",
        exemplar_relation=CHManifestationRelation.CURRENT,
        language=CHLanguage.DE,
        source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
        artifact_role=CHArtifactRole.OFFICIAL_XML,
        archive_locator="farchive://ch/de/official_xml/derived-class",
        accept="application/xml",
        expected_media_type="application/xml",
    )
    assert request.storage_class == CHStorageClass.XML.value


def test_storage_class_rejects_unknown_media_type_without_explicit_override() -> None:
    with pytest.raises(CHSourceContractError, match="storage_class_unmapped_media_type"):
        storage_class_for_media_type("application/x-lawvm-unknown")


def test_acquisition_archives_exact_bytes_and_cache_hits() -> None:
    archive = _Archive()
    transport = _Transport(CHHttpResponse(200, b"<doc/>", (("Content-Type", "application/xml"),)))
    first = acquire_artifact(
        archive,
        _request(),
        transport=transport,
        retrieved_at="2026-08-11T10:00:00+00:00",
    )
    second = acquire_artifact(
        archive,
        _request(),
        transport=transport,
        retrieved_at="2026-08-12T10:00:00+00:00",
    )
    assert first.status is CHAcquisitionStatus.STORED
    assert second.status is CHAcquisitionStatus.ALREADY_PRESENT
    assert first.artifact is not None and second.artifact is not None
    assert first.artifact.sha256 == second.artifact.sha256
    assert archive.rows[_request().archive_locator].body == b"<doc/>"


def test_acquisition_refuses_archive_locator_byte_conflict() -> None:
    archive = _Archive(existing=b"old")
    transport = _Transport(CHHttpResponse(200, b"new", (("Content-Type", "application/xml"),)))
    result = acquire_artifact(archive, _request(), transport=transport)
    assert result.status is CHAcquisitionStatus.FAILED
    assert result.diagnostic is not None
    assert result.diagnostic.rule_id == "ch_manifestation_revision_ambiguous"
    assert archive.rows[_request().archive_locator].body == b"old"


def test_acquisition_http_failure_is_typed() -> None:
    result = acquire_artifact(
        _Archive(),
        _request(),
        transport=_Transport(CHHttpResponse(404, b"missing")),
    )
    assert result.status is CHAcquisitionStatus.FAILED
    assert result.diagnostic is not None
    assert result.diagnostic.rule_id == "ch_missing_public_xml"
    assert result.diagnostic.blocking is True


def test_acquisition_rejects_unexpected_media_type() -> None:
    result = acquire_artifact(
        _Archive(),
        _request(),
        transport=_Transport(CHHttpResponse(200, b"%PDF", (("Content-Type", "application/pdf"),))),
    )
    assert result.status is CHAcquisitionStatus.FAILED
    assert result.diagnostic is not None
    assert result.diagnostic.rule_id == "ch_manifestation_media_type_mismatch"


def test_sparql_url_is_encoded_and_source_endpoint_is_explicit() -> None:
    url = build_sparql_url("SELECT * WHERE { ?s ?p ?o }")
    assert url.startswith("https://fedlex.data.admin.ch/sparqlendpoint?")
    assert "application%2Fsparql-results%2Bjson" in url
    assert "SELECT+%2A+WHERE" in url


def test_raw_sparql_snapshot_is_archived_and_conflicts_are_not_overwritten() -> None:
    archive = _Archive()
    response = CHHttpResponse(200, b'{"results": {}}', (("Content-Type", "application/json"),))
    digest = archive_sparql_snapshot(
        archive,
        locator="farchive://ch/sparql/epoch-1",
        query="SELECT * WHERE { ?s ?p ?o }",
        response=response,
    )
    assert digest.startswith("sha256:")
    assert archive.rows["farchive://ch/sparql/epoch-1"].body == response.body
    assert archive.storage_classes["farchive://ch/sparql/epoch-1"] == "json"
    assert archive.rows["farchive://ch/sparql/epoch-1"].metadata["query"].startswith("SELECT")
    with pytest.raises(CHSourceContractError, match="sparql_locator_byte_conflict"):
        archive_sparql_snapshot(
            archive,
            locator="farchive://ch/sparql/epoch-1",
            query="SELECT * WHERE { ?s ?p ?o }",
            response=CHHttpResponse(200, b"different"),
        )
