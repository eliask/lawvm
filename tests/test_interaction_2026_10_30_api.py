"""Interaction-review API fixes (2026-10-30), driven through service and HTTP."""


import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lawvm.api.app import create_app
from lawvm.api.domain import (
    CompareQuery,
    EventsQuery,
    SearchQuery,
    StateQuery,
    StateSelector,
    StructureQuery,
    TimelineQuery,
    to_jsonable,
)
from lawvm.api.sdk import ProjectedDetail, RemoteService, RemoteServiceError
from lawvm.api.service import (
    ContentBlobUndecodable,
    LocalService,
    LocalServiceConfig,
    StructureDateNotCheckpoint,
    WorkVersionsResultWithFailures,
    pit_materialization_cache_key,
)
from tests.api_support import make_synthetic_family_db, make_synthetic_transition_db, make_transition_dir


def _selected_payload(engine_id: str, provision: str, as_of: str, query_type: str) -> dict[str, object]:
    return {
        "schema": "lawvm.provision_state.v1",
        "spec_version": "0.4",
        "provision_status": "selected",
        "statute_id": engine_id,
        "provision": provision,
        "as_of": as_of,
        "query_type": query_type,
        "version": {"effective": "0000-00-00", "content_state": "live"},
        "text": {"available": True, "rendered": "Esimerkkiteksti"},
        "hashes": {"content_hash": "c", "derived_state_hash": "d"},
    }


def _service(tmp_path: Path) -> LocalService:
    return LocalService(LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)))


def test_include_ir_reaches_the_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(tmp_path)
    seen: dict[str, object] = {}

    class _Runtime:
        def resolve(self, **kwargs: object) -> dict[str, object]:
            seen.update(kwargs)
            return _selected_payload("9/2023", str(kwargs["provision"]), str(kwargs["as_of"]), str(kwargs["query_type"]))

    monkeypatch.setattr(service, "_runtime_for", lambda _engine: _Runtime())
    service._corpus_present = lambda _engine: True
    service.state(
        StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01", include_ir=True)
    )
    assert seen["include_ir"] is True


def test_diachronic_cursor_reaches_later_blobs_and_corrupt_json_fails(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    path = directory / "9-2023.db"
    make_synthetic_transition_db(path)

    def blob(label: str) -> bytes:
        return json.dumps(
            {"text": label, "children": [], "kind": "content", "attrs": {}, "label": None}
        ).encode()

    con = sqlite3.connect(path)
    con.execute("DELETE FROM content_blobs")
    con.execute("DELETE FROM active_at")
    con.executemany(
        "INSERT INTO content_blobs VALUES (?, ?)",
        [("h-a", blob("needleword alpha")), ("h-b", blob("needleword beta")), ("h-c", blob("needleword gamma"))],
    )
    con.executemany(
        "INSERT INTO active_at VALUES (?, ?, ?, ?)",
        [
            ("2024-01-01", "section:a", "h-a", None),
            ("2024-01-01", "section:b", "h-b", None),
            ("2024-01-01", "section:c", "h-c", None),
        ],
    )
    con.commit()
    con.close()
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    first = service.search(SearchQuery(q="needleword", max_hits=1))
    assert [hit.address for hit in first.hits] == ["section:a"]
    assert first.scan_complete is False
    assert first.has_more is True
    assert first.next_cursor is not None
    second = service.search(SearchQuery(q="needleword", max_hits=1, cursor=first.next_cursor))
    assert [hit.address for hit in second.hits] == ["section:b"]
    assert second.scan_complete is False
    third = service.search(SearchQuery(q="needleword", max_hits=1, cursor=second.next_cursor))
    assert [hit.address for hit in third.hits] == ["section:c"]
    assert third.scan_complete is True

    con = sqlite3.connect(path)
    con.execute("INSERT INTO content_blobs VALUES (?, ?)", ("h-bad", b"{"))
    con.commit()
    con.close()
    # A new service sees the corrupt blob. Hash order puts h-a first, so a
    # one-hit page can stop before it; an unbounded scan must not treat `{` as "".
    fresh = LocalService(LocalServiceConfig(transition_dir=directory))
    with pytest.raises(ContentBlobUndecodable):
        fresh.search(SearchQuery(q="needleword", max_hits=10))


def test_like_escapes_wildcards_and_keeps_exact_keys(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    path = directory / "9-2023.db"
    make_synthetic_transition_db(path)
    con = sqlite3.connect(path)
    con.execute("DELETE FROM active_at")
    con.executemany(
        "INSERT INTO active_at VALUES (?, ?, ?, ?)",
        [
            ("2024-01-01", "section:1", "HASH2", "t2"),
            ("2024-01-01", "section:1/child", "HASH2", "t2"),
            ("2024-01-01", "section:1X2/child", "HASH2", "t2"),
            ("2024-01-01", "section:%/marked", "HASH2", "t2"),
            ("2024-01-01", "section:1_2/leaf", "HASH2", "t2"),
        ],
    )
    con.executemany(
        "INSERT INTO transitions (transition_id, sequence, effective_date, action, target_address, source_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("wild", 9, "2024-06-01", "amend", "section:1X2/child", "100/2024"),
            ("kept", 10, "2024-06-02", "amend", "section:1_2/leaf", "100/2024"),
        ],
    )
    con.commit()
    con.close()
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    assert service._reader is not None
    exact = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))
    assert exact.versions
    underscore = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1_2"))
    assert [version.effective for version in underscore.versions] == ["2024-01-01"]
    percent = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:%"))
    assert [version.effective for version in percent.versions] == ["2024-01-01"]
    widened = service._reader.change_atoms_between("9/2023", "section:1_2", "2024-01-01", "2024-12-31")
    assert [atom.target_address for atom in widened] == ["section:1_2/leaf"]


def test_history_is_document_order_and_reports_missing_leaves(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    path = directory / "9-2023.db"
    make_synthetic_transition_db(path)
    con = sqlite3.connect(path)
    con.execute("DELETE FROM active_at")
    alpha = {"text": "", "children": [{"text": "ALPHA", "children": []}, {"text": "BETA", "children": []}], "kind": "content"}
    con.execute(
        "INSERT INTO content_blobs VALUES (?, ?)",
        ("zzz", json.dumps({"text": "ALPHA", "children": []}).encode()),
    )
    con.execute(
        "INSERT INTO content_blobs VALUES (?, ?)",
        ("aaa", json.dumps({"text": "BETA", "children": []}).encode()),
    )
    con.execute(
        "INSERT INTO content_blobs VALUES (?, ?)",
        ("ordered", json.dumps(alpha).encode()),
    )
    con.executemany(
        "INSERT INTO active_at VALUES (?, ?, ?, ?)",
        [
            ("2024-01-01", "section:9/a", "zzz", None),
            ("2024-01-01", "section:9/b", "aaa", None),
            ("2024-01-01", "section:9/c", "missing-hash", None),
            ("2024-01-01", "section:8", "ordered", None),
        ],
    )
    con.commit()
    con.close()
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    section = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:9")
    assert section.versions
    assert section.versions[0].content == "ALPHA BETA"
    assert section.versions[0].content_available is False
    assert "missing-hash" in section.note
    leaf = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:8")
    assert leaf.versions[0].content == "ALPHA BETA"
    con = sqlite3.connect(path)
    con.execute("UPDATE content_blobs SET content_json = ? WHERE content_hash = 'ordered'", (b"{",))
    con.commit()
    con.close()
    broken = LocalService(LocalServiceConfig(transition_dir=directory))
    with pytest.raises(ContentBlobUndecodable):
        broken.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:8")


def test_sqlite_regime_at_date_projects_derivation_residuals(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    family = directory / "family.db"
    make_synthetic_family_db(family)
    con = sqlite3.connect(family)
    con.executemany(
        "INSERT INTO segment_derivation_residuals VALUES (?, ?, ?, ?, ?)",
        [
            ("segment:2/2020", "r2", 0, "later", json.dumps({"kind": "later", "detail": "second"})),
            ("segment:1/2000", "r1", 0, "earlier", json.dumps({"kind": "earlier", "detail": "first"})),
            ("segment:1/2000", "r0", 1, "bad", "{"),
        ],
    )
    con.commit()
    con.close()
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    export_id = next(item.export_id for item in service.exports().artifacts if item.kind == "statute_family_graph")
    dated = service.regime_at_date(export_id, "2020-01-01")
    assert dated.residuals == (
        "segment:1/2000#0 earlier: first",
        "segment:1/2000#1 bad: undecodable residual_json: {",
        "segment:2/2020#0 later: second",
    )
    isolated = tmp_path / "v1"
    isolated.mkdir()
    make_synthetic_family_db(isolated / "legacy.db", schema_version="statute-family-graph.v1")
    legacy_service = LocalService(LocalServiceConfig(transition_dir=isolated))
    v1_id = next(item.export_id for item in legacy_service.exports().artifacts if item.kind == "statute_family_graph")
    assert legacy_service.regime_at_date(v1_id, "2020-01-01").residuals == ()


def test_governing_structure_off_change_date_is_a_residual(tmp_path: Path) -> None:
    service = _service(tmp_path)
    on_date = service.structure(StructureQuery(statute_id="9/2023", as_of="2024-01-01"))
    assert [node.address for node in on_date.nodes] == ["section:1", "section:2"]
    with pytest.raises(StructureDateNotCheckpoint) as excinfo:
        service.structure(StructureQuery(statute_id="9/2023", as_of="2023-07-01"))
    assert excinfo.value.rule_id == "lawvm_structure_date_not_change_date"
    app = create_app(service)
    with TestClient(app) as client:
        response = client.post(
            "/v1/structure/query",
            json={"statute_id": "9/2023", "as_of": "2023-07-01"},
        )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "LAWVM_STRUCTURE_DATE_NOT_CHANGE_DATE"
    assert "nodes" not in body


def _fake_resolver(engine_id, provision, as_of, jurisdiction, query_type, territory, include_ir=False):
    return _selected_payload(engine_id, provision, as_of, query_type)


def test_work_languages_readyz_and_summary_detail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.api_support import serve_app
    from tests.test_api_service import _bilingual_service

    bilingual = _bilingual_service(tmp_path)
    bilingual_app = create_app(bilingual)
    with serve_app(bilingual_app) as base_url:
        remote_work = RemoteService(base_url)
        summary = remote_work.work("9/2023", "fi")
    assert summary is not None
    assert summary.languages == ("fi", "sv")

    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        corpus_present=lambda _engine: True,
    )
    app = create_app(service)
    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        ready = remote.readyz()
        assert ready.ok is True
        assert any(name == "release" for name, _status in ready.checks)
        health = remote.healthz()
        assert health.ok is True
        assert health.checks == (("healthz", "ok"),)
        monkeypatch.setattr(remote, "current_release", lambda: (_ for _ in ()).throw(AssertionError("release refetched")))
        with pytest.raises(RemoteServiceError) as state:
            remote.state(StateQuery(statute_id="9/2023", provision="section:1", as_of="2024-01-01"))
        assert state.value.status_code == 503
        timeline = remote.timeline(TimelineQuery(statute_id="9/2023", provision="section:1", detail="summary"))
        assert isinstance(timeline, ProjectedDetail)
        assert timeline.provided == "summary"
        version = timeline.data["versions"][0]
        assert isinstance(version, dict)
        assert "content_hash" not in version
        with pytest.raises(RemoteServiceError) as compare:
            remote.compare(
                CompareQuery(
                    left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
                    right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
                    detail="summary",
                )
            )
    assert compare.value.status_code == 503
    assert compare.value.payload is not None
    compare_data = compare.value.payload["data"]
    assert isinstance(compare_data, dict)
    assert "change_atoms" not in compare_data
    assert "atom_count" in compare_data


def test_remote_checked_archived_state_reads_release_from_response(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    from lawvm.core.selected_legal_state_cut import MaterializationCompleted
    from lawvm.corpus_store import get_corpus_store
    from lawvm.finland.replay_product_assembly import assemble_replay_products
    from tests.api_support import serve_app
    from tests.test_fi_original_source_attempt import _plan, _request

    if not (Path(__file__).resolve().parents[1] / "data" / "finlex.farchive").exists():
        pytest.skip("archived base data/finlex.farchive missing")
    day = "2022-12-31"
    corpus = get_corpus_store(readonly=True)
    try:
        original = corpus.read_source("2022/368")
        assert original is not None
        request = replace(_request(_plan("2022/368", original), corpus), as_of=day)
        completed = assemble_replay_products(request).selected_legal_state
    finally:
        corpus.close()
    assert type(completed) is MaterializationCompleted
    service = LocalService(corpus_present=lambda engine: engine == "2022/368")

    def selected(
        work_id: str, *, jurisdiction: str, instant: str | None, query_type: str, territory: str | None,
    ) -> MaterializationCompleted:
        assert (work_id, jurisdiction, instant, query_type, territory) == ("368/2022", "fi", day, "governing", None)
        return completed

    monkeypatch.setattr(service, "_selected_outcome", selected)

    def unexpected_release_lookup() -> None:
        raise AssertionError("release refetched")

    with serve_app(create_app(service)) as base_url:
        remote = RemoteService(base_url)
        monkeypatch.setattr(remote, "current_release", unexpected_release_lookup)
        state = remote.state(StateQuery(statute_id="368/2022", provision="section:1/subsection:1", as_of=day))
        assert not isinstance(state, ProjectedDetail)
        assert state.release == service.current_release()
        assert state.status == "selected"
        assert to_jsonable(state.payload["text"]) == {
            "rendered": (
                "Naisten vapaaehtoista asepalvelusta suorittavalle naiselle maksetaan varusrahaa "
                "kultakin palvelusajaksi laskettavalta täydeltä kalenterivuorokaudelta 0,50 euroa."
            ),
            "available": True,
        }
        selector = StateSelector(statute_id="368/2022", provision="section:1/subsection:1", as_of=day)
        compared = remote.compare(CompareQuery(left=selector, right=selector, detail="summary"))
        assert isinstance(compared, ProjectedDetail)
        assert compared.data["comparison_status"] == "compared"
        assert compared.data["diff"] == ""


def test_pit_territory_cache_export_lock_and_negative_corpus(tmp_path: Path) -> None:
    omitted = pit_materialization_cache_key(
        release_id="rel", jurisdiction="fi", language="fi", engine="2023/127",
        as_of="2026-01-26", query_type="governing", territory=None,
    )
    star = pit_materialization_cache_key(
        release_id="rel", jurisdiction="fi", language="fi", engine="2023/127",
        as_of="2026-01-26", query_type="governing", territory="*",
    )
    empty = pit_materialization_cache_key(
        release_id="rel", jurisdiction="fi", language="fi", engine="2023/127",
        as_of="2026-01-26", query_type="governing", territory="",
    )
    sentinel = pit_materialization_cache_key(
        release_id="rel", jurisdiction="fi", language="fi", engine="2023/127",
        as_of="2026-01-26", query_type="governing", territory="\x1fomitted",
    )
    assert len({omitted, star, empty, sentinel}) == 4

    service = _service(tmp_path)
    assert service._reader is not None
    reader = service._reader
    reader._export_meta_cache_max = 1
    path = make_transition_dir(tmp_path) / "9-2023.db"
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            for _ in range(40):
                meta = reader._file_meta(path)
                assert meta is not None
                assert len(meta[2]) == 64
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []

    calls = {"n": 0}

    def present(_engine_id: str) -> bool:
        calls["n"] += 1
        return False

    uncached = LocalService(corpus_present=present)
    assert uncached._corpus_has("2020/1") is False
    assert uncached._corpus_has("2020/1") is False
    assert calls["n"] == 2


def test_batch_release_header_and_snapshot_failure_on_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _service(tmp_path)
    app = create_app(service)
    with TestClient(app) as client:
        response = client.post(
            "/v1/batch",
            headers={"x-lawvm-release-id": "fi:release:stale"},
            json={"items": [{"key": "a", "op": "resolve", "query": {"reference": "9/2023"}}]},
        )
    assert response.status_code == 410
    assert response.json()["code"] == "LAWVM_RELEASE_NOT_SERVED"

    import lawvm.finland.corpus as corpus

    def _raise(_store: object, _engine_id: str) -> list[str]:
        raise OSError("archive unavailable")

    monkeypatch.setattr(corpus, "list_cached_consolidated_locators", _raise)
    versions = LocalService().work_versions("9/2023", jurisdiction="fi")
    assert isinstance(versions, WorkVersionsResultWithFailures)
    assert versions.snapshots == ()
    assert versions.best_effort is False
    assert versions.snapshot_failures[0].detail == "OSError: archive unavailable"
    wire = to_jsonable(versions)
    assert isinstance(wire, dict)
    wire_failures = wire["snapshot_failures"]
    assert isinstance(wire_failures, list)
    first_failure = wire_failures[0]
    assert isinstance(first_failure, dict)
    assert first_failure["rule_id"] == "lawvm_snapshot_discovery_failed"
    assert wire["best_effort"] is False

def _blob(text: str) -> bytes:
    return json.dumps({"text": text, "children": [], "kind": "content", "attrs": {}, "label": None}).encode()


def test_history_and_structure_follow_rowid_not_address_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unpadded kind:label text sorts section 10 before section 2.

    The exporter stores document order as active_at / display_nodes rowid.
    """
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    path = directory / "9-2023.db"
    make_synthetic_transition_db(path)
    con = sqlite3.connect(path)
    con.execute("DELETE FROM active_at")
    con.execute("DELETE FROM display_nodes")
    con.executemany(
        "INSERT INTO content_blobs VALUES (?, ?)",
        [("h1", _blob("ONE")), ("h2", _blob("TWO")), ("h10", _blob("TEN"))],
    )
    # Insertion order is document order: 1, then 2, then 10.
    con.executemany(
        "INSERT INTO active_at VALUES (?, ?, ?, ?)",
        [
            ("2024-01-01", "chapter:1/section:1", "h1", None),
            ("2024-01-01", "chapter:1/section:2", "h2", None),
            ("2024-01-01", "chapter:1/section:10", "h10", None),
            ("2024-06-01", "section:9", "h1", None),
        ],
    )
    con.executemany(
        "INSERT INTO display_nodes VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("2024-01-01", "chapter:1/section:1", "section", "1", "1 §", "First"),
            ("2024-01-01", "chapter:1/section:2", "section", "2", "2 §", "Second"),
            ("2024-01-01", "chapter:1/section:10", "section", "10", "10 §", "Tenth"),
        ],
    )
    con.commit()
    con.close()
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    monkeypatch.setattr(service._source_for("fi"), "tree", lambda *_args, **_kwargs: None)
    outlined = service.structure(StructureQuery(statute_id="9/2023", as_of="2024-01-01"))
    assert [node.label for node in outlined.nodes] == ["1", "2", "10"]
    assert outlined.nodes[2].heading == "Tenth"
    history = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="chapter:1")
    assert history.versions[0].content == "ONE TWO TEN"

    con = sqlite3.connect(path)
    con.execute("DELETE FROM display_nodes")
    con.commit()
    con.close()
    bare = LocalService(LocalServiceConfig(transition_dir=directory))
    leaves = bare.structure(StructureQuery(statute_id="9/2023", as_of="2024-01-01"))
    assert [node.label for node in leaves.nodes] == ["1", "2", "10"]
    assert [node.heading for node in leaves.nodes] == ["", "", ""]
    assert [node.num for node in leaves.nodes] == ["", "", ""]
    with pytest.raises(StructureDateNotCheckpoint):
        bare.structure(StructureQuery(statute_id="9/2023", as_of="2024-06-01"))



def test_summary_search_keeps_cursor_and_audit_note_survives_batch(tmp_path: Path) -> None:
    from lawvm.api.domain import DETAIL_SUMMARY, BatchItem
    from lawvm.api.projection import project_detail

    service = LocalService(
        LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)),
        state_resolver=_fake_resolver,
        corpus_present=lambda _engine: True,
    )
    found = service.search(SearchQuery(q="metsätuhojen", max_hits=1))
    summary, provided, _note = project_detail("search", found, DETAIL_SUMMARY)
    assert isinstance(summary, dict)
    assert provided == DETAIL_SUMMARY
    assert summary["has_more"] is True
    assert summary["next_cursor"] == found.next_cursor
    assert "hits" not in summary

    app = create_app(service)
    with TestClient(app) as client:
        response = client.post(
            "/v1/search/diachronic",
            json={"q": "metsätuhojen", "max_hits": 1, "detail": "summary"},
        )
        body = response.json()
        assert body["data"]["has_more"] is True
        assert body["data"]["next_cursor"]
        batch = client.post(
            "/v1/batch",
            json={
                "items": [
                    {
                        "key": "timeline",
                        "op": "timeline",
                        "query": {
                            "statute_id": "9/2023",
                            "provision": "section:1",
                            "detail": "audit",
                        },
                    },
                    {
                        "key": "compare",
                        "op": "compare",
                        "query": {
                            "left": {
                                "statute_id": "9/2023",
                                "provision": "section:1",
                                "as_of": "2023-06-01",
                            },
                            "right": {
                                "statute_id": "9/2023",
                                "provision": "section:1",
                                "as_of": "2024-01-01",
                            },
                            "detail": "audit",
                        },
                    },
                    {
                        "key": "state",
                        "op": "state",
                        "query": {
                            "statute_id": "9/2023",
                            "provision": "section:1",
                            "as_of": "2024-01-01",
                            "detail": "summary",
                        },
                    },
                ]
            },
        )
    assert response.status_code == 200
    assert batch.status_code == 200
    items = {item["key"]: item for item in batch.json()["data"]["items"]}
    assert items["timeline"]["detail"]["provided"] == "audit_unavailable"
    assert items["timeline"]["detail"]["note"]
    assert items["timeline"]["data"]["versions"]
    assert items["compare"]["detail"]["provided"] == "audit_unavailable"
    assert items["compare"]["detail"]["note"]
    assert "diff" in items["compare"]["data"]
    assert items["state"]["detail"]["provided"] == "summary"
    assert items["state"]["data"]["provision_status"] == "selected"
    assert "source_locator" not in items["state"]["data"]
    local_timeline = service.timeline(
        TimelineQuery(statute_id="9/2023", provision="section:1", detail="audit")
    )
    assert isinstance(local_timeline, ProjectedDetail)
    assert local_timeline.provided == "audit_unavailable"
    assert local_timeline.note
    assert local_timeline.data["statute_id"] == "9/2023"

    from tests.api_support import serve_app

    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        audited = remote.timeline(TimelineQuery(statute_id="9/2023", provision="section:1", detail="audit"))
        assert isinstance(audited, ProjectedDetail)
        assert audited.provided == "audit_unavailable"
        assert audited.note
        assert audited.data["versions"]
        compared = remote.compare(
            CompareQuery(
                left=StateSelector(statute_id="9/2023", provision="section:1", as_of="2023-06-01"),
                right=StateSelector(statute_id="9/2023", provision="section:1", as_of="2024-01-01"),
                detail="audit",
            )
        )
        assert isinstance(compared, ProjectedDetail)
        assert compared.provided == "audit_unavailable"
        assert compared.note
        assert "change_atoms" in compared.data
        resumed = remote.search(SearchQuery(q="metsätuhojen", max_hits=1, detail="summary"))
        assert isinstance(resumed, ProjectedDetail)
        assert resumed.provided == "summary"
        assert resumed.data["has_more"] is True
        assert resumed.data["next_cursor"]
        page = remote.batch(
            (
                BatchItem(
                    key="state",
                    op="state",
                    query=StateQuery(
                        statute_id="9/2023",
                        provision="section:1",
                        as_of="2024-01-01",
                        detail="summary",
                    ),
                ),
            )
        )
    assert page["items"][0]["detail"]["provided"] == "summary"



def test_source_tree_cache_includes_release_and_skips_misses(tmp_path: Path) -> None:
    from lawvm.api.profiles import adapter_for
    from lawvm.api.service import SourceDocumentReader
    from tests.test_api_service import _synthetic_akn

    box: dict[str, Any] = {"xml": _synthetic_akn("fi", "1 luku"), "calls": 0, "misses": 0}

    def present(_locator: str) -> bytes:
        box["calls"] += 1
        return box["xml"]

    source = SourceDocumentReader(adapter_for("fi"), locator_reader=present)
    first = source.tree("2023/9", "fi", release_id="r1")
    second = source.tree("2023/9", "fi", release_id="r1")
    assert first is second
    assert box["calls"] == 1
    box["xml"] = _synthetic_akn("fi", "2 luku")
    assert source.tree("2023/9", "fi", release_id="r1") is first
    later = source.tree("2023/9", "fi", release_id="r2")
    assert later is not first
    assert box["calls"] == 2

    def absent(_locator: str) -> None:
        box["misses"] += 1
        return None

    empty = SourceDocumentReader(adapter_for("fi"), locator_reader=absent)
    assert empty.tree("2023/9", "fi", release_id="r1") is None
    assert empty.tree("2023/9", "fi", release_id="r1") is None
    assert box["misses"] == 2



def test_unreadable_export_is_named_and_download_is_not_a_missing_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    assert service._reader is not None
    monkeypatch.setattr(service._reader, "_file_meta", lambda _path: None)
    listed = service.exports()
    assert listed.artifacts == ()
    assert listed.residuals[0].export_id == "tg-9-2023"
    assert listed.residuals[0].rule_id == "lawvm_export_digest_failed"
    app = create_app(service)
    with TestClient(app) as client:
        catalog = client.get("/v1/exports")
        assert catalog.status_code == 200
        body = catalog.json()["data"]
        assert body["artifacts"] == []
        assert body["residuals"][0]["export_id"] == "tg-9-2023"
        download = client.get("/v1/exports/tg-9-2023/download")
        assert download.status_code == 200
        assert download.content[:15] == b"SQLite format 3"
        described = client.get("/v1/exports/tg-9-2023")
        assert described.status_code == 422
        assert described.json()["code"] == "LAWVM_EXPORT_UNREADABLE"
        missing = client.get("/v1/exports/tg-does-not-exist/download")
        assert missing.status_code == 404
        assert missing.json()["code"] == "LAWVM_WORK_NOT_FOUND"

    gone = LocalService(LocalServiceConfig(transition_dir=directory))
    (directory / "9-2023.db").unlink()
    listed_gone = gone.exports()
    assert listed_gone.residuals[0].export_id == "tg-9-2023"
    app_gone = create_app(gone)
    with TestClient(app_gone) as client:
        download = client.get("/v1/exports/tg-9-2023/download")
    assert download.status_code == 422
    assert download.json()["code"] == "LAWVM_EXPORT_UNREADABLE"
    assert download.json()["export_id"] == "tg-9-2023"



def test_events_second_page_slices_the_release_identity_list(tmp_path: Path) -> None:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    make_synthetic_transition_db(directory / "9-2023.db", statute_id="9/2023")
    make_synthetic_transition_db(directory / "1-2020.db", statute_id="1/2020")
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    full = service.events(EventsQuery(limit=50))
    assert [event.work_id for event in full.events].count("1/2020") == 3
    assert [event.work_id for event in full.events].count("9/2023") == 3
    ordered = [(event.date, event.work_id, event.target_address) for event in full.events]
    assert ordered == sorted(ordered)

    first = service.events(EventsQuery(limit=2))
    for path in directory.glob("*.db"):
        con = sqlite3.connect(path)
        con.execute("DELETE FROM transitions")
        con.commit()
        con.close()
    reread = LocalService(LocalServiceConfig(transition_dir=directory)).events(EventsQuery(limit=50))
    assert reread.events == ()
    second = service.events(EventsQuery(cursor=first.next_cursor, limit=2))
    third = service.events(EventsQuery(cursor=second.next_cursor, limit=2))
    paged = first.events + second.events + third.events
    assert [(event.date, event.work_id, event.target_address) for event in paged] == ordered
    assert third.has_more is False
