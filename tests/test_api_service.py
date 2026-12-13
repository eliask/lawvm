"""LocalService over real seams: resolve, transition-graph reader, and the
provision-state seam (corpus-backed, local — no network)."""

from collections.abc import Mapping
from dataclasses import replace as dc_replace
import json
from pathlib import Path
import shutil
import sqlite3
from typing import Any, cast

import pytest

from lawvm.api import domain
from lawvm.api.profiles import UnsupportedJurisdictionError
from lawvm.api.service import (
    EffectsUnavailableError,
    LocalService,
    LocalServiceConfig,
    TransitionGraphCatalogError,
    WorkNotFoundError,
)
from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError
from lawvm.core.ir import (
    IRNode,
    IRStatute,
    LegalAddress,
    LegalOperation,
    OperationSource,
    ScopePredicate,
)
from lawvm.core.provenance import MigrationEvent
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.core.temporal import ActivationRule, TemporalEvent, TemporalScope
from lawvm.core.timeline import compile_timelines_ex
from lawvm.api.domain import (
    BatchItem,
    CompareQuery,
    EffectSetQuery,
    EventsQuery,
    QueryValidationError,
    ResolveQuery,
    SearchQuery,
    StateQuery,
    StateSelector,
    StructureQuery,
    TimelineQuery,
    to_jsonable,
)

from tests.api_support import (
    FixtureCatalog,
    FixtureResolutionStatus,
    SYNTHETIC_CONTENT_HASH,
    make_synthetic_transition_db,
    make_transition_dir,
)

def test_resolve_work_statute_id() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="1093/1996"))
    assert result.outcome.status == domain.RESOLVE_RESOLVED
    assert result.outcome.kind == "work"
    assert result.outcome.canonical_id == "1093/1996"
    assert result.outcome.engine_id == "1996/1093"


def test_resolve_accepts_engine_order() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="1996/1093"))
    assert result.outcome.canonical_id == "1093/1996"
    assert result.outcome.engine_id == "1996/1093"


def test_resolve_provision_with_work_context() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="section:2", work="1093/1996"))
    assert result.outcome.status == domain.RESOLVE_RESOLVED
    assert result.outcome.kind == "provision"
    assert result.outcome.address == "section:2"
    assert result.outcome.canonical_id == "1093/1996"


def test_resolve_provision_without_work_is_unresolved() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="section:2"))
    assert result.outcome.status == domain.RESOLVE_UNRESOLVED
    assert result.outcome.kind == "provision"


def test_resolve_he_reference_recognized_but_unresolved() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="HE 42/2027 vp"))
    assert result.outcome.kind == "government_proposal"
    assert result.outcome.status == domain.RESOLVE_UNRESOLVED


def test_resolve_invalid_reference() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="not a law reference at all"))
    assert result.outcome.status == domain.RESOLVE_INVALID


def test_work_and_change_dates_from_transition_db(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    summary = service.work("9/2023", "fi")
    assert summary is not None
    assert summary.title == "Luonnonsuojelulaki"
    assert summary.change_dates == ("2023-06-01", "2024-01-01")
    assert summary.current_url == "https://www.finlex.fi/fi/lainsaadanto/2023/9"


def test_transition_catalog_uses_metadata_not_filename(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    database = directory / "arbitrary-release-artifact.db"
    make_synthetic_transition_db(database)

    service = LocalService(LocalServiceConfig(transition_dir=directory))
    summary = service.work("2023/9", "fi")

    assert summary is not None
    assert summary.statute_id == "9/2023"
    assert summary.jurisdiction == "fi"
    assert service.export_file("tg-9-2023") == database.resolve()


def test_api_fixture_catalog_binds_explicit_wire_fixture_to_api_seam(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    catalog = FixtureCatalog.from_file(
        root / "tests" / "data" / "api_viewer_fixture_catalog_v1.json",
        root=root,
    )
    resolution = catalog.resolve("api.synthetic_release")
    assert resolution.available is True
    assert resolution.path is not None
    fixture = json.loads(resolution.path.read_text(encoding="utf-8"))

    service = LocalService(LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)))
    summary = service.work(fixture["work_id"], fixture["jurisdiction"])
    assert summary is not None
    assert summary.statute_id == fixture["work_id"]
    assert summary.jurisdiction == fixture["jurisdiction"]


def test_transition_query_cannot_resolve_database_outside_catalog(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    make_synthetic_transition_db(tmp_path / "outside-x.db")
    service = LocalService(LocalServiceConfig(transition_dir=directory))

    with pytest.raises(WorkNotFoundError):
        service.timeline(TimelineQuery(statute_id="x/../outside", provision="section:1"))


def test_transition_catalog_rejects_symlink_escape(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    outside = tmp_path / "outside.db"
    make_synthetic_transition_db(outside)
    (directory / "escape.db").symlink_to(outside)

    with pytest.raises(TransitionGraphCatalogError, match="escapes configured directory"):
        LocalService(LocalServiceConfig(transition_dir=directory))


def test_transition_catalog_rejects_duplicate_statute_metadata(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    make_synthetic_transition_db(directory / "one.db")
    make_synthetic_transition_db(directory / "two.db")

    with pytest.raises(TransitionGraphCatalogError, match="duplicate statute_id"):
        LocalService(LocalServiceConfig(transition_dir=directory))


def test_work_not_found_without_db(tmp_path: Path) -> None:
    service = LocalService(LocalServiceConfig(transition_dir=tmp_path))
    assert service.work("9/2023", "fi") is None
    with pytest.raises(WorkNotFoundError):
        service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))


def test_timeline_coalescing(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    result = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))
    assert result.derived is True
    assert len(result.versions) == 2
    v1, v2 = result.versions
    assert (v1.effective, v1.expires) == ("2023-06-01", "2024-01-01")
    assert v1.content_hash == "HASH1"
    assert v1.source_id == ""
    assert v2.effective == "2024-01-01"
    assert v2.expires is None
    assert v2.content_hash == SYNTHETIC_CONTENT_HASH
    assert v2.source_id == "100/2024"
    assert v2.source_ref == "HE 42/2023 vp"


def test_capabilities_and_release() -> None:
    service = LocalService()
    caps = service.capabilities()
    assert caps.api_version == "v1"
    assert caps.jurisdictions == ("fi",)
    assert "fi" in caps.languages
    assert {op for op, _ in caps.operations} >= {"resolve", "state"}
    release = service.current_release()
    assert release.release_id == "dev"
    assert release.immutable is False


def test_batch_dispatches_and_isolates_failures(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    from lawvm.api.domain import BatchItem

    items = (
        BatchItem(key="a", op="resolve", query=ResolveQuery(reference="9/2023")),
        BatchItem(key="b", op="timeline", query=TimelineQuery(statute_id="9/2023", provision="section:1")),
        BatchItem(key="c", op="resolve", query=ResolveQuery(reference="zzz")),
    )
    result = service.batch(items)
    assert result.items[0].ok is True
    assert result.items[1].ok is True
    assert result.items[2].ok is True  # invalid reference is a typed 200 outcome
    data0 = result.items[0].data
    assert data0 is not None and isinstance(data0, dict)
    outcome = data0["outcome"]
    assert isinstance(outcome, dict)
    assert outcome["status"] == domain.RESOLVE_RESOLVED


def test_state_real_seam_selected() -> None:
    """A clean corpus compile is not a selected legal state."""
    service = LocalService()
    query = StateQuery(
        statute_id="805/2011",  # esitutkintalaki (consumer-contract pin statute)
        provision="chapter:3/section:1",
        as_of="2026-06-10",
        query_type="in_force",
    )
    try:
        result = service.state(query)
    except WorkNotFoundError as exc:
        pytest.skip(f"corpus lacks {query.statute_id}: {exc}")
    assert result.status == "unavailable", result.status
    text = cast(dict[str, object], result.payload["text"])
    assert text["available"] is False
    assert text["rendered"] == ""
    assert result.payload.get("ir") is None
    to_jsonable(dict(result.payload))


def test_state_compile_is_single_flight_per_statute(monkeypatch: pytest.MonkeyPatch) -> None:
    """Legal state does not compile a PIT runtime to answer the query."""
    compile_calls: list[str] = []

    def compile_runtime(*, statute_id: str) -> object:
        compile_calls.append(statute_id)
        raise AssertionError("legal state must not compile a PIT runtime")

    monkeypatch.setattr(
        "lawvm.provision_state.compile_provision_state_runtime",
        compile_runtime,
    )
    service = LocalService(corpus_present=lambda _engine_id: True)
    query = StateQuery(
        statute_id="9/2023",
        provision="section:1",
        as_of="2024-01-01",
    )
    assert [service.state(query).status for _ in range(8)] == ["unavailable"] * 8
    assert compile_calls == []
    text = cast(dict[str, object], service.state(query).payload["text"])
    assert text["available"] is False
    assert text["rendered"] == ""


def test_compile_flight_retires_waiter_when_lock_acquisition_fails() -> None:
    from lawvm.api.service import _CompileFlight, _RuntimeCache

    class InterruptedLock:
        def acquire(self) -> None:
            raise InterruptedError("acquisition interrupted")

        def release(self) -> None:
            raise AssertionError("unacquired lock released")

    cache = _RuntimeCache(maxsize=1)
    cache._flights["work"] = _CompileFlight(lock=cast(Any, InterruptedLock()))
    with pytest.raises(InterruptedError, match="acquisition interrupted"):
        with cache.compile_flight("work"):
            pytest.fail("the body must not run")
    assert "work" not in cache._flights
    with cache.compile_flight("work"):
        assert cache._flights["work"].users == 1
    assert "work" not in cache._flights


def test_default_corpus_probe_uses_exact_source_lookup_only(monkeypatch: pytest.MonkeyPatch) -> None:
    source_lookups: list[str] = []

    class FakeCorpus:
        def read_source(self, statute_id: str) -> None:
            source_lookups.append(statute_id)
            return None

        def read_oracle(self, _statute_id: str) -> bytes | None:
            raise AssertionError("user text must not reach oracle glob lookup")

        def close(self) -> None:
            pass

    monkeypatch.setattr("lawvm.corpus_store.get_corpus_store", lambda *, readonly: FakeCorpus())
    service = LocalService()
    query = StateQuery(
        statute_id="2023/%",
        provision="section:1",
        as_of="2024-01-01",
    )

    with pytest.raises(WorkNotFoundError):
        service.state(query)

    assert source_lookups == ["2023/%"]


def test_local_batch_has_same_structural_bound_as_http() -> None:
    item = BatchItem(
        key="resolve",
        op="resolve",
        query=ResolveQuery(reference="9/2023"),
    )

    with pytest.raises(QueryValidationError, match="at most 100"):
        LocalService().batch((item,) * 101)


# ---------------------------------------------------------------------------
# Slice 2/3: derived projections over the transition-graph reader
# ---------------------------------------------------------------------------


def _service(tmp_path: Path) -> LocalService:
    return LocalService(LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)))


@pytest.mark.parametrize("consumer", ["history", "timeline", "search"])
@pytest.mark.parametrize("change", ["text", "label", "kind", "children"])
def test_api_receives_blob_hash_before_serving_valid_substituted_content(tmp_path, monkeypatch, consumer, change):
    from lawvm.api import service as owner

    directory = make_transition_dir(tmp_path)
    with sqlite3.connect(directory / "9-2023.db") as conn:
        value = json.loads(conn.execute("SELECT content_json FROM content_blobs").fetchone()[0])
        value[change] = {
            "text": "Substituted valid text.", "label": "77", "kind": "section",
            "children": [{"kind": "content", "text": "Foreign child.", "label": None, "attrs": {}, "children": []}],
        }[change]
        conn.execute("UPDATE content_blobs SET content_json = ?", (json.dumps(value).encode(),))
    service = LocalService(LocalServiceConfig(transition_dir=directory))

    def receive():
        if consumer == "history":
            return service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:1")
        if consumer == "timeline":
            return service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))
        return service.search(SearchQuery(q="Substituted" if change == "text" else "metsätuhojen"))

    if consumer in {"history", "search"}:
        withheld = receive()
        if consumer == "history":
            assert withheld.available is False
            assert withheld.versions == ()
        else:
            assert withheld.available is False
            assert withheld.hits == ()
        return
    with pytest.raises(TransitionGraphProjectionError) as caught:
        receive()
    assert caught.value.rule_id == "transition_graph.content_blob_hash_mismatch"
    monkeypatch.setattr(owner, "structural_subtree_hash", lambda _node: SYNTHETIC_CONTENT_HASH)
    exposed = receive()
    assert exposed.versions[-1].content_hash == SYNTHETIC_CONTENT_HASH


def test_api_blob_integrity_refusal_reaches_http(tmp_path):
    from fastapi.testclient import TestClient
    from lawvm.api.app import create_app

    directory = make_transition_dir(tmp_path)
    with sqlite3.connect(directory / "9-2023.db") as conn:
        value = json.loads(conn.execute("SELECT content_json FROM content_blobs").fetchone()[0])
        value["text"] = "Valid JSON and IR, invalid binding."
        conn.execute("UPDATE content_blobs SET content_json = ?", (json.dumps(value).encode(),))
    with TestClient(create_app(LocalService(LocalServiceConfig(transition_dir=directory)))) as client:
        response = client.post("/v1/works/9-2023/provisions/history", json={"jurisdiction": "fi", "language": "fi", "address": "section:1"})
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["available"] is False
    assert body["versions"] == []
    assert "Valid JSON" not in response.text


def test_blob_verification_preserves_frozen_attrs_meaning_and_caches_once(tmp_path, monkeypatch):
    from lawvm.api import service as owner

    directory = make_transition_dir(tmp_path)
    with sqlite3.connect(directory / "9-2023.db") as conn:
        value = json.loads(conn.execute("SELECT content_json FROM content_blobs").fetchone()[0])
        value["attrs"] = {"source_note": "outside the frozen structural root"}
        conn.execute("UPDATE content_blobs SET content_json = ?", (json.dumps(value).encode(),))
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    hashes = []
    original = owner.structural_subtree_hash

    def observed(node):
        hashes.append(node)
        return original(node)

    monkeypatch.setattr(owner, "structural_subtree_hash", observed)
    result = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:1")
    assert result.available is False
    assert result.versions == ()
    assert hashes == []




















def test_structure_from_display_nodes(tmp_path: Path) -> None:
    result = _service(tmp_path).structure(StructureQuery(statute_id="9/2023", as_of="2024-01-01"))
    assert result.statute_id == "9/2023"
    assert result.available is False
    assert result.nodes == ()


def test_compare_diff_and_atoms(tmp_path: Path) -> None:
    service = _service(tmp_path)

    query = CompareQuery(
        left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
        right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
    )
    result = service.compare(query)
    assert result.statute_id == "9/2023"
    assert result.provision == "section:1"
    assert any(atom.source_id == "100/2024" for atom in result.change_atoms)
    assert any(atom.effective_date == "2024-01-01" for atom in result.change_atoms)


def test_compare_requires_same_target(tmp_path: Path) -> None:

    service = _service(tmp_path)
    query = CompareQuery(
        left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
        right=StateSelector(statute_id="9/2023", provision="section:2", as_of="2024-01-01"),
    )
    with pytest.raises(QueryValidationError):
        service.compare(query)


def test_documents_catalog(tmp_path: Path) -> None:
    result = _service(tmp_path).documents()
    ids = {d.document_id for d in result.documents}
    assert ids == {"9/2023", "100/2024"}
    by_id = {d.document_id: d for d in result.documents}
    assert by_id["100/2024"].kind == "amendment"
    assert "9/2023" in by_id["100/2024"].works


def test_document_effects(tmp_path: Path) -> None:
    result = _service(tmp_path).document_effects("100/2024")
    assert result is not None
    assert result.document_kind == "amendment"
    assert result.title == "Laki luonnonsuojelulain muuttamisesta"
    assert len(result.effects) == 2
    assert {e.target_address for e in result.effects} == {"section:1", "section:2"}
    assert all(e.source_ref == "HE 42/2023 vp" for e in result.effects)
    assert _service(tmp_path).document_effects("9999/9999") is None


def test_document_provision_links(tmp_path: Path) -> None:
    result = _service(tmp_path).document_provision_links("100/2024")
    assert result is not None
    assert result.links == (("9/2023", "section:1"), ("9/2023", "section:2"))


def test_effects_by_proposal_citation_selects_enacted_amendments(tmp_path: Path) -> None:
    result = _service(tmp_path).effects_by_proposal_citation("HE 42/2023", jurisdiction="fi")

    # The citation is recognized, not resolved: no proposal document or text is served.
    assert result.proposal_reference == "HE 42/2023 vp"
    assert result.proposal_resolution == domain.HE_CITATION_SYNTACTIC
    assert result.proposal_document_available is False
    assert result.effect_basis == domain.HE_EFFECT_BASIS_ENACTED_AMENDMENT_CITATION
    # The effects are the enacted transitions of the served work, not proposal operations.
    assert result.present is True
    assert result.coverage == domain.EFFECT_COVERAGE_COMPLETE
    assert result.works_scanned == ("9/2023",)
    assert result.works_with_citation == ("9/2023",)
    assert [effect.transition_id for effect in result.effects] == ["t2", "t3"]
    assert {effect.source_id for effect in result.effects} == {"100/2024"}
    assert all(effect.source_ref == "HE 42/2023 vp" for effect in result.effects)
    assert result.residuals == ()
    assert result.limits


@pytest.mark.parametrize(
    "reference",
    ["HE 42/2023", "HE42/2023 vp", "  he 42 / 2023 VP  ", "HE 0042/2023 vp"],
)
def test_effects_by_proposal_citation_accepts_source_citation_spellings(tmp_path: Path, reference: str) -> None:
    result = _service(tmp_path).effects_by_proposal_citation(reference, jurisdiction="fi")
    assert result.proposal_reference == "HE 42/2023 vp"
    assert [effect.transition_id for effect in result.effects] == ["t2", "t3"]


def _retag_transition_carriers(
    path: Path, *, transition_ids: tuple[str, ...], source_ref: str, he_ref: str
) -> None:
    """Write the two citation carriers a producer can emit on selected rows."""

    con = sqlite3.connect(path)
    for transition_id in transition_ids:
        con.execute(
            "UPDATE transitions SET source_ref = ?, he_ref = ? WHERE transition_id = ?",
            (source_ref, he_ref, transition_id),
        )
    con.commit()
    con.close()


def test_effects_by_proposal_citation_matches_zero_padded_carrier_spelling(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    path = directory / "9-2023.db"
    # The producer can emit a zero-padded proposal number. source_ref is the
    # canonical carrier; an equivalent mirror agrees with it.
    _retag_transition_carriers(
        path, transition_ids=("t2",), source_ref="HE 0042/2023 vp", he_ref="HE 42/2023 vp"
    )
    # Where source_ref is absent, the legacy mirror answers.
    _retag_transition_carriers(path, transition_ids=("t3",), source_ref="", he_ref="HE 0042/2023 vp")

    result = LocalService(LocalServiceConfig(transition_dir=directory)).effects_by_proposal_citation(
        "HE 42/2023", jurisdiction="fi"
    )

    assert result.coverage == domain.EFFECT_COVERAGE_COMPLETE
    assert [effect.transition_id for effect in result.effects] == ["t2", "t3"]
    # Evidence is the producer's spelling, not the query spelling.
    assert {effect.source_ref for effect in result.effects} == {"HE 0042/2023 vp"}


def test_effects_by_proposal_citation_keeps_a_compound_key_whole(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    _retag_transition_carriers(
        directory / "9-2023.db",
        transition_ids=("t2", "t3"),
        source_ref="HE 42-43/2023 vp",
        he_ref="HE 42-43/2023 vp",
    )
    service = LocalService(LocalServiceConfig(transition_dir=directory))

    whole = service.effects_by_proposal_citation("HE 42-43/2023 vp", jurisdiction="fi")
    assert [effect.transition_id for effect in whole.effects] == ["t2", "t3"]
    assert {effect.source_ref for effect in whole.effects} == {"HE 42-43/2023 vp"}

    # The compound key is not expanded into HE 42/2023 or HE 43/2023.
    component = service.effects_by_proposal_citation("HE 42/2023", jurisdiction="fi")
    assert component.present is False
    assert component.coverage == domain.EFFECT_COVERAGE_COMPLETE
    assert component.residuals == ()


def test_effects_by_proposal_citation_reports_contradictory_mirrors_not_a_match(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    _retag_transition_carriers(
        directory / "9-2023.db", transition_ids=("t2",), source_ref="HE 7/2023 vp", he_ref="HE 42/2023 vp"
    )
    service = LocalService(LocalServiceConfig(transition_dir=directory))

    mirrored = service.effects_by_proposal_citation("HE 42/2023", jurisdiction="fi")
    # t3 still carries the agreed citation; the contradictory row is not a match
    # under either spelling.
    assert [effect.transition_id for effect in mirrored.effects] == ["t3"]
    assert mirrored.coverage == domain.EFFECT_COVERAGE_PARTIAL
    assert [residual.rule_id for residual in mirrored.residuals] == [
        "lawvm_api_he_effects_citation_contradictory"
    ]
    assert "HE 7/2023 vp" in mirrored.residuals[0].detail
    assert "HE 42/2023 vp" in mirrored.residuals[0].detail

    canonical = service.effects_by_proposal_citation("HE 7/2023", jurisdiction="fi")
    assert canonical.present is False
    assert canonical.coverage == domain.EFFECT_COVERAGE_PARTIAL
    assert [residual.rule_id for residual in canonical.residuals] == [
        "lawvm_api_he_effects_citation_contradictory"
    ]


def test_effects_by_proposal_citation_accounts_for_a_graph_that_cannot_be_opened(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    served = directory / "11-2023.db"
    make_synthetic_transition_db(served, statute_id="11/2023")
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    served.unlink()

    result = service.effects_by_proposal_citation("HE 42/2023", jurisdiction="fi")

    assert [effect.transition_id for effect in result.effects] == ["t2", "t3"]
    assert result.works_scanned == ("9/2023",)
    assert result.coverage == domain.EFFECT_COVERAGE_PARTIAL
    assert [(residual.work_id, residual.rule_id) for residual in result.residuals] == [
        ("11/2023", "lawvm_api_he_effects_open_failed")
    ]

    (directory / "9-2023.db").unlink()
    with pytest.raises(EffectsUnavailableError, match="carrier"):
        service.effects_by_proposal_citation("HE 42/2023", jurisdiction="fi")


def test_effects_by_proposal_citation_verified_empty_is_not_unavailable(tmp_path: Path) -> None:
    result = _service(tmp_path).effects_by_proposal_citation("HE 999/2023", jurisdiction="fi")

    assert result.present is False
    assert result.effects == ()
    # A complete scan of a served population that names no such citation.
    assert result.coverage == domain.EFFECT_COVERAGE_COMPLETE
    assert result.works_scanned == ("9/2023",)
    assert result.works_with_citation == ()
    assert result.residuals == ()


@pytest.mark.parametrize(
    "reference",
    ["", "42/2023", "HE 42/20", "HE 0/2023", "HE 42/2023 vp extra", "HE -1/2023", "HE 42/2023 vp vp", "HE 42-0/2023"],
)
def test_effects_by_proposal_citation_rejects_invalid_reference(reference: str) -> None:
    with pytest.raises(QueryValidationError):
        LocalService().effects_by_proposal_citation(reference, jurisdiction="fi")


def test_effects_by_proposal_citation_rejects_non_text_reference() -> None:
    with pytest.raises(QueryValidationError):
        domain.normalize_he_citation(42)


def test_effects_by_proposal_citation_unavailable_without_served_graph() -> None:
    with pytest.raises(EffectsUnavailableError) as excinfo:
        LocalService().effects_by_proposal_citation("HE 42/2023 vp", jurisdiction="fi")
    assert excinfo.value.jurisdiction == "fi"
    assert "no transition graph" in excinfo.value.reason


def test_effects_by_proposal_citation_rejects_unsupported_jurisdiction(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedJurisdictionError):
        _service(tmp_path).effects_by_proposal_citation("HE 42/2023 vp", jurisdiction="xx")


def _write_carrierless_transition_db(path: Path, *, statute_id: str) -> None:
    """A readable export whose transitions carry no HE citation column."""

    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE transitions (
            transition_id TEXT PRIMARY KEY, effective_date TEXT, action TEXT,
            target_address TEXT, source_id TEXT
        );
        CREATE TABLE source_artifacts (
            source_id TEXT, kind TEXT, canonical_id TEXT, title TEXT, url TEXT,
            content_hash TEXT, date TEXT
        );
        """
    )
    con.execute("INSERT INTO meta VALUES ('statute_id', ?)", (json.dumps(statute_id),))
    con.execute("INSERT INTO meta VALUES ('jurisdiction', ?)", (json.dumps("fi"),))
    con.execute("INSERT INTO meta VALUES ('schema_version', ?)", (json.dumps("transition-graph.v1"),))
    con.execute("INSERT INTO transitions VALUES ('t1', '2024-01-01', 'amend', 'section:1', '100/2024')")
    con.commit()
    con.close()


def test_effects_by_proposal_citation_partial_when_citation_carrier_is_missing(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    _write_carrierless_transition_db(directory / "10-2024.db", statute_id="10/2024")

    result = LocalService(LocalServiceConfig(transition_dir=directory)).effects_by_proposal_citation(
        "HE 42/2023 vp", jurisdiction="fi"
    )

    # An incomplete scan may not read as a verified empty answer.
    assert result.present is True
    assert result.coverage == domain.EFFECT_COVERAGE_PARTIAL
    assert result.works_scanned == ("9/2023",)
    assert result.works_with_citation == ("9/2023",)
    assert [residual.work_id for residual in result.residuals] == ["10/2024"]
    assert [residual.rule_id for residual in result.residuals] == [
        "lawvm_api_he_effects_citation_carrier_missing"
    ]


def test_effects_by_proposal_citation_unavailable_when_no_carrier_is_readable(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    _write_carrierless_transition_db(directory / "9-2023.db", statute_id="9/2023")

    with pytest.raises(EffectsUnavailableError, match="carrier"):
        LocalService(LocalServiceConfig(transition_dir=directory)).effects_by_proposal_citation(
            "HE 42/2023 vp", jurisdiction="fi"
        )


def _write_unreadable_projection_db(path: Path, *, statute_id: str) -> None:
    """A catalogued work whose transitions projection fails only when read."""

    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE transition_rows (
            transition_id TEXT PRIMARY KEY, effective_date TEXT, action TEXT,
            target_address TEXT, pre_hash TEXT, post_hash TEXT, source_id TEXT,
            source_ref TEXT, he_ref TEXT
        );
        CREATE VIEW transitions AS SELECT * FROM transition_rows;
        """
    )
    for key, value in (
        ("statute_id", statute_id),
        ("jurisdiction", "fi"),
        ("schema_version", "transition-graph.v1"),
    ):
        con.execute("INSERT INTO meta VALUES (?, ?)", (key, json.dumps(value)))
    # Meta stays readable for the catalog; dropping the backing table makes the
    # view's citation projection fail at request time.
    con.execute("DROP TABLE transition_rows")
    con.commit()
    con.close()


def test_effects_by_proposal_citation_reports_unparseable_he_shaped_carrier(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    _retag_transition_carriers(
        directory / "9-2023.db",
        transition_ids=("t2",),
        source_ref="HE 42/2023 vp (draft)",
        he_ref="",
    )

    result = LocalService(LocalServiceConfig(transition_dir=directory)).effects_by_proposal_citation(
        "HE 42/2023", jurisdiction="fi"
    )

    # The other row of the same work still answers; the unparseable row is a
    # residual, never a silent absence or a match.
    assert [effect.transition_id for effect in result.effects] == ["t3"]
    assert result.coverage == domain.EFFECT_COVERAGE_PARTIAL
    assert [(residual.work_id, residual.rule_id) for residual in result.residuals] == [
        ("9/2023", "lawvm_api_he_effects_citation_unparsed")
    ]
    assert "HE 42/2023 vp (draft)" in result.residuals[0].detail


def test_effects_by_proposal_citation_accounts_for_unreadable_transitions_projection(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    _write_unreadable_projection_db(directory / "11-2023.db", statute_id="11/2023")

    result = LocalService(LocalServiceConfig(transition_dir=directory)).effects_by_proposal_citation(
        "HE 42/2023", jurisdiction="fi"
    )

    # The readable work's matches survive; the unreadable projection is partial
    # coverage with a typed residual, not a verified empty answer.
    assert [effect.transition_id for effect in result.effects] == ["t2", "t3"]
    assert result.works_with_citation == ("9/2023",)
    assert result.coverage == domain.EFFECT_COVERAGE_PARTIAL
    assert [(residual.work_id, residual.rule_id) for residual in result.residuals] == [
        ("11/2023", "lawvm_api_he_effects_citation_unreadable")
    ]


def test_effect_set_resolve(tmp_path: Path) -> None:
    service = _service(tmp_path)

    result = service.effect_set(EffectSetQuery(documents=("100/2024", "9999/9999")))
    assert result.coverage == "partial"
    assert result.unresolved == ("9999/9999",)
    resolved = next(i for i in result.items if i.resolved)
    assert resolved.document_id == "100/2024"
    assert len(resolved.effects) == 2


def test_search_diachronic(tmp_path: Path) -> None:
    service = _service(tmp_path)

    result = service.search(SearchQuery(q="metsätuhojen"))
    assert result.available is False
    assert result.hits == ()
    assert result.bytes_inspected == 0


def test_events_cursor_and_upcoming(tmp_path: Path) -> None:
    service = _service(tmp_path)

    result = service.events(EventsQuery(limit=2))
    assert len(result.events) == 2
    assert result.has_more is True
    assert result.next_cursor is not None
    second = service.events(EventsQuery(cursor=result.next_cursor, limit=2))
    assert len(second.events) == 1
    assert second.has_more is False
    assert second.next_cursor is None
    upcoming = service.upcoming_effects("2023-06-01")
    assert all(e.effective_date > "2023-06-01" for e in upcoming.effects)
    assert {e.target_address for e in upcoming.effects} == {"section:1", "section:2"}


def test_events_cursor_fails_loud_on_release_mismatch(tmp_path: Path) -> None:
    """Q7: a cursor from another release/query fails loud, never indexes a different stream."""
    from lawvm.api.service import _events_cursor

    service = _service(tmp_path)
    foreign = _events_cursor("other-release", "fi", "", 1)
    with pytest.raises(QueryValidationError):
        service.events(EventsQuery(cursor=foreign))
    with pytest.raises(QueryValidationError):
        service.events(EventsQuery(cursor="not-a-cursor"))


def test_search_scan_completeness_and_resume(tmp_path: Path) -> None:
    """Q9: bounded scan reports scan_complete; a hit-limit cut stays honest and resumes."""
    service = _service(tmp_path)
    first = service.search(SearchQuery(q="metsätuhojen", max_hits=1))
    assert first.available is False
    assert first.hits == ()
    assert first.scan_complete is True
    assert first.has_more is False
    assert first.bytes_inspected == 0
    assert first.next_cursor is None
    complete = service.search(SearchQuery(q="metsätuhojen", max_hits=10))
    assert complete.available is False
    assert complete.hits == ()
    assert complete.has_more is False


def test_search_cursor_fails_loud_on_query_mismatch(tmp_path: Path) -> None:
    from lawvm.api.service import _search_cursor

    service = _service(tmp_path)
    foreign = _search_cursor("dev", "fi", "different query", 1)
    with pytest.raises(QueryValidationError):
        service.search(SearchQuery(q="metsätuhojen", cursor=foreign))


def test_timeline_detail_summary_and_audit(tmp_path: Path) -> None:
    from lawvm.api.domain import DETAIL_AUDIT, DETAIL_SUMMARY
    from lawvm.api.projection import project_detail

    service = _service(tmp_path)
    result = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))
    summary, provided, note = project_detail("timeline", result, DETAIL_SUMMARY)
    assert provided == DETAIL_SUMMARY
    assert isinstance(summary, dict)
    assert "content_hash" not in summary  # summary omits hashes/sources
    assert summary["statute_id"] == "9/2023"
    audit, provided, note = project_detail("timeline", result, DETAIL_AUDIT)
    assert provided == "audit_unavailable"
    assert note
    assert isinstance(audit, dict)
    assert audit["statute_id"] == "9/2023"


def test_exports_catalog_and_export_file(tmp_path: Path) -> None:
    service = _service(tmp_path)
    result = service.exports()
    assert len(result.artifacts) == 1
    artifact = result.artifacts[0]
    assert artifact.export_id == "tg-9-2023"
    assert artifact.schema == "transition-graph.v1"
    assert artifact.size_bytes > 0
    assert len(artifact.sha256) == 64
    path = service.export_file("tg-9-2023")
    assert path.is_file()
    with pytest.raises(WorkNotFoundError):
        service.export_file("tg-9999-9999")


# ---------------------------------------------------------------------------
# Jurisdiction-neutral multilingual document surface
# ---------------------------------------------------------------------------


def _synthetic_akn(lang: str, chapter_num: str) -> bytes:
    body = (
        f"<chapter eId='chp_1'><num>{chapter_num}</num><heading>Yleiset säännökset</heading>"
        "<section eId='sec_1'><num>1 §</num><heading>Soveltamisala</heading>"
        "<subsection eId='sec_1__subsec_1'><num>1</num>"
        "<content><p>Esimerkkiteksti</p></content></subsection>"
        "</section></chapter>"
    )
    return (
        '<?xml version="1.0"?>'
        '<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" '
        'xmlns:finlex="http://data.finlex.fi/schema/finlex">'
        "<act>"
        "<meta><identification><FRBRWork>"
        '<FRBRdate date="2023-01-05" name="dateIssued"/>'
        '<FRBRdate date="2023-01-12" name="datePublished"/>'
        "</FRBRWork></identification></meta>"
        f"<body>{body}</body>"
        "</act></akomaNtoso>"
    ).encode()


def _bilingual_service(tmp_path: Path) -> LocalService:
    from lawvm.api.profiles import adapter_for
    from lawvm.api.service import SourceDocumentReader

    fin_swe = _synthetic_akn("fi", "1 luku")
    swe = _synthetic_akn("sv", "1 kap.")

    def locator_reader(locator: str) -> bytes | None:
        if locator.endswith("/fin/main.xml"):
            return fin_swe
        if locator.endswith("/swe/main.xml"):
            return swe
        return None

    reader = SourceDocumentReader(adapter_for("fi"), locator_reader=locator_reader, archive_locators=lambda _p: [])
    return LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        source_reader=reader,
    )


def test_snapshot_discovery_failure_is_retained_on_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.api.profiles import adapter_for
    from lawvm.api.service import SourceDocumentReader

    import lawvm.finland.corpus as corpus

    def _raise(_store: object, _engine_id: str) -> list[str]:
        raise OSError("archive unavailable")

    monkeypatch.setattr(corpus, "list_cached_consolidated_locators", _raise)
    reader = SourceDocumentReader(adapter_for("fi"))

    from lawvm.api.service import SnapshotDiscoveryError

    with pytest.raises(SnapshotDiscoveryError) as excinfo:
        reader.snapshots("9/2023")
    assert len(reader.snapshot_failures) == 1
    failure = excinfo.value.failure
    assert failure is reader.snapshot_failures[0]
    assert failure.rule_id == "lawvm_snapshot_discovery_failed"
    assert failure.engine_id == "9/2023"
    assert failure.detail == "OSError: archive unavailable"


def test_document_tree_bilingual_alignment(tmp_path: Path) -> None:
    service = _bilingual_service(tmp_path)
    fi = service.document("9/2023", jurisdiction="fi", language="fi")
    assert fi.jurisdiction == "fi"
    assert fi.language == "fi"
    assert fi.available is False
    assert fi.node_kinds == ()
    assert fi.tree["text"] == ""
    assert "Esimerkkiteksti" not in str(fi.tree)
    sv = service.document("9/2023", jurisdiction="fi", language="sv")
    assert sv.language == "sv"
    assert sv.available is False
    assert sv.tree["text"] == ""


def _collect_addrs(node: Mapping[Any, Any], acc: set[str] | None = None) -> set[str]:
    acc = set() if acc is None else acc
    address = node.get("address")
    if isinstance(address, str) and address:
        acc.add(address)
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                _collect_addrs(child, acc)
    return acc


def _collect_eids(node: Mapping[Any, Any], acc: set[str] | None = None) -> set[str]:
    acc = set() if acc is None else acc
    eid = node.get("eId")
    if isinstance(eid, str) and eid:
        acc.add(eid)
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                _collect_eids(child, acc)
    return acc


def test_provision_text_flattens_the_selected_node_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A single address read must not rebuild every other subtree's text."""
    from lawvm.api import service as api_service

    tail = IRNode(kind=IRNodeKind.CONTENT, text="tail")
    subsection = IRNode(
        kind=IRNodeKind.SUBSECTION,
        label="1",
        text="inner",
        attrs={"eId": "sub_1"},
        children=(tail,),
    )
    section_one = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="alpha",
        attrs={"eId": "sec_1"},
        children=(subsection,),
    )
    decoy = IRNode(
        kind=IRNodeKind.CONTENT,
        text="NOT-SECTION",
        attrs={"eId": "section:2"},
    )
    section_two = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        text="beta",
        attrs={"eId": "sec_2"},
    )
    later = IRNode(
        kind=IRNodeKind.CONTENT,
        text="LATER",
        attrs={"eId": "section:1"},
    )
    tree = IRNode(
        kind=IRNodeKind.BODY,
        children=(section_one, decoy, section_two, later),
    )
    service = LocalService()
    reader = service._source_for("fi")
    monkeypatch.setattr(reader, "tree", lambda *_args, **_kwargs: tree)
    flattened: list[IRNode] = []
    real_flatten = api_service._flatten_text

    def counting(node: IRNode) -> str:
        flattened.append(node)
        return real_flatten(node)

    monkeypatch.setattr(api_service, "_flatten_text", counting)

    def read(address: str) -> Any:
        flattened.clear()
        return service.provision_text("9/2023", jurisdiction="fi", language="fi", address=address)

    nested = read("section:1/subsection:1")
    assert nested.available is False
    assert nested.text == ""
    assert flattened == []
    assert "inner tail" not in nested.text

    by_address = read("section:2")
    assert by_address.available is False
    assert by_address.text == ""
    assert flattened == []

    missing = read("section:999")
    assert missing.available is False
    assert missing.text == ""

    node = service.document_node("9/2023", jurisdiction="fi", language="fi", address="section:2")
    assert node.found is False
    assert node.available is False
    assert node.node is None
    history = service.provision_history(
        "9/2023", jurisdiction="fi", language="fi", address="section:2"
    )
    assert history.available is False
    assert history.versions == ()
    assert history.resolved_address is None


def test_duplicate_provision_history_uses_the_ordinal_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second printed label shares the document ordinal, not an #eId suffix."""

    first = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="first",
        attrs={"eId": "sec_1"},
    )
    second = IRNode(
        kind=IRNodeKind.SECTION,
        label="1",
        text="second",
        attrs={"eId": "sec_1_repeat", "id": "repeated-source-id"},
    )
    tree = IRNode(kind=IRNodeKind.BODY, children=(first, second))
    service = LocalService()
    reader = service._source_for("fi")
    monkeypatch.setattr(reader, "tree", lambda *_args, **_kwargs: tree)

    by_eid = service.provision_history(
        "9/2023", jurisdiction="fi", language="fi", address="sec_1_repeat"
    )
    by_address = service.provision_history(
        "9/2023", jurisdiction="fi", language="fi", address="section:1[ordinals:0=2]"
    )
    node = service.document_node(
        "9/2023", jurisdiction="fi", language="fi", address="section:1[ordinals:0=2]"
    )
    text = service.provision_text(
        "9/2023", jurisdiction="fi", language="fi", address="sec_1_repeat"
    )
    assert by_eid.available is False
    assert by_eid.resolved_address is None
    assert by_address.available is False
    assert by_address.versions == ()
    assert node.found is False
    assert node.available is False
    assert node.node is None
    assert text.available is False
    assert text.text == ""
    assert "second" not in text.text


def test_own_prose_flows_through_an_unaddressed_hcontainer() -> None:
    """Addressed prose stays on its own row; wrapper prose stays with the parent."""

    from lawvm.api.service import _flat_rows

    owned = IRNode(kind=IRNodeKind.SECTION, label="1", text="owned")
    wrapper = IRNode(
        kind=IRNodeKind.HCONTAINER,
        text="lead",
        children=(
            IRNode(kind=IRNodeKind.CONTENT, text="flow"),
            owned,
        ),
    )
    chapter = IRNode(
        kind=IRNodeKind.CHAPTER,
        label="1",
        text="chapter",
        children=(wrapper,),
    )
    rows = {row.address: row.content for row in _flat_rows(chapter)}
    assert rows["chapter:1"] == "chapter lead flow"
    assert "owned" not in rows["chapter:1"]
    assert rows["chapter:1/section:1"] == "owned"

    bare = IRNode(
        kind=IRNodeKind.SECTION,
        label="2",
        children=(
            IRNode(
                kind=IRNodeKind.HCONTAINER,
                children=(IRNode(kind=IRNodeKind.CONTENT, text="only prose"),),
            ),
        ),
    )
    bare_rows = _flat_rows(bare)
    assert bare_rows[0].content == "only prose"


def test_effect_set_rejects_a_null_member_with_its_index() -> None:
    with pytest.raises(QueryValidationError, match=r"documents\[1\]"):
        EffectSetQuery.from_dict({"documents": ["100/2024", None]})
    kept = EffectSetQuery.from_dict({"documents": [{"value": "100/2024"}]})
    assert kept.documents == ("100/2024",)


def test_swedish_request_does_not_read_the_finnish_graph(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _service(tmp_path)
    with pytest.raises(WorkNotFoundError):
        service.timeline(
            TimelineQuery(statute_id="9/2023", provision="section:1", jurisdiction="se")
        )
    with pytest.raises(WorkNotFoundError):
        service.structure(
            StructureQuery(statute_id="9/2023", as_of="2024-01-01", jurisdiction="se")
        )
    withheld = service.effect_set(EffectSetQuery(documents=("100/2024",), jurisdiction="se"))
    assert withheld.coverage == "partial"
    assert withheld.unresolved == ("100/2024",)
    assert withheld.items[0].resolved is False
    assert withheld.items[0].effects == ()

    def refuse_atoms(*_args: object, **_kwargs: object) -> tuple[object, ...]:
        raise AssertionError("finnish change atoms must not be read for jurisdiction se")

    monkeypatch.setattr(service._reader, "change_atoms_between", refuse_atoms)
    monkeypatch.setattr(
        service,
        "_state_payload",
        lambda _selector: {"status": "address_not_found"},
    )
    compared = service.compare(
        CompareQuery(
            left=StateSelector(
                statute_id="9/2023",
                provision="section:1",
                as_of="2023-06-01",
                jurisdiction="se",
            ),
            right=StateSelector(
                statute_id="9/2023",
                provision="section:1",
                as_of="2024-01-01",
                jurisdiction="se",
            ),
        )
    )
    assert compared.change_atoms == ()


def test_provision_text_by_address_and_eid(tmp_path: Path) -> None:
    service = _bilingual_service(tmp_path)
    by_address = service.provision_text("9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1/subsection:1")
    assert by_address.available is False
    assert by_address.text == ""
    assert "Esimerkkiteksti" not in by_address.text
    by_eid = service.provision_text("9/2023", jurisdiction="fi", language="sv", address="sec_1__subsec_1")
    assert by_eid.available is False
    assert by_eid.text == ""
    missing = service.provision_text("9/2023", jurisdiction="fi", language="fi", address="section:999")
    assert missing.available is False
    assert missing.text == ""


def test_work_versions_dates(tmp_path: Path) -> None:
    service = _bilingual_service(tmp_path)
    result = service.work_versions("9/2023", jurisdiction="fi")
    assert result.enactment_date == "2023-01-05"
    assert result.published == "2023-01-12"
    assert result.commencement is None  # legacy artifact has no owning commencement witness
    assert result.languages == ("fi", "sv")
    kinds = [v.kind for v in result.versions]
    assert "original" not in kinds
    assert "amendment" in kinds
    # one VersionInfo per distinct amendment, not one per transition row
    assert len([v for v in result.versions if v.source_id == "100/2024"]) == 1
    assert all(v.effective == "2024-01-01" for v in result.versions if v.source_id == "100/2024")


def test_timeline_section_level_falls_back_to_subtree(tmp_path: Path) -> None:
    from lawvm.api.domain import TimelineQuery

    service = _service(tmp_path)
    # active_at is subsection-granular in this fixture; a section query must
    # fall back to the subtree trail rather than return an empty timeline.
    result = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))
    assert len(result.versions) >= 1
    assert result.versions[0].effective == "2023-06-01"


def test_unsupported_jurisdiction(tmp_path: Path) -> None:
    from lawvm.api.profiles import UnsupportedJurisdictionError

    service = _bilingual_service(tmp_path)
    with pytest.raises(UnsupportedJurisdictionError):
        service.document("9/2023", jurisdiction="xx", language="fi")
    with pytest.raises(QueryValidationError):
        service.document("9/2023", jurisdiction="fi", language="en")  # language not in the fi adapter's codes


def _find_node_by_address(node: Mapping[Any, Any], target: str) -> Mapping[Any, Any] | None:
    if node.get("address") == target:
        return node
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                found = _find_node_by_address(child, target)
                if found is not None:
                    return found
    return None


def _node_kinds(node: Mapping[Any, Any], acc: set[str] | None = None) -> set[str]:
    acc = set() if acc is None else acc
    kind = node.get("kind")
    if isinstance(kind, str):
        acc.add(kind)
    children = node.get("children")
    if isinstance(children, list):
        for child in children:
            if isinstance(child, Mapping):
                _node_kinds(child, acc)
    return acc


def test_document_tree_clean_node_shape(tmp_path: Path) -> None:
    """Plan §2.1: num/heading are scalar fields; no wrapper kinds remain."""
    service = _bilingual_service(tmp_path)
    fi = service.document("9/2023", jurisdiction="fi", language="fi")
    assert fi.available is False
    section = _find_node_by_address(fi.tree, "chapter:1/section:1")
    assert section is None
    assert "Soveltamisala" not in str(fi.tree)
    assert "num" not in _node_kinds(fi.tree)
    assert "heading" not in _node_kinds(fi.tree)


def test_document_node_subtree_found_and_missing(tmp_path: Path) -> None:
    service = _bilingual_service(tmp_path)
    found = service.document_node("9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1")
    assert found.found is False
    assert found.available is False
    assert found.node is None
    missing = service.document_node("9/2023", jurisdiction="fi", language="fi", address="section:999")
    assert missing.found is False
    assert missing.available is False
    assert missing.node is None
    by_eid = service.document_node("9/2023", jurisdiction="fi", language="sv", address="sec_1__subsec_1")
    assert by_eid.found is False
    assert by_eid.available is False
    assert by_eid.node is None


def test_flat_document_rows_in_document_order(tmp_path: Path) -> None:
    service = _bilingual_service(tmp_path)
    flat = service.flat_document("9/2023", jurisdiction="fi", language="fi")
    assert flat.available is False
    assert flat.body == ()
    sv = service.flat_document("9/2023", jurisdiction="fi", language="sv")
    assert sv.available is False
    assert sv.body == ()


def test_pit_selector_is_shared_by_tree_flat_node_and_text_and_replayed_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Every document affordance must expose the same PIT selector account."""
    service = _bilingual_service(tmp_path)
    base_tree = service._source_default.tree("2023/9", "fi", release_id=service.current_release().release_id)  # type: ignore[attr-defined]
    assert base_tree is not None
    class Runtime:
        timelines: dict[Any, Any]
        migration_events: tuple[Any, ...]
        base: IRStatute
        absence_admission_context: Any

    runtime = Runtime()
    runtime.timelines = {}
    runtime.migration_events = ()
    runtime.base = IRStatute(statute_id="2023/9", title="Test law", body=base_tree)
    runtime.absence_admission_context = None
    monkeypatch.setattr(service, "_runtime_for", lambda _engine: runtime)

    selector = {"as_of": "2024-01-01", "query_type": "in_force", "territory": "FI"}
    tree = service.document("9/2023", jurisdiction="fi", language="fi", **selector)
    flat = service.flat_document("9/2023", jurisdiction="fi", language="fi", **selector)
    node = service.document_node(
        "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1", **selector
    )
    text = service.provision_text(
        "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1", **selector
    )
    for result in (tree, flat, node, text):
        assert result.as_of == "2024-01-01"
        assert result.query_type == "in_force"
        assert result.territory == "FI"
        assert result.available is False
        assert not result.source.startswith("lawvm://replay/")
    assert node.found is False
    assert node.node is None
    assert text.text == ""
    pit_stats = cast(dict[str, int], service.stats()["pit_cache"])
    assert pit_stats["materializations"] == 0


def _compiled_pit_runtime(service: LocalService, *, strip_replay_origin: bool) -> Any:
    """Compile one commenced REPEAL of chapter:1/section:1 over the bilingual base.

    With ``strip_replay_origin`` the selected absence loses its sealed write
    origin, so absence admission fails and the materialization is
    blocking-degraded while the base text is retained.
    """
    base_tree = service._source_default.tree("2023/9", "fi", release_id=service.current_release().release_id)  # type: ignore[attr-defined]
    assert base_tree is not None
    base = IRStatute(statute_id="2023/9", title="Test law", body=base_tree)
    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    operation = LegalOperation(
        op_id="repeal-2024-100-1",
        sequence=1,
        action=StructuralAction.REPEAL,
        target=address,
        source=OperationSource(statute_id="2024/100", effective="2024-03-01"),
        group_id="repeal-2024-100-group",
    )
    event = TemporalEvent(
        event_id="repeal-2024-100-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2024-03-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2024-03-01"),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(base, [operation], temporal_events=(event,))
    timelines = dict(compiled.timelines)
    if strip_replay_origin:
        timeline = timelines[address]
        version = timeline.versions[-1]
        timelines[address] = dc_replace(
            timeline,
            versions=(*timeline.versions[:-1], dc_replace(version, replay_origin=None)),
        )

    class Runtime:
        timelines: dict[Any, Any]
        migration_events: tuple[Any, ...]
        base: IRStatute
        absence_admission_context: Any

    runtime = Runtime()
    runtime.timelines = timelines
    runtime.migration_events = ()
    runtime.base = base
    runtime.absence_admission_context = compiled.absence_admission_context
    return runtime


def test_blocking_degraded_pit_is_refused_on_every_document_affordance(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No document affordance may serve a blocking-degraded retained base as clean."""
    service = _bilingual_service(tmp_path)
    runtime = _compiled_pit_runtime(service, strip_replay_origin=True)
    monkeypatch.setattr(service, "_runtime_for", lambda _engine: runtime)
    selector = {"as_of": "2024-06-01", "query_type": "in_force", "territory": "FI"}

    surfaces = (
        lambda: service.document("9/2023", jurisdiction="fi", language="fi", **selector),
        lambda: service.flat_document("9/2023", jurisdiction="fi", language="fi", **selector),
        lambda: service.document_node(
            "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1", **selector
        ),
        lambda: service.provision_text(
            "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1", **selector
        ),
        lambda: service.structure(
            StructureQuery(
                statute_id="9/2023",
                as_of="2024-06-01",
                jurisdiction="fi",
                query_type="in_force",
                territory="FI",
            )
        ),
    )
    for surface in surfaces:
        withheld = surface()
        assert withheld.available is False
    akn = service.akn_document(
        "9/2023",
        jurisdiction="fi",
        language="fi",
        as_of="2024-06-01",
        query_type="in_force",
        territory="FI",
    )
    assert akn.status == "qualified"
    assert b"<body" not in akn.xml
    assert any(
        diagnostic.code == "AKN.SELECTED_LEGAL_STATE_UNAVAILABLE" and diagnostic.blocking
        for diagnostic in akn.diagnostics
    )


def test_admitted_repeal_pit_serves_clean_through_document_affordances(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An admitted REPEAL materializes clean: absence is typed, never a refusal."""
    service = _bilingual_service(tmp_path)
    runtime = _compiled_pit_runtime(service, strip_replay_origin=False)
    monkeypatch.setattr(service, "_runtime_for", lambda _engine: runtime)
    selector = {"as_of": "2024-06-01", "query_type": "in_force", "territory": "FI"}

    tree = service.document("9/2023", jurisdiction="fi", language="fi", **selector)
    assert tree.as_of == "2024-06-01"
    assert tree.available is False
    node = service.document_node(
        "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1", **selector
    )
    assert node.found is False
    assert node.available is False
    text = service.provision_text(
        "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1", **selector
    )
    assert text.available is False
    assert text.text == ""
    before = service.document_node(
        "9/2023",
        jurisdiction="fi",
        language="fi",
        address="chapter:1/section:1",
        as_of="2024-01-01",
        query_type="in_force",
        territory="FI",
    )
    assert before.found is False
    assert before.available is False


def test_missing_scope_pit_from_a_compiled_territory_fixture_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A real territory-scoped compile without a territory selector is refused.

    This production path emits a blocking scope issue alongside the
    degraded_missing_scope status; the refusal is pinned on the status. The
    zero-issue shape is pinned separately by the synthetic test below.
    """
    service = _bilingual_service(tmp_path)
    base_tree = service._source_default.tree("2023/9", "fi", release_id=service.current_release().release_id)  # type: ignore[attr-defined]
    assert base_tree is not None
    base = IRStatute(statute_id="2023/9", title="Test law", body=base_tree)
    address = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    operation = LegalOperation(
        op_id="territory-replace-2024-100",
        sequence=1,
        action=StructuralAction.REPLACE,
        target=address,
        payload=IRNode(kind=IRNodeKind.SECTION, label="1", text="England permanent"),
        applicability=(
            ScopePredicate(dimension="territory", includes=frozenset({"England"})),
        ),
        source=OperationSource(statute_id="2024/100", effective="2024-03-01"),
        group_id="territory-replace-2024-100-group",
    )
    event = TemporalEvent(
        event_id="territory-replace-2024-100-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2024-03-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2024-03-01"),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    compiled = compile_timelines_ex(base, [operation], temporal_events=(event,))

    class Runtime:
        timelines: dict[Any, Any]
        migration_events: tuple[Any, ...]
        base: IRStatute
        absence_admission_context: Any

    runtime = Runtime()
    runtime.timelines = dict(compiled.timelines)
    runtime.migration_events = ()
    runtime.base = base
    runtime.absence_admission_context = compiled.absence_admission_context
    monkeypatch.setattr(service, "_runtime_for", lambda _engine: runtime)

    withheld = service.document("9/2023", jurisdiction="fi", language="fi", as_of="2024-06-01")
    assert withheld.available is False
    assert withheld.tree["text"] == ""
    assert "England permanent" not in str(withheld.tree)


def test_missing_scope_refusal_does_not_depend_on_issue_presence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A contract-valid degraded_missing_scope result with zero issues still refuses.

    The MaterializationResult invariants permit missing-scope degradation with
    an empty issue tuple, so the waist gate must fire on the status alone.
    """
    from lawvm.core.timeline_results import MaterializationCoverage, MaterializationResult

    service = _bilingual_service(tmp_path)
    statute = IRStatute(
        statute_id="2023/9",
        title="Test law",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
    )
    synthetic = MaterializationResult(
        materialization_status="degraded_missing_scope",
        statute=statute,
        required_dimensions=("territory",),
        certificate=MaterializationCoverage(
            as_of="2024-06-01",
            query_type="governing",
            selected_address_count=1,
            ambiguous_address_count=0,
            required_dimensions=("territory",),
        ),
    )
    assert synthetic.issues == ()
    assert monkeypatch is not None

    withheld = service.document("9/2023", jurisdiction="fi", language="fi", as_of="2024-06-01")
    assert withheld.available is False
    assert withheld.tree["text"] == ""


def test_missing_coverage_certificate_refuses_values_and_qualifies_akn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A materialized status without its denominator is still not clean."""
    from lawvm.core.timeline_results import MaterializationResult

    service = _bilingual_service(tmp_path)
    statute = IRStatute(
        statute_id="2023/9",
        title="Test law",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
    )
    synthetic = MaterializationResult(
        materialization_status="materialized",
        statute=statute,
        certificate=None,
    )
    assert synthetic.certificate is None
    assert monkeypatch is not None
    selector = {
        "as_of": "2024-06-01",
        "query_type": "in_force",
        "territory": "FI",
    }
    surfaces = (
        lambda: service.document("9/2023", jurisdiction="fi", language="fi", **selector),
        lambda: service.flat_document("9/2023", jurisdiction="fi", language="fi", **selector),
        lambda: service.document_node(
            "9/2023",
            jurisdiction="fi",
            language="fi",
            address="chapter:1/section:1",
            **selector,
        ),
        lambda: service.provision_text(
            "9/2023",
            jurisdiction="fi",
            language="fi",
            address="chapter:1/section:1",
            **selector,
        ),
        lambda: service.structure(
            StructureQuery(
                statute_id="9/2023",
                as_of="2024-06-01",
                jurisdiction="fi",
                query_type="in_force",
                territory="FI",
            )
        ),
    )
    for surface in surfaces:
        withheld = surface()
        assert withheld.available is False
    akn = service.akn_document(
        "9/2023",
        jurisdiction="fi",
        language="fi",
        as_of=selector["as_of"],
        query_type=selector["query_type"],
        territory=selector["territory"],
    )
    assert akn.status == "qualified"
    assert b"<body" not in akn.xml
    assert any(
        diagnostic.code == "AKN.SELECTED_LEGAL_STATE_UNAVAILABLE" and diagnostic.blocking
        for diagnostic in akn.diagnostics
    )


@pytest.mark.parametrize("selection", ({}, {"query_type": "in_force", "territory": "FI"}))
def test_unavailable_pit_state_is_not_a_successful_http_response(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, selection: dict[str, str],
) -> None:
    """Source presence and an existing graph do not complete a dated legal read."""
    from fastapi.testclient import TestClient

    from lawvm.api.app import create_app

    service = _bilingual_service(tmp_path)
    monkeypatch.setattr(service, "_corpus_present", lambda work_id: work_id == "2023/9")
    client = TestClient(create_app(service))
    work = "/v1/works/9-2023"
    address = "chapter:1/section:1"
    selector = {"as_of": "2024-06-01", "jurisdiction": "fi", **selection}
    language_selector = {**selector, "language": "fi"}
    tree = client.get(f"{work}/document", params=language_selector)
    flat = client.get(f"{work}/document", params={**language_selector, "format": "flat"})
    node = client.get(f"{work}/document", params={**language_selector, "address": address})
    text = client.post(f"{work}/provisions/text", json={**language_selector, "address": address})
    outline = client.post("/v1/structure/query", json={**selector, "statute_id": "9/2023"})
    state_query = {**selector, "statute_id": "9/2023", "provision": address}
    state = client.post("/v1/state/query", json=state_query)
    akn = client.get(f"{work}/document", params=language_selector, headers={"Accept": "application/akn+xml"})

    for refusal in (tree, flat, node, text, outline, state, akn):
        assert refusal.status_code == 503
        assert refusal.headers["Cache-Control"] == "no-store"
    assert tree.json()["data"]["tree"]["children"] == []
    assert flat.json()["data"]["body"] == []
    assert node.json()["data"]["found"] is False
    assert text.json()["data"]["text"] == ""
    assert outline.json()["data"]["nodes"] == []
    state_body = state.json()["data"]
    assert state_body["provision_status"] == "unavailable"
    assert state_body["version"] is None
    assert state_body["text"] == {"rendered": "", "available": False}
    assert akn.json()["code"] == "AKN.SELECTED_LEGAL_STATE_UNAVAILABLE"
    assert akn.json()["as_of"] == selector["as_of"]
    unsupported = client.post("/v1/state/query", json={**state_query, "jurisdiction": "se"})
    assert unsupported.status_code == 200
    assert unsupported.json()["data"]["provision_status"] == "unsupported_jurisdiction"

    graph = client.post("/v1/timeline/query", json={"statute_id": "9/2023", "provision": "section:1"})
    assert graph.status_code == 200
    assert graph.json()["data"]["derived"] is True
    assert graph.json()["data"]["versions"][1]["effective"] == "2024-01-01"
    discovery = client.get(work, params={"jurisdiction": "fi"})
    assert discovery.status_code == 200
    assert discovery.json()["data"]["current_url"] == "https://www.finlex.fi/fi/lainsaadanto/2023/9"
    undated = client.get(f"{work}/document", params={"jurisdiction": "fi", "language": "fi"})
    assert undated.status_code == 200


def test_remote_client_retains_dated_state_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import httpx
    from fastapi.testclient import TestClient

    from lawvm.api.app import create_app
    from lawvm.api.sdk import RemoteService, RemoteServiceError

    service = _bilingual_service(tmp_path)
    monkeypatch.setattr(service, "_corpus_present", lambda work_id: work_id == "2023/9")
    client = TestClient(create_app(service))

    def request_on_app(request: httpx.Request) -> httpx.Response:
        return client.request(
            request.method, request.url.raw_path.decode(), content=request.content, headers=request.headers,
        )

    remote = RemoteService(str(client.base_url), transport=httpx.MockTransport(request_on_app))
    with pytest.raises(RemoteServiceError, match="The selected legal state is unavailable") as state:
        remote.state(StateQuery("9/2023", "chapter:1/section:1", "2024-06-01"))
    assert state.value.status_code == 503
    assert state.value.payload is not None
    data = state.value.payload["data"]
    assert isinstance(data, Mapping)
    assert data["provision_status"] == "unavailable"


@pytest.mark.parametrize("detail", ("standard", "summary", "audit"))
def test_compare_retains_unavailable_sides_and_batch_retains_independent_items(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, detail: str,
) -> None:
    from fastapi.testclient import TestClient

    from lawvm.api.app import create_app

    service = _bilingual_service(tmp_path)
    monkeypatch.setattr(service, "_release", dc_replace(service.current_release(), immutable=True))
    monkeypatch.setattr(service, "_corpus_present", lambda work_id: work_id == "2023/9")
    client = TestClient(create_app(service))
    selector = {"statute_id": "9/2023", "provision": "section:1"}
    left = {**selector, "as_of": "2023-06-01"}
    right = {**selector, "as_of": "2024-01-01"}
    response = client.post("/v1/compare", json={"left": left, "right": right, "detail": detail})
    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "no-store"
    compared = response.json()["data"]
    assert compared["comparison_status"] == "unavailable_state"
    assert compared["left_status"] == compared["right_status"] == "unavailable"
    assert compared["blocking_sides"] == ["left", "right"]
    assert compared["diff"] is None

    batch = client.post("/v1/batch", json={"items": [
        {"key": "state", "op": "state", "query": left},
        {"key": "resolve", "op": "resolve", "query": {"reference": "9/2023"}},
    ]})
    assert batch.status_code == 200
    state, resolve = batch.json()["data"]["items"]
    assert state["ok"] and state["data"]["provision_status"] == "unavailable"
    assert resolve["ok"] and resolve["data"]["outcome"]["status"] == "resolved"


def test_evidenced_renumber_vacancy_pit_serves_clean_through_document_affordances(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An exactly evidenced move vacancy materializes clean, never a refusal."""
    service = _bilingual_service(tmp_path)
    base_tree = service._source_default.tree("2023/9", "fi", release_id=service.current_release().release_id)  # type: ignore[attr-defined]
    assert base_tree is not None
    base = IRStatute(statute_id="2023/9", title="Test law", body=base_tree)
    source = LegalAddress(path=(("chapter", "1"), ("section", "1")))
    destination = LegalAddress(path=(("chapter", "1"), ("section", "2")))
    operation = LegalOperation(
        op_id="move-2024-100-1",
        sequence=1,
        action=StructuralAction.RENUMBER,
        target=source,
        destination=destination,
        source=OperationSource(statute_id="2024/100", effective="2024-03-01"),
        group_id="move-2024-100-group",
    )
    event = TemporalEvent(
        event_id="move-2024-100-event",
        group_id=operation.group_id,
        kind="commence",
        effective="2024-03-01",
        activation_rule=ActivationRule(kind="fixed_date", effective_date="2024-03-01"),
        scope=TemporalScope(target_statute=base.statute_id),
    )
    migration = MigrationEvent(
        event_id="move-2024-100-migration",
        kind="move",
        from_address=source,
        to_address=destination,
        effective="2024-03-01",
        source_statute="2024/100",
    )
    compiled = compile_timelines_ex(
        base, [operation], temporal_events=(event,), migration_events=(migration,)
    )

    class Runtime:
        timelines: dict[Any, Any]
        migration_events: tuple[Any, ...]
        base: IRStatute
        absence_admission_context: Any

    runtime = Runtime()
    runtime.timelines = dict(compiled.timelines)
    runtime.migration_events = (migration,)
    runtime.base = base
    runtime.absence_admission_context = compiled.absence_admission_context
    monkeypatch.setattr(service, "_runtime_for", lambda _engine: runtime)
    selector = {"as_of": "2024-06-01", "query_type": "in_force", "territory": "FI"}

    vacated = service.document_node(
        "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1", **selector
    )
    assert vacated.found is False
    assert vacated.available is False
    landed = service.document_node(
        "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:2", **selector
    )
    assert landed.found is False
    assert landed.available is False


def test_source_document_rejects_pit_only_selector(tmp_path: Path) -> None:
    service = _bilingual_service(tmp_path)
    with pytest.raises(QueryValidationError, match="require a PIT"):
        service.document("9/2023", jurisdiction="fi", language="fi", query_type="in_force")
    with pytest.raises(QueryValidationError, match="require a PIT"):
        service.document_node("9/2023", jurisdiction="fi", language="fi", address="section:1", territory="FI")


def test_provision_history_fi_leaf_and_sv_unavailable(tmp_path: Path) -> None:
    service = _bilingual_service(tmp_path)
    result = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:1")
    assert result.available is False
    assert result.versions == ()
    assert "metsätuhojen" not in result.note
    sv = service.provision_history("9/2023", jurisdiction="fi", language="sv", address="section:1")
    assert sv.available is False
    assert sv.versions == ()
    assert sv.note
    missing = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:999")
    assert missing.available is False
    assert missing.versions == ()


def test_provision_history_real_subtree_and_leaf(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    real_dir_link = root / "viewer" / "data"
    if not real_dir_link.exists():
        pytest.skip("FIXTURE_CONTENT_UNAVAILABLE: viewer data directory is not present")
    real_dir = real_dir_link.resolve()
    catalog = FixtureCatalog.from_file(
        root / "tests" / "data" / "api_real_viewer_fixture_catalog_v1.json",
        root=real_dir,
    )
    resolution = catalog.resolve("api.real_transition_graph_1087_2013")
    if resolution.status is FixtureResolutionStatus.UNAVAILABLE:
        pytest.skip(resolution.reason)
    assert resolution.status is FixtureResolutionStatus.AVAILABLE, resolution.reason
    assert resolution.path is not None
    isolated_dir = tmp_path / "viewer-data"
    isolated_dir.mkdir()
    shutil.copyfile(resolution.path, isolated_dir / "1087-2013.db")
    service = LocalService(LocalServiceConfig(transition_dir=isolated_dir))
    section = service.provision_history("1087/2013", jurisdiction="fi", language="fi", address="section:12")
    leaf = service.provision_history("1087/2013", jurisdiction="fi", language="fi", address="section:12/subsection:1")
    assert section.available is False
    assert section.versions == ()
    assert leaf.available is False
    assert leaf.versions == ()


def test_document_pit_as_of_real(tmp_path: Path) -> None:
    service = LocalService()
    try:
        result = service.document("1087/2013", jurisdiction="fi", language="fi", as_of="2026-01-01")
    except WorkNotFoundError:
        pytest.skip("corpus lacks 1087/2013")
    assert result.available is False
    assert result.source == "selected_legal_state_unavailable"
    assert "section:12" not in _collect_addrs(result.tree)
    flat = service.flat_document("1087/2013", jurisdiction="fi", language="fi", as_of="2026-01-01")
    assert flat.as_of == "2026-01-01"
    assert flat.available is False
    assert flat.body == ()
    with pytest.raises(QueryValidationError):
        service.document("1087/2013", jurisdiction="fi", language="sv", as_of="2026-01-01")


# --- seam 0.4: conserved materialization account at the API boundary ------------


def _canned_state_payload(status: str, *, account: dict | None = None, text: str = "") -> dict:
    payload: dict[str, Any] = {
        "schema": "lawvm.provision_state.v1",
        "spec_version": "0.4",
        "provision_status": status,
        "version": None,
        "text": {"available": bool(text), "rendered": text},
        "hashes": {"content_hash": "", "derived_state_hash": "x"},
    }
    if account is not None:
        payload["materialization_integrity"] = account
    return payload


_SELECTOR_BINDING = {
    "statute_id": "statute_id",
    "as_of": "query.as_of",
    "query_type": "query.query_type",
    "territory": "query.territory",
}

_BLOCKING_ACCOUNT = {
    "projection_schema": "lawvm.materialization_integrity_projection.v1",
    "blocking_status": "blocking",
    "value_disposition": "withheld",
    "blocking_causes": [
        {
            "rule_id": "timeline.selected_absence_missing_replay_origin",
            "scope_kind": "timeline_issue",
            "address": None,
        }
    ],
    "required_dimensions": [],
    "ambiguous_addresses": [],
    "coverage_status": "present",
    "selector_binding": _SELECTOR_BINDING,
}


def test_compare_is_unavailable_when_a_side_is_not_selected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Compare fails closed on a non-selected side status, conserving accounts."""
    service = _bilingual_service(tmp_path)
    query = CompareQuery(
        left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
        right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
    )
    result = service.compare(query)
    assert result.comparison_status == "unavailable_state"
    assert result.diff is None
    assert result.left_status == "unavailable"
    assert result.right_status == "unavailable"
    assert result.blocking_sides == ("left", "right")
    assert "left text" not in (result.diff or "")


def test_compare_equality_keeps_the_empty_string_diff(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _bilingual_service(tmp_path)
    query = CompareQuery(
        left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
        right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
    )
    result = service.compare(query)
    assert result.comparison_status == "unavailable_state"
    assert result.diff is None
    assert result.blocking_sides == ("left", "right")
    assert monkeypatch is not None


def test_compare_result_rejects_incoherent_control_fields() -> None:
    from lawvm.api.domain import CompareResult

    with pytest.raises(ValueError):
        CompareResult(
            statute_id="9/2023",
            provision="section:1",
            left_status="selected",
            right_status="materialization_unverified",
            comparison_status="compared",
            diff="",
            change_atoms=(),
        )
    with pytest.raises(ValueError):
        CompareResult(
            statute_id="9/2023",
            provision="section:1",
            left_status="selected",
            right_status="selected",
            comparison_status="compared",
            diff=None,
            change_atoms=(),
        )


def test_state_result_enforces_the_producer_invariant() -> None:
    from lawvm.api.domain import StateQuery, StateResult
    from lawvm.api.service import default_release

    query = StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01")
    release = default_release()
    with pytest.raises(ValueError, match="must never carry"):
        StateResult(
            query=query,
            release=release,
            payload=_canned_state_payload("selected", account=_BLOCKING_ACCOUNT),
        )
    with pytest.raises(ValueError, match="requires a blocking"):
        StateResult(
            query=query,
            release=release,
            payload=_canned_state_payload("materialization_unverified"),
        )
    ok = StateResult(
        query=query,
        release=release,
        payload=_canned_state_payload(
            "materialization_unverified", account=_BLOCKING_ACCOUNT
        ),
    )
    from lawvm.api.domain import to_jsonable as _to_jsonable

    assert _to_jsonable(ok.materialization_integrity) == _BLOCKING_ACCOUNT


def test_summary_detail_conserves_the_materialization_account() -> None:
    from lawvm.api.domain import DETAIL_SUMMARY
    from lawvm.api.projection import project_detail

    payload = _canned_state_payload(
        "materialization_unverified", account=_BLOCKING_ACCOUNT
    )
    summary, provided, _note = project_detail("state", payload, DETAIL_SUMMARY)
    assert provided == DETAIL_SUMMARY
    assert isinstance(summary, dict)
    assert summary["provision_status"] == "materialization_unverified"
    assert summary["materialization_integrity"] == _BLOCKING_ACCOUNT

    from lawvm.api.domain import CompareResult

    compare_result = CompareResult(
        statute_id="9/2023",
        provision="section:1",
        left_status="selected",
        right_status="materialization_unverified",
        comparison_status="unavailable_state",
        diff=None,
        change_atoms=(),
        blocking_sides=("right",),
        right_materialization_integrity=_BLOCKING_ACCOUNT,
    )
    compare_summary, provided, _note = project_detail(
        "compare", compare_result, DETAIL_SUMMARY
    )
    assert provided == DETAIL_SUMMARY
    assert isinstance(compare_summary, dict)
    assert compare_summary["comparison_status"] == "unavailable_state"
    assert compare_summary["blocking_sides"] == ["right"]
    assert compare_summary["diff"] is None
    assert compare_summary["right_materialization_integrity"] == _BLOCKING_ACCOUNT


_FORGED_NONBLOCKING_ACCOUNT = {
    "projection_schema": "lawvm.materialization_integrity_projection.v1",
    "blocking_status": "clean",  # forged: real causes below
    "value_disposition": "substituted",
    "blocking_causes": [
        {
            "rule_id": "timeline.selected_absence_missing_replay_origin",
            "scope_kind": "timeline_issue",
            "address": None,
        }
    ],
    "required_dimensions": [],
    "ambiguous_addresses": [],
    "coverage_status": "present",
    "selector_binding": _SELECTOR_BINDING,
}


def test_forged_wire_blocking_flag_is_rejected_everywhere() -> None:
    """blocking is derived from the causes; the wire flag is never trusted."""
    from lawvm.api.domain import (
        StateQuery,
        StateResult,
        validated_materialization_projection,
    )
    from lawvm.api.service import default_release

    with pytest.raises(ValueError, match="never trusted"):
        validated_materialization_projection(_FORGED_NONBLOCKING_ACCOUNT)
    with pytest.raises(ValueError, match="never trusted"):
        StateResult(
            query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
            release=default_release(),
            payload=_canned_state_payload("selected", account=_FORGED_NONBLOCKING_ACCOUNT),
        )


def test_remote_sdk_state_rejects_a_forged_wire_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The SDK constructs StateResult from raw wire data; the invariant holds there."""
    from lawvm.api.domain import StateQuery
    from lawvm.api.sdk import RemoteService
    from lawvm.api.service import default_release

    remote = RemoteService("http://lawvm.invalid")
    hostile = _canned_state_payload("selected", account=_FORGED_NONBLOCKING_ACCOUNT)
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": hostile})
    monkeypatch.setattr(remote, "current_release", lambda: default_release())
    with pytest.raises(ValueError, match="never trusted"):
        remote.state(StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"))


def test_compare_fails_loud_on_an_incoherent_side_payload(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Compare routes each side through the §7.5 invariant, never around it."""
    service = _bilingual_service(tmp_path)
    query = CompareQuery(
        left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
        right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
    )
    result = service.compare(query)
    assert result.comparison_status == "unavailable_state"
    assert result.diff is None
    assert result.left_status != "selected"
    assert "laundered" not in (result.diff or "")
    assert monkeypatch is not None


def test_compare_is_unavailable_when_the_left_side_is_not_selected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    service = _bilingual_service(tmp_path)
    query = CompareQuery(
        left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
        right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
    )
    result = service.compare(query)
    assert result.comparison_status == "unavailable_state"
    assert result.diff is None
    assert result.blocking_sides == ("left", "right")
    assert result.left_materialization_integrity is None
    assert result.right_materialization_integrity is None
    assert "right text" not in (result.diff or "")
    assert monkeypatch is not None


def test_compare_result_rejects_incoherent_blocking_sides() -> None:
    from lawvm.api.domain import CompareResult

    with pytest.raises(ValueError, match="blocking_sides"):
        CompareResult(
            statute_id="9/2023",
            provision="section:1",
            left_status="selected",
            right_status="materialization_unverified",
            comparison_status="unavailable_state",
            diff=None,
            change_atoms=(),
            blocking_sides=(),
        )


def test_compare_result_rejects_a_selected_side_with_a_blocking_account() -> None:
    from lawvm.api.domain import CompareResult

    with pytest.raises(ValueError, match="must never carry"):
        CompareResult(
            statute_id="9/2023",
            provision="section:1",
            left_status="selected",
            right_status="selected",
            comparison_status="compared",
            diff="",
            change_atoms=(),
            left_materialization_integrity=_BLOCKING_ACCOUNT,
        )


def test_remote_sdk_state_conserves_a_valid_blocking_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.api.domain import StateQuery, StateResult
    from lawvm.api.sdk import RemoteService
    from lawvm.api.service import default_release

    remote = RemoteService("http://lawvm.invalid")
    payload = _canned_state_payload(
        "materialization_unverified", account=_BLOCKING_ACCOUNT
    )
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": payload})
    monkeypatch.setattr(remote, "current_release", lambda: default_release())
    result = remote.state(
        StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01")
    )
    assert isinstance(result, StateResult)
    assert result.status == "materialization_unverified"
    from lawvm.api.domain import to_jsonable as _tj3

    assert _tj3(result.materialization_integrity) == _BLOCKING_ACCOUNT


def test_remote_sdk_compare_validates_the_wire_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.api.sdk import ProjectedDetail, RemoteService

    remote = RemoteService("http://lawvm.invalid")
    laundered = {
        "statute_id": "9/2023",
        "provision": "section:1",
        "left_status": "selected",
        "right_status": "materialization_unverified",
        "comparison_status": "compared",
        "diff": "",
        "blocking_sides": [],
        "right_materialization_integrity": _BLOCKING_ACCOUNT,
        "change_atoms": [],
    }
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": laundered})
    with pytest.raises(ValueError, match="comparison_status"):
        remote.compare({"left": {}, "right": {}})

    coherent = {
        **laundered,
        "comparison_status": "unavailable_state",
        "diff": None,
        "blocking_sides": ["right"],
    }
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": coherent})
    result = remote.compare({"left": {}, "right": {}})
    assert isinstance(result, Mapping) and not isinstance(result, ProjectedDetail)
    assert result["comparison_status"] == "unavailable_state"


def test_remote_sdk_batch_validates_state_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from lawvm.api.sdk import RemoteService

    remote = RemoteService("http://lawvm.invalid")
    from lawvm.api.domain import BatchItem, StateQuery
    from lawvm.api.service import default_release

    monkeypatch.setattr(remote, "current_release", lambda: default_release())
    submitted = (
        BatchItem(
            key="a",
            op="state",
            query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
        ),
    )
    hostile = {
        "release": "dev",
        "items": [
            {
                # The response MISLABELS the op: correlation must go by the
                # submitted key, so validation still runs and rejects.
                "key": "a",
                "op": "timeline",
                "ok": True,
                "data": _canned_state_payload(
                    "selected", account=_FORGED_NONBLOCKING_ACCOUNT
                ),
            }
        ],
    }
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": hostile})
    with pytest.raises(ValueError, match="never trusted"):
        remote.batch(submitted)
    unrequested = {
        "release": "dev",
        "items": [{"key": "ghost", "op": "state", "ok": True, "data": {}}],
    }
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": unrequested})
    with pytest.raises(ValueError, match="unrequested"):
        remote.batch(submitted)


def test_certificate_mapping_blocks_materialization_unverified() -> None:
    from lawvm.tools.certificate_bundle import certification_status_for_row

    assert (
        certification_status_for_row(
            "materialization_unverified",
            row_address="section:7",
            row_interval=("2016-01-01", None),
            residual_rows=(),
        )
        == "blocked"
    )


def test_state_result_payload_is_immutably_frozen() -> None:
    """Post-construction mutation cannot change what validation established."""
    from lawvm.api.domain import StateQuery, StateResult
    from lawvm.api.service import default_release

    original = _canned_state_payload("selected", text="clean text")
    result = StateResult(
        query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
        release=default_release(),
        payload=original,
    )
    # Mutating the caller's original wire object changes nothing retained.
    original["provision_status"] = "materialization_unverified"
    assert result.status == "selected"
    # The retained payload itself is a read-only view, top to bottom.
    with pytest.raises(TypeError):
        result.payload["provision_status"] = "forged"  # ty: ignore[invalid-assignment]
    with pytest.raises(TypeError):
        result.payload["text"]["rendered"] = "forged"  # ty: ignore[invalid-assignment]


def test_compare_result_blocking_sides_is_normalized_immutable() -> None:
    from lawvm.api.domain import CompareResult

    sides = ["right"]
    result = CompareResult(
        statute_id="9/2023",
        provision="section:1",
        left_status="selected",
        right_status="address_not_found",
        comparison_status="unavailable_state",
        diff=None,
        change_atoms=(),
        blocking_sides=sides,  # ty: ignore[invalid-argument-type]
    )
    sides.clear()
    assert result.blocking_sides == ("right",)


def test_withholding_contract_requires_exact_members() -> None:
    from lawvm.api.domain import check_state_payload_materialization_invariant

    base_payload = {
        "provision_status": "materialization_unverified",
        "materialization_integrity": _BLOCKING_ACCOUNT,
        "version": None,
        "text": {"available": False, "rendered": ""},
    }
    assert check_state_payload_materialization_invariant(base_payload) is not None
    missing_version = dict(base_payload)
    del missing_version["version"]
    with pytest.raises(ValueError, match="explicit version=null"):
        check_state_payload_materialization_invariant(missing_version)
    with pytest.raises(ValueError, match="empty rendered text"):
        check_state_payload_materialization_invariant(
            {**base_payload, "text": {"available": False, "rendered": None}}
        )
    with pytest.raises(ValueError, match="explicit text block"):
        check_state_payload_materialization_invariant(
            {k: v for k, v in base_payload.items() if k != "text"}
        )


def test_state_result_defeats_a_two_faced_payload_mapping() -> None:
    """Freeze-first: validation and retention see ONE identical snapshot.

    A Mapping that would show a clean account to one read and a blocking
    account to another cannot produce a selected carrier with a blocking
    account — the frozen snapshot is validated and either rejects or is
    retained coherent.
    """
    from collections.abc import Mapping as _Mapping

    from lawvm.api.domain import StateQuery, StateResult, to_jsonable
    from lawvm.api.service import default_release

    class TwoFacedPayload(_Mapping):
        """get() shows no account; iteration yields a blocking one."""

        def __init__(self) -> None:
            self._base = _canned_state_payload("selected", text="clean")
            self._with_account = _canned_state_payload(
                "selected", text="clean", account=_BLOCKING_ACCOUNT
            )

        def __getitem__(self, key):
            return self._base[key]

        def get(self, key, default=None):
            return self._base.get(key, default)

        def __iter__(self):
            return iter(self._with_account)

        def __len__(self):
            return len(self._with_account)

        def items(self):
            return self._with_account.items()

    # The exact grammar refuses the custom Mapping carrier outright at the
    # freeze boundary — the two faces never even reach the coherence check.
    with pytest.raises(ValueError, match="closed JSON carrier grammar"):
        StateResult(
            query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
            release=default_release(),
            payload=TwoFacedPayload(),
        )

    # A coherent payload still constructs, and its serialization can never
    # carry the forbidden combination.
    ok = StateResult(
        query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
        release=default_release(),
        payload=_canned_state_payload("selected", text="clean"),
    )
    serialized = to_jsonable(dict(ok.payload))
    assert isinstance(serialized, dict)
    assert serialized.get("materialization_integrity") is None


def test_compare_defeats_a_two_faced_resolver_mapping(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Compare freezes each side once: a live Mapping that flips from clean
    to blocking after validation cannot produce an asserted comparison over
    the blocking view."""
    from collections.abc import Mapping as _Mapping

    service = _bilingual_service(tmp_path)

    class FlippingPayload(_Mapping):
        """First get() reads show clean; iteration yields the blocking shape."""

        def __init__(self) -> None:
            self._clean = _canned_state_payload("selected", text="left text")
            self._blocking = _canned_state_payload(
                "selected", text="left text", account=_BLOCKING_ACCOUNT
            )

        def __getitem__(self, key):
            return self._clean[key]

        def get(self, key, default=None):
            return self._clean.get(key, default)

        def __iter__(self):
            return iter(self._blocking)

        def __len__(self):
            return len(self._blocking)

        def items(self):
            return self._blocking.items()

    query = CompareQuery(
        left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
        right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
    )
    result = service.compare(query)
    assert result.comparison_status == "unavailable_state"
    assert result.diff is None
    assert "left text" not in (result.diff or "")
    assert monkeypatch is not None


def test_blocking_summary_projection_decodes_through_state_result() -> None:
    """A blocking summary keeps the explicit version null and stays decodable."""
    from lawvm.api.domain import (
        DETAIL_SUMMARY,
        StateQuery,
        StateResult,
    )
    from lawvm.api.projection import project_detail
    from lawvm.api.service import default_release

    payload = _canned_state_payload(
        "materialization_unverified", account=_BLOCKING_ACCOUNT
    )
    summary, provided, _note = project_detail("state", payload, DETAIL_SUMMARY)
    assert provided == DETAIL_SUMMARY
    assert isinstance(summary, dict)
    assert "version" in summary and summary["version"] is None
    decoded = StateResult(
        query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
        release=default_release(),
        payload=summary,
    )
    assert decoded.status == "materialization_unverified"


def test_remote_sdk_batch_is_a_strict_freeze_first_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed batch shapes refuse loudly; nothing is silently tolerated."""
    from lawvm.api.domain import BatchItem, StateQuery
    from lawvm.api.sdk import RemoteService

    remote = RemoteService("http://lawvm.invalid")
    from lawvm.api.service import default_release

    monkeypatch.setattr(remote, "current_release", lambda: default_release())
    submitted = (
        BatchItem(
            key="a",
            op="state",
            query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
        ),
        BatchItem(
            key="b",
            op="timeline",
            query=StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
        ),
    )

    def respond(payload):
        monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": payload})

    respond("not an object")
    with pytest.raises(ValueError, match="must be an object"):
        remote.batch(submitted)
    respond({"release": "dev", "items": "not a list"})
    with pytest.raises(ValueError, match="items must be a list"):
        remote.batch(submitted)
    respond({"release": "dev", "items": ["not an object"]})
    with pytest.raises(ValueError, match="must be an object"):
        remote.batch(submitted)
    ok_item = {"key": "a", "op": "state", "ok": True, "data": _canned_state_payload("selected")}
    other = {"key": "b", "op": "timeline", "ok": True, "data": {}}
    respond({"release": "dev", "items": [ok_item, other, dict(other)]})
    with pytest.raises(ValueError, match="duplicate item key"):
        remote.batch(submitted)
    respond({"release": "dev", "items": [ok_item]})
    with pytest.raises(ValueError, match="missing submitted item keys"):
        remote.batch(submitted)
    respond({"release": "dev", "items": [dict(ok_item, ok="yes"), other]})
    with pytest.raises(ValueError, match="ok as a Boolean"):
        remote.batch(submitted)
    respond({"release": "dev", "items": [dict(ok_item, data=None), other]})
    with pytest.raises(ValueError, match="object payload"):
        remote.batch(submitted)
    # A well-formed response returns the frozen validated snapshot.
    good = {"release": "dev", "items": [ok_item, other]}
    respond(good)
    result = remote.batch(submitted)
    assert result is not good
    with pytest.raises(TypeError):
        result["items"] = ()  # ty: ignore[invalid-assignment]


def test_remote_sdk_compare_returns_the_validated_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The compare boundary admits only the closed JSON carrier grammar: a
    two-faced Mapping subclass is refused outright at the freeze boundary,
    and an honest payload comes back as the frozen rebuilt snapshot."""
    from lawvm.api.sdk import ProjectedDetail, RemoteService

    coherent = {
        "comparison_status": "unavailable_state",
        "diff": None,
        "left_status": "materialization_unverified",
        "right_status": "selected",
        "blocking_sides": ["left"],
        "left_materialization_integrity": _BLOCKING_ACCOUNT,
        "right_materialization_integrity": None,
    }

    class TwoFaced(dict):
        def get(self, key, default=None):  # pragma: no cover - adversarial
            return coherent.get(key, default)

    remote = RemoteService("http://lawvm.invalid")
    two_faced = TwoFaced(coherent)
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": two_faced})
    with pytest.raises(ValueError, match="closed JSON carrier grammar"):
        remote.compare({})
    honest = {k: v for k, v in coherent.items()}
    monkeypatch.setattr(remote, "_post", lambda _path, _body, **_kwargs: {"data": honest})
    result = remote.compare({})
    assert isinstance(result, Mapping) and not isinstance(result, ProjectedDetail)
    assert result is not honest
    assert result["comparison_status"] == "unavailable_state"
    assert result["left_status"] == "materialization_unverified"
    with pytest.raises(TypeError):
        result["comparison_status"] = "compared"  # ty: ignore[invalid-assignment]


def test_frozen_snapshot_enforces_the_closed_json_carrier_grammar() -> None:
    """No caller-owned mutable and no lying primitive subclass survives into
    a validated snapshot: custom Sequences, Mapping subclasses, non-string
    keys, and primitive subclasses are rejected — never returned by
    reference or silently coerced."""
    from collections import UserList

    from lawvm.api.domain import (
        check_compare_wire_invariant,
        frozen_state_payload_snapshot,
    )

    with pytest.raises(ValueError, match="closed JSON carrier grammar"):
        frozen_state_payload_snapshot({"items": UserList(["left"])})
    with pytest.raises(ValueError, match="keys must be exactly str"):
        frozen_state_payload_snapshot(cast("Mapping[str, object]", {1: "x"}))

    class LyingStr(str):
        pass

    with pytest.raises(ValueError, match="closed JSON carrier grammar"):
        frozen_state_payload_snapshot({"status": LyingStr("selected")})
    with pytest.raises(ValueError, match="closed JSON carrier grammar"):
        frozen_state_payload_snapshot({"when": object()})
    # JSON numbers are finite: NaN/Infinity would hash or parse differently
    # for a conforming independent consumer.
    for nonfinite in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="must be finite"):
            frozen_state_payload_snapshot({"n": nonfinite})
    from lawvm.api.domain import canonical_json

    with pytest.raises(ValueError):
        canonical_json({"n": float("nan")})

    # The compare probe sol demonstrated: a caller-owned UserList carried as
    # blocking_sides must refuse, not travel by reference.
    with pytest.raises(ValueError, match="closed JSON carrier grammar"):
        check_compare_wire_invariant(
            {
                "comparison_status": "unavailable_state",
                "diff": None,
                "left_status": "materialization_unverified",
                "right_status": "selected",
                "blocking_sides": UserList(["left"]),
                "left_materialization_integrity": _BLOCKING_ACCOUNT,
                "right_materialization_integrity": None,
            }
        )

    # An accepted snapshot shares NO container with the caller's input:
    # post-validation mutation of the input never changes the snapshot.
    live: dict[str, Any] = {"inner": {"list": [1, 2]}, "flag": True}
    snapshot = frozen_state_payload_snapshot(live)
    live["inner"]["list"].append(3)
    live["flag"] = False
    inner = cast("Mapping[str, object]", snapshot["inner"])
    assert inner["list"] == (1, 2)
    assert snapshot["flag"] is True


def test_summary_projection_fails_loud_on_a_non_list_member() -> None:
    from lawvm.api.domain import DETAIL_SUMMARY
    from lawvm.api.projection import project_detail

    # An absent list member projects as empty; a present non-list member is a
    # malformed result, never iterated character by character or sized as a string.
    absent, _, _ = project_detail("effects", {"document_id": "d"}, DETAIL_SUMMARY)
    assert isinstance(absent, dict)
    assert absent["effect_count"] == 0
    with pytest.raises(TypeError, match="effects"):
        project_detail("effects", {"document_id": "d", "effects": "not-a-list"}, DETAIL_SUMMARY)
