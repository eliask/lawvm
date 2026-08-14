from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import pytest

from lawvm.switzerland.acquisition import CHAcquisitionStatus, CHHttpResponse
from lawvm.switzerland.corpus_acquisition import (
    CHAcquisitionParseError,
    CHArtifactRole,
    CHArtifactWitness,
    CHAcquisitionFrontierState,
    CHAcquisitionLane,
    CHAcquisitionOptions,
    CHCorpusAcquisition,
    CH_DEFAULT_REQUEST_BUDGET,
    CHConsolidationVersion,
    CHLanguage,
    CHManifestationRelation,
    CHRenderedFormat,
    CHSourceRole,
    _ManifestationCandidate,
    _parse_rows,
    _bool_literal,
    _query_hash,
    _uri_locator,
    run_acquisition,
)


@dataclass
class _Stored:
    body: bytes


class _Archive:
    def __init__(self) -> None:
        self.rows: dict[str, _Stored] = {}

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
        self.rows[locator] = _Stored(data)
        return "sha256:archive"

    def close(self) -> None:
        return None


class _Transport:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.calls: list[str] = []

    def get(self, url: str, *, accept: str, timeout_s: float) -> CHHttpResponse:
        self.calls.append(url)
        return CHHttpResponse(
            status_code=200,
            body=self.body,
            headers=(("Content-Type", "application/sparql-results+json"),),
            content_type="application/sparql-results+json",
        )


class _ArtifactTransport:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def get(self, url: str, *, accept: str, timeout_s: float) -> CHHttpResponse:
        del url, accept, timeout_s
        return CHHttpResponse(
            status_code=200,
            body=self.body,
            headers=(("Content-Type", "application/xml"),),
            content_type="application/xml",
        )


class _InterruptTransport:
    def get(self, url: str, *, accept: str, timeout_s: float) -> CHHttpResponse:
        raise KeyboardInterrupt


class _PartialImpactStop(CHCorpusAcquisition):
    """Interrupt after one in-memory impact so the stop checkpoint is observable."""

    def _run_lane(self, lane: CHAcquisitionLane) -> None:
        del lane
        rows = _parse_rows(_impact_body())
        self._impacts.append(self._impact_from_row(rows[0], "farchive://ch/test/partial-impact"))
        raise KeyboardInterrupt


def _impact_body() -> bytes:
    target = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    source = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    payload = {
        "head": {"vars": ["impact", "sourceNode", "sourceWork", "targetNode", "targetWork", "effective", "impactType", "informationSource", "consolidatedBy", "historical"]},
        "results": {
            "bindings": [
                {
                    "impact": {"type": "uri", "value": f"{source}/legal-analysis/LegalResourceImpact/1"},
                    "sourceNode": {"type": "uri", "value": f"{source}/article/1"},
                    "sourceWork": {"type": "uri", "value": source},
                    "targetNode": {"type": "uri", "value": f"{target}/art_61"},
                    "targetWork": {"type": "uri", "value": target},
                    "effective": {"type": "typed-literal", "value": "2025-04-01"},
                    "impactType": {"type": "uri", "value": "https://fedlex.data.admin.ch/vocabulary/impact-type/1"},
                    "informationSource": {"type": "uri", "value": "https://fedlex.data.admin.ch/vocabulary/information-source/data-from-legiconso"},
                    "consolidatedBy": {"type": "uri", "value": f"{target}/20250401"},
                    "historical": {"type": "typed-literal", "value": "0"},
                }
            ]
        },
    }
    return json.dumps(payload).encode("utf-8")


def _vocabulary_body() -> bytes:
    scheme = "https://fedlex.data.admin.ch/vocabulary/consultation-stage"
    rows = []
    for concept, labels in (
        (
            f"{scheme}/100",
            (("it", "Fase di pianificazione"), ("fr", "Phase de planification"), ("de", "Planungsphase")),
        ),
        (f"{scheme}/110", (("it", "Pianificazione in preparazione"),)),
    ):
        for language, label in labels:
            rows.append(
                {
                    "scheme": {"type": "uri", "value": scheme},
                    "concept": {"type": "uri", "value": concept},
                    "label": {"type": "literal", "xml:lang": language, "value": label},
                }
            )
    return json.dumps({"head": {"vars": ["scheme", "concept", "label"]}, "results": {"bindings": rows}}).encode("utf-8")


def _version_body(
    version_uri: str,
    *,
    published: tuple[str, ...] = ("2022-08-17",),
) -> bytes:
    rows = []
    for publication in published:
        row = {
            "version": {"type": "uri", "value": version_uri},
            "applicableFrom": {"type": "typed-literal", "value": "2023-01-01"},
            "applicableThrough": {"type": "typed-literal", "value": "2024-06-30"},
        }
        row["published"] = {"type": "typed-literal", "value": publication}
        rows.append(row)
    return json.dumps(
        {
            "head": {
                "vars": ["version", "applicableFrom", "applicableThrough", "published"]
            },
            "results": {"bindings": rows},
        }
    ).encode("utf-8")


def _version_batch_body(rows: tuple[tuple[str, str, str], ...]) -> bytes:
    bindings = []
    for abstract, version, publication in rows:
        bindings.append(
            {
                "abstract": {"type": "uri", "value": abstract},
                "version": {"type": "uri", "value": version},
                "applicableFrom": {"type": "typed-literal", "value": "2025-04-01"},
                "applicableThrough": {"type": "typed-literal", "value": "2025-12-31"},
                "published": {"type": "typed-literal", "value": publication},
            }
        )
    return json.dumps(
        {
            "head": {
                "vars": [
                    "abstract",
                    "version",
                    "applicableFrom",
                    "applicableThrough",
                    "published",
                ]
            },
            "results": {"bindings": bindings},
        }
    ).encode("utf-8")


def test_historical_integer_literal_is_typed_false() -> None:
    assert _bool_literal("0") is False
    assert _bool_literal("1") is True
    assert _bool_literal("unknown") is None


def test_resulting_version_query_is_exact_and_bounded() -> None:
    first = "https://fedlex.data.admin.ch/eli/cc/2022/491/20250101"
    second = "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122/20250401"
    query = CHCorpusAcquisition._resulting_version_query((first, second))
    assert f"VALUES ?version {{ <{first}> <{second}> }}" in query
    assert "dateApplicability" in query
    with pytest.raises(CHAcquisitionParseError, match="non-Classified-Compilation"):
        CHCorpusAcquisition._resulting_version_query(("https://fedlex.example/not-cc",))


def test_version_query_batch_is_exact_and_bounded() -> None:
    first = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    second = "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"
    query = CHCorpusAcquisition._version_query_batch((first, second))
    assert f"VALUES ?abstract {{ <{first}> <{second}> }}" in query
    assert "SELECT ?abstract ?version" in query
    assert "?version jolux:isMemberOf ?abstract" in query
    with pytest.raises(CHAcquisitionParseError, match="non-Classified-Compilation"):
        CHCorpusAcquisition._version_query_batch(("https://fedlex.example/not-cc",))


def test_batched_version_rows_preserve_abstract_ownership(tmp_path) -> None:
    first = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    second = "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"
    transport = _Transport(
        _version_batch_body(
            (
                (first, f"{first}/20250401", "2025-03-01"),
                (second, f"{second}/20250401", "2025-03-02"),
            )
        )
    )
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VERSIONS,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=transport,
    )
    runner._target_abstract_uris.update((first, second))

    summary = runner.run()

    assert summary.versions == 2
    assert len(transport.calls) == 1
    assert "VALUES+%3Fabstract" in transport.calls[0]
    assert "ch_version_binding_ambiguous" not in (
        tmp_path / "acquisition_diagnostics.jsonl"
    ).read_text(encoding="utf-8")


def test_batched_version_cross_abstract_collision_remains_unresolved(tmp_path) -> None:
    first = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    second = "https://fedlex.data.admin.ch/eli/cc/1984/1122_1122_1122"
    shared_version = f"{first}/20250401"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VERSIONS,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(
            _version_batch_body(
                (
                    (first, shared_version, "2025-03-01"),
                    (second, shared_version, "2025-03-01"),
                )
            )
        ),
    )
    runner._target_abstract_uris.update((first, second))

    summary = runner.run()

    assert summary.versions == 0
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_version_binding_ambiguous" in diagnostics
    assert (tmp_path / "consolidation_versions.jsonl").read_text(encoding="utf-8") == ""


def test_cached_manifestation_witness_reused_only_when_archive_digest_matches(tmp_path) -> None:
    work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    expression = f"{work}/de"
    manifestation = f"{expression}/xml"
    exemplar = f"{manifestation}/fedlex.xml"
    archive_locator = "farchive://ch/test/cached.xml"
    payload = b"<akomaNtoso />"
    archive = _Archive()
    archive.store(archive_locator, payload)
    witness = CHArtifactWitness(
        work_uri=work,
        expression_uri=expression,
        manifestation_uri=manifestation,
        exemplar_uri=exemplar,
        exemplar_relation=CHManifestationRelation.CURRENT,
        language=CHLanguage.DE,
        media_type="application/xml",
        source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
        artifact_role=CHArtifactRole.OFFICIAL_XML,
        retrieved_at="2026-08-13T10:00:00+00:00",
        archive_locator=archive_locator,
        sha256="sha256:" + hashlib.sha256(payload).hexdigest(),
        byte_length=len(payload),
    )
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=archive,
        transport=_InterruptTransport(),
    )
    runner._impacts.append(runner._impact_from_row(_parse_rows(_impact_body())[0], "farchive://ch/test/impact"))
    runner._source_artifacts[work] = [witness]
    candidate = _ManifestationCandidate(
        work_uri=work,
        expression_uri=expression,
        language=CHLanguage.DE,
        manifestation_uri=manifestation,
        format_name="https://fedlex.data.admin.ch/vocabulary/user-format/xml",
        exemplar_uri=exemplar,
        relation=CHManifestationRelation.CURRENT,
    )

    result = runner._acquire_candidate(
        candidate,
        artifact_role=CHArtifactRole.OFFICIAL_XML,
        classified=False,
    )

    assert result is not None
    assert result.status is CHAcquisitionStatus.ALREADY_PRESENT
    assert len(runner._dirty_transition_subjects) == 1
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_manifestation_cached_witness_reused" in diagnostics


def test_cached_manifestation_digest_mismatch_uses_revision_guard(tmp_path) -> None:
    work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    expression = f"{work}/de"
    manifestation = f"{expression}/xml"
    exemplar = f"{manifestation}/fedlex.xml"
    archive_locator = _uri_locator("artifact", exemplar)
    stale_payload = b"<stale />"
    fresh_payload = b"<fresh />"
    archive = _Archive()
    archive.store(archive_locator, stale_payload)
    witness = CHArtifactWitness(
        work_uri=work,
        expression_uri=expression,
        manifestation_uri=manifestation,
        exemplar_uri=exemplar,
        exemplar_relation=CHManifestationRelation.CURRENT,
        language=CHLanguage.DE,
        media_type="application/xml",
        source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
        artifact_role=CHArtifactRole.OFFICIAL_XML,
        retrieved_at="2026-08-13T10:00:00+00:00",
        archive_locator=archive_locator,
        sha256="sha256:" + hashlib.sha256(fresh_payload).hexdigest(),
        byte_length=len(fresh_payload),
    )
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=archive,
        transport=_ArtifactTransport(fresh_payload),
    )
    runner._source_artifacts[work] = [witness]
    candidate = _ManifestationCandidate(
        work_uri=work,
        expression_uri=expression,
        language=CHLanguage.DE,
        manifestation_uri=manifestation,
        format_name="https://fedlex.data.admin.ch/vocabulary/user-format/xml",
        exemplar_uri=exemplar,
        relation=CHManifestationRelation.CURRENT,
    )

    result = runner._acquire_candidate(
        candidate,
        artifact_role=CHArtifactRole.OFFICIAL_XML,
        classified=False,
    )

    assert result is not None
    assert result.status is CHAcquisitionStatus.FAILED
    assert result.diagnostic is not None
    assert result.diagnostic.rule_id == "ch_manifestation_revision_ambiguous"


def test_resulting_version_closure_admits_exact_singleton(tmp_path) -> None:
    abstract = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    version = f"{abstract}/20250101"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VERSIONS,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(_version_body(version)),
    )
    runner._resulting_consolidation_uris.add(version)
    runner._resulting_consolidation_abstracts[version] = {abstract}
    summary = runner.run()
    assert summary.versions == 1
    rows = (tmp_path / "consolidation_versions.jsonl").read_text(encoding="utf-8")
    assert version in rows
    assert "ch_source_version_binding_unresolved" not in (
        tmp_path / "acquisition_diagnostics.jsonl"
    ).read_text(encoding="utf-8")


def test_resulting_version_closure_preserves_conflicting_publication_rows(tmp_path) -> None:
    abstract = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    version = f"{abstract}/20250101"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VERSIONS,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(
            _version_body(version, published=("2022-08-17", "2023-01-12"))
        ),
    )
    runner._resulting_consolidation_uris.add(version)
    runner._resulting_consolidation_abstracts[version] = {abstract}
    summary = runner.run()
    assert summary.versions == 0
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_version_binding_ambiguous" in diagnostics
    assert "exact resulting version returned no applicability row" not in diagnostics


def test_persisted_exact_version_ambiguity_is_not_requeried_on_resume(tmp_path) -> None:
    abstract = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    version = f"{abstract}/20250101"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._resulting_consolidation_uris.add(version)
    runner._emit_diagnostic(
        rule_id="ch_version_binding_ambiguous",
        reason="one version URI has conflicting applicability/publication bindings",
        locator="farchive://ch/test/versions",
        url=version,
        blocking=True,
    )

    assert runner._pending_resulting_version_uris() == ()


def test_runner_conserves_impact_and_emits_nonclaim(tmp_path) -> None:
    archive = _Archive()
    transport = _Transport(_impact_body())
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            limit=1,
            delay_seconds=0,
            request_budget=2,
            max_retries=0,
        ),
        archive=archive,
        transport=transport,
    )
    assert summary.impacts == 1
    assert summary.inventory_rows == 1
    assert summary.replay_authorized is False
    assert summary.stopped_reason == "limit_reached"
    assert len(transport.calls) == 1
    assert (tmp_path / "impact_witnesses.jsonl").read_text(encoding="utf-8").count("\n") == 1
    assert (tmp_path / "findings.jsonl").read_text(encoding="utf-8").count("\n") >= 1
    state = json.loads((tmp_path / "acquisition_frontier_state.json").read_text(encoding="utf-8"))
    assert state["hydration_blocked"] is False


def test_resume_hydrates_rows_without_duplicate_inventory_or_bundle_counts(tmp_path) -> None:
    first = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            limit=1,
            delay_seconds=0,
            request_budget=2,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    second = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            limit=1,
            delay_seconds=0,
            request_budget=2,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    assert first.impacts == 1
    assert second.impacts == 1
    assert second.inventory_rows == 1
    assert (tmp_path / "impact_witnesses.jsonl").read_text(encoding="utf-8").count("\n") == 1
    assert (tmp_path / "inventory_rows.jsonl").read_text(encoding="utf-8").count("\n") == 1


def test_malformed_persisted_manifest_blocks_resume_with_typed_diagnostic(tmp_path) -> None:
    (tmp_path / "artifact_manifest.jsonl").write_text(
        json.dumps(
            {
                "schema": "lawvm.ch.artifact_witness.v0",
                "artifact_id": "sha256:bad",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.ONTOLOGY,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    assert summary.stopped_reason == "manifest_hydration_blocked"
    state = json.loads((tmp_path / "acquisition_frontier_state.json").read_text(encoding="utf-8"))
    assert state["hydration_blocked"] is True
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_manifest_artifact_unreadable" in diagnostics


def test_malformed_hydration_checkpoint_is_typed_and_replaced(tmp_path) -> None:
    (tmp_path / "acquisition_frontier_state.json").write_text(
        json.dumps(
            {
                "schema": "lawvm.ch.acquisition_frontier_state.v0",
                "epoch": "20260812T000000Z",
                "requests_consumed": 0,
                "hydration_blocked": "unknown",
            }
        ),
        encoding="utf-8",
    )
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.ONTOLOGY,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    assert summary.stopped_reason == "complete"
    state = json.loads((tmp_path / "acquisition_frontier_state.json").read_text(encoding="utf-8"))
    assert state["hydration_blocked"] is False
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_frontier_checkpoint_invalid" in diagnostics


def test_impact_rows_merge_multilingual_labels_deterministically(tmp_path) -> None:
    payload = json.loads(_impact_body())
    row = payload["results"]["bindings"][0]
    row["impactTypeLabelDe"] = {
        "type": "literal",
        "xml:lang": "de",
        "value": "Änderung",
    }
    duplicate = json.loads(json.dumps(row))
    duplicate.pop("impactTypeLabelDe")
    duplicate["impactTypeLabelFr"] = {
        "type": "literal",
        "xml:lang": "fr",
        "value": "Modification",
    }
    payload["results"]["bindings"].append(duplicate)
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            limit=1,
            delay_seconds=0,
            request_budget=2,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(json.dumps(payload).encode("utf-8")),
    )
    assert summary.impacts == 1
    witness = json.loads((tmp_path / "impact_witnesses.jsonl").read_text(encoding="utf-8"))
    assert witness["impact_type_label"] == "Änderung"
    assert witness["impact_type_labels"] == [
        {"language": "de", "label": "Änderung"},
        {"language": "fr", "label": "Modification"},
    ]


def test_empty_optional_impact_label_is_absent_with_named_receipt(tmp_path) -> None:
    payload = json.loads(_impact_body())
    payload["results"]["bindings"][0]["targetSubdivisionLabel"] = {
        "type": "literal",
        "value": "",
    }
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            limit=1,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(json.dumps(payload).encode("utf-8")),
    )
    assert summary.impacts == 1
    row = json.loads((tmp_path / "impact_witnesses.jsonl").read_text(encoding="utf-8"))
    assert row["target_subdivision_label"] is None
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_impact_empty_optional_binding" in diagnostics


def test_new_impact_reopens_completed_dependent_lanes(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            limit=1,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    runner._state = replace(
        runner._state,
        completed_lanes=(CHAcquisitionLane.MANIFESTATIONS.value, CHAcquisitionLane.VERSIONS.value),
    )
    summary = runner.run()
    assert summary.completed_lanes == (CHAcquisitionLane.IMPACTS.value,)
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert diagnostics.count("ch_lane_reopened_for_new_work") == 2


def test_impact_merge_rejects_conflicting_legacy_label_projection(tmp_path) -> None:
    payload = json.loads(_impact_body())
    first = payload["results"]["bindings"][0]
    second = json.loads(json.dumps(first))
    first["impactTypeLabel"] = {"type": "literal", "value": "legacy-one"}
    second["impactTypeLabel"] = {"type": "literal", "value": "legacy-two"}
    rows = _parse_rows(
        json.dumps({"head": payload["head"], "results": {"bindings": [first, second]}}).encode()
    )
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    witnesses = tuple(runner._impact_from_row(row, "farchive://ch/test") for row in rows)
    with pytest.raises(CHAcquisitionParseError, match="conflicting legacy"):
        runner._merge_impact_witnesses(witnesses)


def test_impact_identity_is_stable_across_resolution_and_language_enrichment(tmp_path) -> None:
    payload = json.loads(_impact_body())
    row = _parse_rows(json.dumps(payload).encode())[0]
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    base = runner._impact_from_row(row, "farchive://ch/test")
    enriched = replace(
        base,
        resolved_consolidation_uri=base.consolidated_by_uri,
        impact_type_labels=(("de", "Änderung"), ("fr", "Modification")),
    )
    assert enriched.impact_id == base.impact_id


def test_resume_accepts_legacy_enriched_impact_identity_with_crosswalk(tmp_path) -> None:
    payload = json.loads(_impact_body())
    row = _parse_rows(json.dumps(payload).encode())[0]
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    base = runner._impact_from_row(row, "farchive://ch/test")
    enriched = replace(
        base,
        resolved_consolidation_uri=base.consolidated_by_uri,
        impact_type_labels=(("de", "Änderung"),),
    )
    legacy = enriched.to_jsonable()
    legacy["impact_id"] = enriched.legacy_impact_id
    (tmp_path / "impact_witnesses.jsonl").write_text(
        json.dumps(legacy) + "\n",
        encoding="utf-8",
    )
    transport = _Transport(_impact_body())
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            limit=1,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=transport,
    )
    assert summary.stopped_reason == "limit_reached"
    assert len(transport.calls) == 1
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_manifest_impact_identity_crosswalk" in diagnostics


def test_vocabulary_multilingual_labels_advance_one_cursor(tmp_path) -> None:
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VOCABULARIES,
            batch_size=100,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(_vocabulary_body()),
    )
    assert summary.vocabulary_concepts == 4
    assert summary.completed_lanes == ("vocabularies",)
    assert summary.stopped_reason == "complete"
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_vocabulary_cursor_stalled" not in diagnostics


def test_vocabulary_cursor_sort_matches_joined_key_at_numeric_prefix_boundary(tmp_path) -> None:
    scheme = "https://fedlex.data.admin.ch/vocabulary/eutext-subject-theme"
    rows = []
    for concept, labels in (
        (f"{scheme}/10", (("de", "Zinsbesteuerung"),)),
        (f"{scheme}/1", (("de", "Forschung"), ("fr", "Recherche"), ("it", "Ricerca"))),
    ):
        for language, label in labels:
            rows.append(
                {
                    "scheme": {"type": "uri", "value": scheme},
                    "concept": {"type": "uri", "value": concept},
                    "notation": {"type": "literal", "value": concept.rsplit("/", 1)[1]},
                    "label": {"type": "literal", "xml:lang": language, "value": label},
                }
            )
    body = json.dumps(
        {"head": {"vars": ["scheme", "concept", "notation", "label"]}, "results": {"bindings": rows}}
    ).encode("utf-8")
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VOCABULARIES,
            batch_size=100,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(body),
    )
    assert summary.vocabulary_concepts == 4
    assert summary.stopped_reason == "complete"
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_vocabulary_cursor_order_regressed" not in diagnostics


def test_vocabulary_label_whitespace_is_named_and_normalized(tmp_path) -> None:
    scheme = "https://fedlex.data.admin.ch/vocabulary/legal-subject-theme-de"
    body = json.dumps(
        {
            "head": {"vars": ["scheme", "concept", "notation", "label"]},
            "results": {
                "bindings": [
                    {
                        "scheme": {"type": "uri", "value": scheme},
                        "concept": {"type": "uri", "value": f"{scheme}/23942"},
                        "notation": {"type": "literal", "value": "23942"},
                        "label": {
                            "type": "literal",
                            "xml:lang": "de",
                            "value": " bei Übertretung von Verkehrsvorschriften",
                        },
                    }
                ]
            },
        }
    ).encode("utf-8")
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VOCABULARIES,
            batch_size=100,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(body),
    )
    assert summary.stopped_reason == "complete"
    row = json.loads((tmp_path / "vocabulary_concepts.jsonl").read_text(encoding="utf-8"))
    assert row["label"] == "bei Übertretung von Verkehrsvorschriften"
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_vocabulary_label_whitespace_normalized" in diagnostics


def test_vocabulary_query_orders_the_complete_multilingual_cursor_key(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_vocabulary_body()),
    )

    first_page = runner._vocabulary_query("", 10)
    resumed_page = runner._vocabulary_query(
        "https://fedlex.data.admin.ch/vocabulary/consultation-stage|"
        "https://fedlex.data.admin.ch/vocabulary/consultation-stage/100|||de|Planungsphase",
        10,
    )

    for query in (first_page, resumed_page):
        assert "SELECT DISTINCT ?scheme ?concept ?notation ?label" in query
        assert query.count("AS ?rowKey") == 1
        assert "ORDER BY ?rowKey" in query
        assert "ORDER BY STR(?scheme) STR(?concept)" not in query
    assert 'FILTER(?rowKey > "https://fedlex.data.admin.ch/vocabulary/consultation-stage|' in resumed_page


def test_request_budget_is_per_invocation_when_resuming(tmp_path) -> None:
    first_transport = _Transport(_vocabulary_body())
    first = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VOCABULARIES,
            batch_size=2,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=first_transport,
    )
    assert first.stopped_reason == "request_budget_exhausted"
    assert len(first_transport.calls) == 1

    second_transport = _Transport(
        json.dumps(
            {"head": {"vars": ["scheme", "concept", "label"]}, "results": {"bindings": []}}
        ).encode("utf-8")
    )
    second = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VOCABULARIES,
            batch_size=2,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=second_transport,
    )
    assert len(second_transport.calls) == 1
    assert second.stopped_reason == "complete"


def test_default_request_budget_is_million() -> None:
    options = CHAcquisitionOptions(db_path=None, manifest_dir=Path("."), delay_seconds=0)
    assert options.request_budget == CH_DEFAULT_REQUEST_BUDGET == 1_000_000


def test_query_response_conflict_is_preserved_as_revision_and_frontier_continues(tmp_path) -> None:
    archive = _Archive()
    transport = _Transport(b'{"results": {"bindings": [{"revision": true}]}}')
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.MANIFESTATIONS,
            delay_seconds=0,
            max_retries=0,
        ),
        archive=archive,
        transport=transport,
    )
    query = "SELECT * WHERE { ?s ?p ?o }"
    canonical = (
        f"farchive://ch/sparql/{runner._state.epoch}/manifestations/"
        f"{_query_hash(query)}/attempt-0.json"
    )
    archive.store(canonical, b'{"results": {"bindings": []}}')

    result = runner._request_query(
        lane=CHAcquisitionLane.MANIFESTATIONS,
        query=query,
        source_role=CHSourceRole.IMPACT_GRAPH,
        page=0,
    )

    assert result is not None
    assert result.snapshot.archive_locator != canonical
    assert "-revision-" in result.snapshot.archive_locator
    assert archive.get(canonical) == b'{"results": {"bindings": []}}'
    assert archive.get(result.snapshot.archive_locator) == transport.body
    assert runner._stop_reason == ""
    assert any(item.rule_id == "ch_sparql_snapshot_revision" for item in runner._diagnostics)


def test_active_run_clears_prior_stop_marker_before_checkpointing(tmp_path) -> None:
    state = CHAcquisitionFrontierState(epoch="20260812T000000Z", stopped_reason="complete")
    (tmp_path / "acquisition_frontier_state.json").write_text(
        json.dumps(state.to_jsonable()),
        encoding="utf-8",
    )

    class _ObservedAcquisition(CHCorpusAcquisition):
        def __init__(self, *args, **kwargs):
            self.observed_stop_markers: list[str] = []
            super().__init__(*args, **kwargs)

        def _checkpoint(self) -> None:
            self.observed_stop_markers.append(self._state.stopped_reason)
            super()._checkpoint()

    ontology_body = json.dumps(
        {
            "head": {"vars": ["subject", "predicate", "object"]},
            "results": {
                "bindings": [
                    {
                        "subject": {"type": "uri", "value": "http://example/subject"},
                        "predicate": {"type": "uri", "value": "http://example/predicate"},
                        "object": {"type": "uri", "value": "http://example/object"},
                    }
                ]
            },
        }
    ).encode()
    runner = _ObservedAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.ONTOLOGY,
            request_budget=1,
            delay_seconds=0,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(ontology_body),
    )
    summary = runner.run()
    assert summary.stopped_reason == "complete"
    assert runner.observed_stop_markers[0] == ""


def test_operator_stop_is_a_resumable_receipt(tmp_path) -> None:
    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.ONTOLOGY,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_InterruptTransport(),
    )
    assert summary.stopped_reason == "operator_stopped"
    state = json.loads((tmp_path / "acquisition_frontier_state.json").read_text(encoding="utf-8"))
    assert state["stopped_reason"] == "operator_stopped"
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_acquisition_operator_stop" in diagnostics


def test_duplicate_diagnostic_receipt_is_not_reappended(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._emit_diagnostic(
        rule_id="ch_test_diagnostic_dedup",
        reason="same typed receipt",
        locator="farchive://ch/test/diagnostic",
        url="https://fedlex.data.admin.ch/sparqlendpoint",
    )
    runner._emit_diagnostic(
        rule_id="ch_test_diagnostic_dedup",
        reason="same typed receipt",
        locator="farchive://ch/test/diagnostic",
        url="https://fedlex.data.admin.ch/sparqlendpoint",
    )

    rows = [
        line
        for line in (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8").splitlines()
        if "ch_test_diagnostic_dedup" in line
    ]
    assert len(rows) == 1


def test_diagnostic_reason_boundary_trims_source_excerpt_whitespace(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._emit_diagnostic(
        rule_id="ch_test_diagnostic_reason_boundary",
        reason="source witness ends in whitespace \n",
        locator="farchive://ch/test/diagnostic-boundary",
        url="https://fedlex.data.admin.ch/sparqlendpoint",
    )

    row = json.loads(
        (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8").strip()
    )
    assert row["reason"] == "source witness ends in whitespace"


def test_operator_stop_assembles_partial_transition_ledger(tmp_path) -> None:
    runner = _PartialImpactStop(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )

    summary = runner.run()

    assert summary.stopped_reason == "operator_stopped"
    rows = [
        json.loads(line)
        for line in (tmp_path / "transition_bundles.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(rows) == 1
    assert rows[0]["source_complete"] is False
    assert rows[0]["authorizes_mutation"] is False
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_partial_bundle_checkpoint" in diagnostics


def test_bundle_assembly_retains_duplicate_artifact_witness_as_typed_blocker(tmp_path) -> None:
    target = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    source = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    impact = runner._impact_from_row(
        _parse_rows(_impact_body())[0], "farchive://ch/test/impact"
    )
    before = CHConsolidationVersion(
        version_uri=f"{target}/20250101",
        abstract_uri=target,
        applicable_from=date(2025, 1, 1),
        applicable_through=date(2025, 3, 31),
        published=date(2025, 1, 1),
        expression_artifact_ids=(),
    )
    after = CHConsolidationVersion(
        version_uri=f"{target}/20250401",
        abstract_uri=target,
        applicable_from=date(2025, 4, 1),
        applicable_through=None,
        published=date(2025, 3, 1),
        expression_artifact_ids=(),
    )
    runner._impacts.append(impact)
    runner._store_version(before)
    runner._store_version(after)
    duplicate_artifacts = tuple(
        CHArtifactWitness(
            work_uri=source,
            expression_uri=f"{source}/de",
            manifestation_uri=f"{source}/de/xml",
            exemplar_uri=f"{source}/de/xml/{suffix}",
            exemplar_relation=CHManifestationRelation.CURRENT,
            language=CHLanguage.DE,
            media_type="application/xml",
            source_role=CHSourceRole.OFFICIAL_COMPILATION_XML,
            artifact_role=CHArtifactRole.OFFICIAL_XML,
            retrieved_at="2026-08-13T10:00:00+00:00",
            archive_locator=f"farchive://ch/test/source/{suffix}",
            sha256="sha256:" + (suffix * 64),
            byte_length=10,
        )
        for suffix in ("a", "b")
    )
    runner._source_artifacts[source] = list(duplicate_artifacts)

    runner._assemble_bundles()

    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_manifestation_artifact_ambiguous" in diagnostics
    assert not (tmp_path / "transition_bundles.jsonl").exists()


def test_resume_marks_incomplete_bundle_dirty_after_typed_xml_triplets(tmp_path) -> None:
    target = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    source = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    impact = runner._impact_from_row(
        _parse_rows(_impact_body())[0], "farchive://ch/test/impact"
    )
    before_uri = f"{target}/20240101"
    after_uri = f"{target}/20250401"
    before = CHConsolidationVersion(
        version_uri=before_uri,
        abstract_uri=target,
        applicable_from=date(2024, 1, 1),
        applicable_through=date(2025, 3, 31),
        published=date(2023, 12, 1),
        expression_artifact_ids=(),
    )
    after = CHConsolidationVersion(
        version_uri=after_uri,
        abstract_uri=target,
        applicable_from=date(2025, 4, 1),
        applicable_through=None,
        published=date(2025, 3, 1),
        expression_artifact_ids=(),
    )
    runner._impacts.append(impact)
    runner._store_version(before)
    runner._store_version(after)

    def triplet(work_uri: str, role: CHArtifactRole, source_role: CHSourceRole) -> list[CHArtifactWitness]:
        return [
            CHArtifactWitness(
                work_uri=work_uri,
                expression_uri=f"{work_uri}/{language.value}",
                manifestation_uri=f"{work_uri}/{language.value}/xml",
                exemplar_uri=f"{work_uri}/{language.value}/xml/file",
                exemplar_relation=CHManifestationRelation.CURRENT,
                language=language,
                media_type="application/xml",
                source_role=source_role,
                artifact_role=role,
                retrieved_at="2026-08-14T00:00:00+00:00",
                archive_locator=f"farchive://ch/test/{work_uri.rsplit('/', 1)[-1]}/{language.value}",
                sha256="sha256:" + {
                    CHLanguage.DE: "d",
                    CHLanguage.FR: "f",
                    CHLanguage.IT: "a",
                }[language] * 64,
                byte_length=10,
            )
            for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        ]

    runner._source_artifacts[source] = triplet(
        source,
        CHArtifactRole.OFFICIAL_XML,
        CHSourceRole.OFFICIAL_COMPILATION_XML,
    )
    runner._version_artifacts[before_uri] = triplet(
        before_uri,
        CHArtifactRole.CLASSIFIED_XML,
        CHSourceRole.CLASSIFIED_COMPILATION_XML,
    )
    runner._version_artifacts[after_uri] = triplet(
        after_uri,
        CHArtifactRole.CLASSIFIED_XML,
        CHSourceRole.CLASSIFIED_COMPILATION_XML,
    )
    subject = runner._transition_subject(impact)
    assert subject is not None
    runner._persisted_incomplete_bundle_subjects.add(subject)

    runner._mark_stale_incomplete_bundles_dirty()

    assert subject in runner._dirty_transition_subjects


def test_bundle_assembly_preserves_prior_version_ambiguity_classification(tmp_path) -> None:
    target = "https://fedlex.data.admin.ch/eli/cc/2022/491"
    resulting = f"{target}/20250101"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    impact = runner._impact_from_row(
        _parse_rows(_impact_body())[0], "farchive://ch/test/impact"
    )
    runner._impacts.append(
        replace(
            impact,
            target_work_uri=target,
            resolved_consolidation_uri=resulting,
            consolidated_by_uri=f"{target}/art_1/20250101",
        )
    )
    runner._emit_diagnostic(
        rule_id="ch_version_binding_ambiguous",
        reason="one version URI has conflicting applicability/publication bindings",
        locator="farchive://ch/test/versions",
        url=resulting,
        blocking=True,
    )

    runner._assemble_bundles()

    reasons = {
        item.reason
        for item in runner._diagnostics
        if item.url == resulting
    }
    assert "one version URI has conflicting applicability/publication bindings" in reasons
    assert all("subdivision paths require graph proof" not in reason for reason in reasons)


def test_version_rows_with_conflicting_bindings_remain_unresolved(tmp_path) -> None:
    abstract = "https://fedlex.data.admin.ch/eli/cc/1984/1122"
    version = f"{abstract}/20250401"
    body = json.dumps(
        {
            "head": {"vars": ["version", "applicableFrom", "published"]},
            "results": {
                "bindings": [
                    {
                        "version": {"type": "uri", "value": version},
                        "applicableFrom": {"type": "typed-literal", "value": "2025-04-01"},
                        "published": {"type": "typed-literal", "value": "2025-03-01"},
                    },
                    {
                        "version": {"type": "uri", "value": version},
                        "applicableFrom": {"type": "typed-literal", "value": "2025-04-01"},
                        "published": {"type": "typed-literal", "value": "2025-03-02"},
                    },
                ]
            },
        }
    ).encode()
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.VERSIONS,
            delay_seconds=0,
            request_budget=1,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(body),
    )
    runner._target_abstract_uris.add(abstract)

    summary = runner.run()

    assert summary.versions == 0
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_version_binding_ambiguous" in diagnostics
    assert (tmp_path / "consolidation_versions.jsonl").read_text(encoding="utf-8") == ""


def test_legacy_artifact_sensitive_version_id_is_crosswalked_on_resume(tmp_path) -> None:
    version = CHConsolidationVersion(
        version_uri="https://fedlex.data.admin.ch/eli/cc/1984/1122/20250401",
        abstract_uri="https://fedlex.data.admin.ch/eli/cc/1984/1122",
        applicable_from=date(2025, 4, 1),
        applicable_through=None,
        published=date(2025, 3, 1),
        expression_artifact_ids=("sha256:" + "b" * 64,),
    )
    row = version.to_jsonable()
    row["version_id"] = version.legacy_version_id
    enriched_later = CHConsolidationVersion(
        version_uri=version.version_uri,
        abstract_uri=version.abstract_uri,
        applicable_from=version.applicable_from,
        applicable_through=version.applicable_through,
        published=version.published,
        expression_artifact_ids=("sha256:" + "c" * 64,),
    ).to_jsonable()
    (tmp_path / "consolidation_versions.jsonl").write_text(
        json.dumps(row) + "\n" + json.dumps(enriched_later) + "\n",
        encoding="utf-8",
    )
    ontology_body = json.dumps(
        {
            "head": {"vars": ["subject", "predicate", "object"]},
            "results": {"bindings": []},
        }
    ).encode()

    summary = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.ONTOLOGY,
            request_budget=1,
            delay_seconds=0,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=_Transport(ontology_body),
    )

    assert summary.stopped_reason == "complete"
    assert summary.versions == 1
    diagnostics = (tmp_path / "acquisition_diagnostics.jsonl").read_text(encoding="utf-8")
    assert "ch_manifest_version_identity_crosswalk" in diagnostics
    assert "ch_manifest_version_enrichment_merge" in diagnostics


def test_options_reject_parallel_workers_until_rate_limit_evidence_exists(tmp_path) -> None:
    with pytest.raises(ValueError, match="workers 1"):
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, workers=2)


def test_targeted_source_work_must_be_an_official_compilation_uri(tmp_path) -> None:
    with pytest.raises(ValueError, match="Official Compilation URI"):
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            impact_source_work="https://fedlex.data.admin.ch/eli/cc/1984/1122",
        )


def test_targeted_impact_query_carries_explicit_source_work_scope(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    source_work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    query = runner._impact_query("", 10, source_work=source_work)
    assert f"FILTER(?sourceWork = <{source_work}>)" in query


def test_impact_query_retains_unbound_historical_flags_for_typed_classification(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(_impact_body()),
    )
    query = runner._impact_query("", 10)
    assert "FILTER(!BOUND(?historical) || ?historical = false)" in query
    assert "FILTER(?historical = false)" not in query


def test_targeted_selector_extends_a_completed_impact_lane(tmp_path) -> None:
    source_work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    first_transport = _Transport(_impact_body())
    first = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            impact_source_work=source_work,
            delay_seconds=0,
            request_budget=2,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=first_transport,
    )
    second_transport = _Transport(_impact_body())
    second = run_acquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.IMPACTS,
            impact_source_work=source_work,
            delay_seconds=0,
            request_budget=2,
            max_retries=0,
        ),
        archive=_Archive(),
        transport=second_transport,
    )
    assert first.stopped_reason == "complete"
    assert second.stopped_reason == "complete"
    assert len(first_transport.calls) == 1
    assert len(second_transport.calls) == 1
    assert second.impacts == first.impacts == 1


def test_manifestation_queue_prioritizes_official_compilation_source_works(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    oc = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    cc = "https://fedlex.data.admin.ch/eli/cc/1984/1122/20250401"
    assert sorted((cc, oc), key=runner._manifestation_work_sort_key) == [oc, cc]


def test_manifestation_frontier_skips_query_completed_work_on_resume(tmp_path) -> None:
    class _Probe(CHCorpusAcquisition):
        def __init__(self, *args, **kwargs):
            self.seen: list[str] = []
            super().__init__(*args, **kwargs)

        def _acquire_work_manifestations(self, work_uri: str, *, classified: bool) -> bool:
            del classified
            self.seen.append(work_uri)
            return True

    oc_done = "https://fedlex.data.admin.ch/eli/oc/2025/176"
    oc_pending = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    cc_pending = "https://fedlex.data.admin.ch/eli/cc/1984/1122/20250401"
    runner = _Probe(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.MANIFESTATIONS,
            delay_seconds=0,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._impact_work_uris = {oc_done, oc_pending}
    runner._state = replace(
        runner._state,
        queued_manifestation_uris=(cc_pending,),
        completed_manifestation_work_uris=(oc_done,),
    )

    runner._run_manifestations()

    assert runner.seen == [oc_pending, cc_pending]
    assert runner._state.completed_manifestation_work_uris == tuple(
        sorted((oc_done, oc_pending, cc_pending))
    )
    assert runner._state.queued_manifestation_uris == ()
    persisted = json.loads(
        (tmp_path / "acquisition_frontier_state.json").read_text(encoding="utf-8")
    )
    assert persisted["completed_manifestation_work_uris"] == sorted(
        (oc_done, oc_pending, cc_pending)
    )


def test_targeted_manifestation_resume_revisits_completed_work(tmp_path) -> None:
    class _Probe(CHCorpusAcquisition):
        def __init__(self, *args, **kwargs):
            self.seen: list[str] = []
            super().__init__(*args, **kwargs)

        def _acquire_work_manifestations(self, work_uri: str, *, classified: bool) -> bool:
            del classified
            self.seen.append(work_uri)
            return True

    work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    runner = _Probe(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.MANIFESTATIONS,
            manifestation_work=work,
            delay_seconds=0,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._state = replace(
        runner._state,
        completed_manifestation_work_uris=(work,),
    )

    runner._run_manifestations()

    assert runner.seen == [work]


def test_rendered_format_selector_revisits_completed_oc_only(tmp_path) -> None:
    class _Probe(CHCorpusAcquisition):
        def __init__(self, *args, **kwargs):
            self.seen: list[str] = []
            super().__init__(*args, **kwargs)

        def _acquire_work_manifestations(self, work_uri: str, *, classified: bool) -> bool:
            del classified
            self.seen.append(work_uri)
            return True

    oc_done = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    cc_done = "https://fedlex.data.admin.ch/eli/cc/1984/1122/20250401"
    runner = _Probe(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.MANIFESTATIONS,
            rendered_format=CHRenderedFormat.HTML,
            delay_seconds=0,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._impact_work_uris = {oc_done, cc_done}
    runner._state = replace(
        runner._state,
        completed_manifestation_work_uris=(oc_done, cc_done),
    )

    runner._run_manifestations()

    assert runner.seen == [oc_done]


def test_relation_selector_revisits_completed_cc_work(tmp_path) -> None:
    class _Probe(CHCorpusAcquisition):
        def __init__(self, *args, **kwargs):
            self.seen: list[str] = []
            super().__init__(*args, **kwargs)

        def _acquire_work_manifestations(self, work_uri: str, *, classified: bool) -> bool:
            del classified
            self.seen.append(work_uri)
            return True

    cc_done = "https://fedlex.data.admin.ch/eli/cc/1984/1122/20250401"
    runner = _Probe(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.MANIFESTATIONS,
            manifestation_relation=CHManifestationRelation.CURRENT,
            delay_seconds=0,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._state = replace(
        runner._state,
        queued_manifestation_uris=(cc_done,),
        completed_manifestation_work_uris=(cc_done,),
    )

    runner._run_manifestations()

    assert runner.seen == [cc_done]


def test_manifestation_query_failure_remains_queued(tmp_path) -> None:
    class _Probe(CHCorpusAcquisition):
        def _acquire_work_manifestations(self, work_uri: str, *, classified: bool) -> bool:
            del work_uri, classified
            return False

    work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    runner = _Probe(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            lane=CHAcquisitionLane.MANIFESTATIONS,
            delay_seconds=0,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._state = replace(runner._state, queued_manifestation_uris=(work,))

    runner._run_manifestations()

    assert runner._state.queued_manifestation_uris == (work,)
    assert runner._state.completed_manifestation_work_uris == ()


def test_new_impact_reopens_completed_manifestation_work(tmp_path) -> None:
    work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path, delay_seconds=0),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    runner._state = replace(
        runner._state,
        completed_manifestation_work_uris=(work,),
    )

    runner._reopen_manifestation_work(work)

    assert runner._state.completed_manifestation_work_uris == ()
    assert runner._state.queued_manifestation_uris == (work,)
    assert any(
        item.rule_id == "ch_manifestation_work_reopened_for_new_evidence"
        for item in runner._diagnostics
    )


def test_manifestation_selection_requires_explicit_html_and_relation(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(
            db_path=None,
            manifest_dir=tmp_path,
            rendered_format=CHRenderedFormat.HTML,
            manifestation_relation=CHManifestationRelation.CURRENT,
        ),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    candidates = tuple(
        _ManifestationCandidate(
            work_uri=work,
            expression_uri=f"{work}/{language.value}",
            language=language,
            manifestation_uri=f"{work}/{language.value}/{format_name}/{relation.value}",
            format_name=format_name,
            exemplar_uri=f"{work}/{language.value}/{format_name}/{relation.value}/file",
            relation=relation,
        )
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        for format_name in ("xml", "html")
        for relation in (CHManifestationRelation.CURRENT, CHManifestationRelation.PREVIOUS)
    )
    selected = runner._select_manifestations(
        candidates,
        classified=False,
        rendered_format=CHRenderedFormat.HTML,
        manifestation_relation=CHManifestationRelation.CURRENT,
    )
    assert len(selected) == 6
    assert sum(role.value == "official_xml" for _candidate, role in selected) == 3
    assert sum(role.value == "official_rendered" for _candidate, role in selected) == 3
    assert all(candidate.relation is CHManifestationRelation.CURRENT for candidate, _role in selected)


def test_manifestation_selection_distinguishes_format_choice_from_duplicate_exemplar(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    work = "https://fedlex.data.admin.ch/eli/oc/2025/178"
    candidates = tuple(
        _ManifestationCandidate(
            work_uri=work,
            expression_uri=f"{work}/{language.value}",
            language=language,
            manifestation_uri=f"{work}/{language.value}/{format_name}",
            format_name=format_name,
            exemplar_uri=f"{work}/{language.value}/{format_name}/file",
            relation=CHManifestationRelation.CURRENT,
        )
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        for format_name in ("xml", "html", "pdf-a")
    )
    selected = runner._select_manifestations(
        candidates,
        classified=False,
        rendered_format=None,
        manifestation_relation=None,
    )
    assert len(selected) == 3
    assert all(role.value == "official_xml" for _candidate, role in selected)
    assert {item.rule_id for item in runner._diagnostics} == {"ch_rendered_format_unresolved"}

    duplicate = tuple(
        _ManifestationCandidate(
            work_uri=work,
            expression_uri=f"{work}/{language.value}",
            language=language,
            manifestation_uri=f"{work}/{language.value}/{format_name}",
            format_name=format_name,
            exemplar_uri=f"{work}/{language.value}/{format_name}/file",
            relation=CHManifestationRelation.CURRENT,
        )
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
        for format_name in ("xml", "html")
    ) + tuple(
        _ManifestationCandidate(
            work_uri=work,
            expression_uri=f"{work}/{language.value}",
            language=language,
            manifestation_uri=f"{work}/{language.value}/html/duplicate",
            format_name="html",
            exemplar_uri=f"{work}/{language.value}/html/duplicate/file",
            relation=CHManifestationRelation.CURRENT,
        )
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
    )
    runner._diagnostics.clear()
    selected = runner._select_manifestations(
        duplicate,
        classified=False,
        rendered_format=None,
        manifestation_relation=None,
    )
    assert len(selected) == 3
    assert all(role.value == "official_xml" for _candidate, role in selected)
    assert {item.rule_id for item in runner._diagnostics} == {
        "ch_manifestation_candidate_ambiguous"
    }


def test_auxiliary_manifestation_language_is_recorded_nonblocking(tmp_path) -> None:
    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path),
        archive=_Archive(),
        transport=_Transport(b"{}"),
    )
    body = {
        "results": {
            "bindings": [
                {
                    "work": {"type": "uri", "value": "https://fedlex.data.admin.ch/eli/cc/1984/1122"},
                    "expression": {"type": "uri", "value": "https://fedlex.data.admin.ch/eli/cc/1984/1122/ENG"},
                    "language": {"type": "uri", "value": "https://fedlex.data.admin.ch/language/ENG"},
                    "manifestation": {"type": "uri", "value": "https://fedlex.data.admin.ch/eli/cc/1984/1122/ENG/xml"},
                    "userFormat": {"type": "uri", "value": "https://fedlex.data.admin.ch/user-format/xml"},
                    "file": {"type": "uri", "value": "https://fedlex.data.admin.ch/file/eng"},
                    "fileRole": {"type": "literal", "value": "current"},
                }
            ]
        }
    }
    candidates = runner._manifestation_candidates(_parse_rows(json.dumps(body).encode()), "farchive://ch/test")
    assert candidates == ()
    diagnostic = runner._diagnostics[-1]
    assert diagnostic.rule_id == "ch_auxiliary_manifestation_ignored"
    assert diagnostic.blocking is False
