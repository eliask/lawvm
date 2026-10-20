from pathlib import Path

import pytest

from lawvm.switzerland.acquisition import resolve_ch_farchive_path
from lawvm.switzerland.acquisition import open_ch_farchive
from lawvm.switzerland.corpus_acquisition import (
    CHAcquisitionOptions,
    CHCorpusAcquisition,
    _parse_rows,
)
from lawvm.switzerland.fixture_manifest import (
    CHFixtureManifestError,
    load_fixture_manifest,
    verify_fixture_manifest,
)
from lawvm.switzerland.sources import CHLanguage
from tests._switzerland_test_support import archive_has_fixture_artifacts

_FIXTURE = Path(
    "jurisdictions/switzerland/fixtures/ch_oc_2025_178_cc_1984_1122_art61_20250401.json"
)
_CH_ARCHIVE = resolve_ch_farchive_path()[0]
_SOURCE_MANIFEST = Path(
    "data/switzerland/epochs/20260812-oc-2025-178-cohort-final/manifests/transition_bundles.jsonl"
)


def test_fixture_manifest_is_non_authorizing_and_pins_twelve_artifacts() -> None:
    manifest = load_fixture_manifest(_FIXTURE)
    assert manifest.authorizes_mutation is False
    assert manifest.replay_authorized is False
    assert manifest.expected_source_complete
    assert manifest.expected_impact_count == 21
    assert manifest.expected_publication_count == 6
    assert manifest.required_languages == (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT)
    assert len(manifest.artifacts) == 12
    assert len({item.artifact_id for item in manifest.artifacts}) == 12


@pytest.mark.skipif(
    not (_SOURCE_MANIFEST.exists() and archive_has_fixture_artifacts(_CH_ARCHIVE, _FIXTURE)),
    reason="live Swiss farchive cohort bytes are not present",
)
def test_live_fixture_verifies_source_complete_multilingual_dossier() -> None:
    archive = open_ch_farchive(_CH_ARCHIVE, readonly=True)
    try:
        result = verify_fixture_manifest(_FIXTURE, archive)
    finally:
        archive.close()
    assert result.source_complete
    assert result.residual_ids == ()
    assert result.bundle.source_complete
    assert result.bundle.key.transition_id == result.fixture.transition_id
    assert len(result.bundle.impact_witnesses) == 21
    assert len(result.bundle.affecting_publications) == 6
    assert set(result.observed_artifact_ids) == {
        item.artifact_id for item in result.fixture.artifacts
    }
    assert len(result.identity_crosswalks) == 12
    assert all(item.semantic_equivalence_proved for item in result.identity_crosswalks)
    assert len(result.identity_migrations) >= 22
    assert sum("/eli/cc/" in item.subject_uri for item in result.identity_migrations) == 2
    assert all(item.old_identity_id != item.new_identity_id for item in result.identity_migrations)
    assert all(item.semantic_equivalence_proved for item in result.identity_migrations)
    assert result.dossier.profile_complete
    assert all(not finding.blocking for finding in result.dossier.findings)
    assert result.dossier.authorizes_mutation is False
    assert result.dossier.replay_authorized is False


@pytest.mark.skipif(
    not _CH_ARCHIVE.exists(),
    reason="live Swiss farchive is not present",
)
def test_live_manifestation_census_types_distinct_rendered_formats(tmp_path: Path) -> None:
    farchive = pytest.importorskip("farchive")
    archive = farchive.Farchive(str(_CH_ARCHIVE), readonly=True)
    try:
        responses = archive.locators("%/manifestations/%")
        body = next(
            (
                payload
                for locator in responses
                if (payload := archive.get(locator)) is not None
                and b"/eli/oc/2022/811" in payload
            ),
            None,
        )
    finally:
        archive.close()
    if body is None:
        pytest.skip("live archive has no manifestation census witness for OC 2022/811")

    runner = CHCorpusAcquisition(
        CHAcquisitionOptions(db_path=None, manifest_dir=tmp_path),
    )
    candidates = runner._manifestation_candidates(_parse_rows(body), "farchive://ch/test/live")
    selected = runner._select_manifestations(
        candidates,
        classified=False,
        rendered_format=None,
        manifestation_relation=None,
    )
    assert sum(role.value == "official_xml" for _candidate, role in selected) == 3
    assert all(role.value != "official_rendered" for _candidate, role in selected)
    assert any(item.rule_id == "ch_rendered_format_unresolved" for item in runner._diagnostics)


def test_fixture_loader_rejects_unpinned_schema(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(CHFixtureManifestError, match="schema"):
        load_fixture_manifest(path)
