"""LocalService over real seams: resolve, transition-graph reader, and the
provision-state seam (corpus-backed, local — no network)."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from lawvm.api import domain
from lawvm.api.service import (
    LocalService,
    LocalServiceConfig,
    TransitionGraphCatalogError,
    WorkNotFoundError,
)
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

from tests.api_support import make_synthetic_transition_db, make_transition_dir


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
    summary = service.work("9/2023")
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
    summary = service.work("2023/9")

    assert summary is not None
    assert summary.statute_id == "9/2023"
    assert summary.jurisdiction == "fi"
    assert service.export_file("tg-9-2023") == database.resolve()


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
    assert service.work("9/2023") is None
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
    assert v2.content_hash == "HASH2"
    assert v2.source_id == "100/2024"
    assert v2.source_ref == "HE 42/2023 vp"


def test_capabilities_and_release() -> None:
    service = LocalService()
    caps = service.capabilities()
    assert caps.api_version == "v1"
    assert caps.jurisdiction == "fi"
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
    """Drive the real provision-state seam through the service (corpus-backed)."""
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
    assert result.status == "selected", result.status
    assert result.spec_version
    assert result.payload["statute_id"] in ("2011/805", "805/2011")
    # deterministic serialization stays JSON-safe
    to_jsonable(dict(result.payload))


def test_state_compile_is_single_flight_per_statute(monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier, Event, Lock

    compile_started = Event()
    release_compile = Event()
    calls_lock = Lock()
    compile_calls: list[str] = []

    class FakeRuntime:
        def resolve(self, **_kwargs: object) -> dict[str, object]:
            return {"status": "selected"}

    def compile_runtime(*, statute_id: str) -> FakeRuntime:
        with calls_lock:
            compile_calls.append(statute_id)
        compile_started.set()
        assert release_compile.wait(timeout=5)
        return FakeRuntime()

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
    callers_ready = Barrier(8)

    def run_query() -> str:
        callers_ready.wait(timeout=5)
        return service.state(query).status

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(run_query) for _ in range(8)]
        assert compile_started.wait(timeout=5)
        release_compile.set()
        assert [future.result(timeout=5) for future in futures] == ["selected"] * 8

    assert compile_calls == ["2023/9"]
    cache_stats = cast(dict[str, object], service.stats()["runtime_cache"])
    assert cache_stats["compiles"] == 1


def test_default_corpus_probe_uses_exact_source_lookup_only(monkeypatch: pytest.MonkeyPatch) -> None:
    source_lookups: list[str] = []

    class FakeCorpus:
        def read_source(self, statute_id: str) -> None:
            source_lookups.append(statute_id)
            return None

        def read_oracle(self, _statute_id: str) -> bytes | None:
            raise AssertionError("user text must not reach oracle glob lookup")

    monkeypatch.setattr("lawvm.finland.corpus._get_corpus_store", lambda: FakeCorpus())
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


def test_structure_from_display_nodes(tmp_path: Path) -> None:
    result = _service(tmp_path).structure(StructureQuery(statute_id="9/2023", as_of="2024-01-01"))
    assert result.statute_id == "9/2023"
    addrs = [n.address for n in result.nodes]
    assert addrs == ["section:1", "section:2"]
    assert result.nodes[0].heading == "Soveltamisala"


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
    assert len(result.hits) >= 1
    hit = result.hits[0]
    assert hit.work_id == "9/2023"
    assert hit.address in {"section:1", "section:2"}
    assert "metsätuhojen" in hit.snippet.lower()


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
    assert len(first.hits) == 1
    assert first.scan_complete is False
    assert first.has_more is True
    assert first.works_inspected >= 1
    assert first.bytes_inspected > 0
    assert first.next_cursor is not None
    second = service.search(SearchQuery(q="metsätuhojen", max_hits=1, cursor=first.next_cursor))
    assert len(second.hits) == 1
    assert {h.address for h in first.hits} | {h.address for h in second.hits} == {"section:1", "section:2"}
    complete = service.search(SearchQuery(q="metsätuhojen", max_hits=10))
    assert complete.scan_complete is True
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
