"""HTTP adapter (layer C) and local-vs-HTTP parity (layer B/C/D) tests.

The route tests use a canned fake service so they are fast and hermetic; the
parity test drives the real LocalService both directly and over HTTP and
requires identical wire data.
"""

from pathlib import Path
import asyncio
from dataclasses import replace as dc_replace
import hashlib
import json
import os
import shutil
import sqlite3
from typing import Any, cast

import pytest

from lawvm.api import domain
from lawvm.api.app import create_app
from lawvm.api.domain import (
    BatchItem,
    BatchResult,
    BatchResultItem,
    CapabilitiesResult,
    CompareResult,
    Document,
    DocumentResult,
    DocumentsResult,
    Effect,
    EffectSetQuery,
    EffectSetResult,
    EffectsResult,
    EventsQuery,
    EventsResult,
    ExportsResult,
    HeEffectsResult,
    ProvisionLinksResult,
    ProvisionTextResult,
    Readiness,
    RegimeAtDateResult,
    RegimeComponentLineageResult,
    RegimeCorrespondenceResult,
    RegimeEffectsResult,
    RegimeSummary,
    RegimeTransitionsResult,
    RegimesResult,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    ResolvedRef,
    SearchQuery,
    SearchResult,
    SnapshotInfo,
    StateQuery,
    StateResult,
    StructureNode,
    StructureQuery,
    StructureResult,
    TimelineQuery,
    TimelineResult,
    UpcomingEffectsResult,
    VersionInfo,
    WorkSummary,
    WorkVersionsResult,
    to_jsonable,
)
from lawvm.api.service import LocalService, LocalServiceConfig
from lawvm.api.sdk import MaterializationRemoteError, RemoteService, RemoteServiceError
from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.semantic_types import FacetKind, IRNodeKind
from lawvm.core.timeline_results import (
    MaterializationCoverage,
    MaterializationResult,
    MaterializationUnavailableError,
    TimelineIssue,
    TombstoneRecord,
)
from lawvm.core.temporary_expiry_presence import (
    TemporaryExpiryPresenceAccount,
    TemporaryExpiryPresenceRow,
    _recomputed_account_root,
)

from tests.api_support import make_synthetic_family_db, make_synthetic_transition_db, make_transition_dir, serve_app


def _download_service(tmp_path: Path, *, large: bool = False):
    directory = make_transition_dir(tmp_path)
    path = directory / "9-2023.db"
    if large:
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TABLE transport_padding (value BLOB)")
            conn.execute("INSERT INTO transport_padding VALUES (zeroblob(300000))")
    return LocalService(LocalServiceConfig(transition_dir=directory)), path


def _download_replacement(path: Path) -> Path:
    replacement = path.parent / "replacement.sqlite"
    shutil.copyfile(path, replacement)
    with sqlite3.connect(replacement) as conn:
        conn.execute("UPDATE meta SET value = ? WHERE key = 'title'", (json.dumps("Another generation"),))
    return replacement


@pytest.mark.parametrize("disabled", [False, True])
def test_download_binds_actual_opened_bytes_after_pathname_replacement(tmp_path, monkeypatch, disabled):
    import anyio
    from fastapi.testclient import TestClient
    from lawvm.api import app as owner

    service, path = _download_service(tmp_path)
    descriptor = service.exports().artifacts[0]
    replacement = _download_replacement(path)
    wrong_bytes = replacement.read_bytes()
    original_export_file = service.export_file
    actual_sha256 = hashlib.sha256
    opened = []
    original_open = anyio.open_file

    async def observe_open(*args, **kwargs):
        file = await original_open(*args, **kwargs)
        opened.append(file.wrapped)
        return file

    monkeypatch.setattr(anyio, "open_file", observe_open)

    def replace_after_admission(export_id):
        admitted = original_export_file(export_id)
        os.replace(replacement, admitted)
        return admitted

    monkeypatch.setattr(service, "export_file", replace_after_admission)
    if disabled:
        class UncheckedDigest:
            def update(self, _chunk):
                pass

            def hexdigest(self):
                return descriptor.sha256

        monkeypatch.setattr(owner.hashlib, "sha256", lambda *_args: UncheckedDigest())
    with TestClient(create_app(service)) as client:
        response = client.get("/v1/exports/tg-9-2023/download")
    assert len(opened) == 1 and opened[0].closed
    if disabled:
        assert response.status_code == 200
        assert response.content == wrong_bytes
        assert response.headers["etag"] == f'"sha256:{descriptor.sha256}"'
        assert actual_sha256(response.content).hexdigest() != descriptor.sha256
    else:
        assert response.status_code == 422
        assert response.json()["rule_id"] == "lawvm_export_digest_failed"


@pytest.mark.parametrize("mode", ["GET", "HEAD", "single", "suffix", "multiple", "if_range", "if_range_changed", "malformed", "unsatisfiable"])
def test_descriptor_bound_download_preserves_http_ranges_and_closes(tmp_path, monkeypatch, mode):
    import anyio
    from fastapi.testclient import TestClient

    service, path = _download_service(tmp_path)
    expected = path.read_bytes()
    opened = []
    original_open = anyio.open_file

    async def observe_open(*args, **kwargs):
        file = await original_open(*args, **kwargs)
        opened.append(file.wrapped)
        return file

    monkeypatch.setattr(anyio, "open_file", observe_open)
    headers = {}
    if mode in {"single", "if_range", "if_range_changed"}:
        headers["Range"] = "bytes=0-9"
    elif mode == "suffix":
        headers["Range"] = "bytes=-10"
    elif mode == "multiple":
        headers["Range"] = "bytes=0-3,20-23"
    elif mode == "malformed":
        headers["Range"] = "invalid-range"
    elif mode == "unsatisfiable":
        headers["Range"] = f"bytes={len(expected)+1}-"
    etag = f'"sha256:{hashlib.sha256(expected).hexdigest()}"'
    if mode.startswith("if_range"):
        headers["If-Range"] = etag if mode == "if_range" else '"another-generation"'
    with TestClient(create_app(service)) as client:
        response = client.request("HEAD" if mode == "HEAD" else "GET", "/v1/exports/tg-9-2023/download", headers=headers)
    assert len(opened) == 1 and opened[0].closed
    if mode == "malformed":
        assert response.status_code == 400
    elif mode == "unsatisfiable":
        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{len(expected)}"
    elif mode in {"single", "suffix", "if_range"}:
        assert response.status_code == 206
        assert response.content == (expected[-10:] if mode == "suffix" else expected[:10])
        assert response.headers["content-length"] == "10"
        assert response.headers["etag"] == etag
    elif mode == "multiple":
        assert response.status_code == 206
        boundary = response.headers["content-type"].split("boundary=", 1)[1]
        body = b""
        for start, end in ((0, 4), (20, 24)):
            body += f"--{boundary}\r\nContent-Type: application/x-sqlite3\r\nContent-Range: bytes {start}-{end-1}/{len(expected)}\r\n\r\n".encode()
            body += expected[start:end] + b"\r\n"
        body += f"--{boundary}--".encode()
        assert response.content == body
        assert int(response.headers["content-length"]) == len(body)
    else:
        assert response.status_code == 200
        assert response.content == (b"" if mode == "HEAD" else expected)
        assert int(response.headers["content-length"]) == len(expected)
        assert response.headers["etag"] == etag


@pytest.mark.parametrize("failure", ["none", "send", "cancel", "verify_cancel", "acquire_cancel"])
def test_download_holds_the_admitted_resource_and_closes_on_delivery_failure(tmp_path, monkeypatch, failure):
    import anyio

    service, path = _download_service(tmp_path, large=True)
    expected = path.read_bytes()
    replacement = _download_replacement(path)
    opened = []
    original_open = anyio.open_file

    async def observe_open(*args, **kwargs):
        file = await original_open(*args, **kwargs)
        opened.append(file.wrapped)
        if failure == "acquire_cancel":
            current = asyncio.current_task()
            assert current is not None
            current.cancel()
        return file

    monkeypatch.setattr(anyio, "open_file", observe_open)
    if failure == "verify_cancel":
        async def cancel_verification(_self, *_args):
            raise asyncio.CancelledError()

        monkeypatch.setattr(anyio.AsyncFile, "read", cancel_verification)
    app = create_app(service)
    sent = []

    async def run():
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                os.replace(replacement, path)
            if message["type"] == "http.response.body":
                if failure == "send":
                    raise RuntimeError("delivery failed")
                if failure == "cancel":
                    raise asyncio.CancelledError()
            sent.append(message)

        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": "/v1/exports/tg-9-2023/download", "raw_path": b"/v1/exports/tg-9-2023/download", "query_string": b"", "root_path": "", "headers": [], "server": ("testserver", 80), "client": ("client", 1), "extensions": {"http.response.pathsend": {}}}
        await app(scope, receive, send)

    if failure == "send":
        with pytest.raises(RuntimeError, match="delivery failed"):
            asyncio.run(run())
    elif failure in {"cancel", "verify_cancel", "acquire_cancel"}:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(run())
    else:
        asyncio.run(run())
        assert b"".join(message.get("body", b"") for message in sent) == expected
        assert not any(message["type"] == "http.response.pathsend" for message in sent)
    assert len(opened) == 1 and opened[0].closed


@pytest.mark.parametrize("failure", ["size", "digest", "read"])
def test_download_verification_failure_closes_before_headers(tmp_path, monkeypatch, failure):
    import anyio
    from fastapi.testclient import TestClient

    service, _path = _download_service(tmp_path)
    result = service.exports()
    descriptor = result.artifacts[0]
    if failure in {"size", "digest"}:
        changed = dc_replace(descriptor, size_bytes=descriptor.size_bytes+1) if failure == "size" else dc_replace(descriptor, sha256="0"*64)
        monkeypatch.setattr(service, "exports", lambda: dc_replace(result, artifacts=(changed,)))
    opened = []
    original_open = anyio.open_file

    async def observe_open(*args, **kwargs):
        file = await original_open(*args, **kwargs)
        opened.append(file.wrapped)
        return file

    monkeypatch.setattr(anyio, "open_file", observe_open)
    if failure == "read":
        async def fail_read(_self, *_args):
            raise OSError("failed verification read")

        monkeypatch.setattr(anyio.AsyncFile, "read", fail_read)
    with TestClient(create_app(service)) as client:
        response = client.get("/v1/exports/tg-9-2023/download")
    assert response.status_code == 422
    assert response.json()["rule_id"] == "lawvm_export_digest_failed"
    assert len(opened) == 1 and opened[0].closed


@pytest.mark.skipif(os.name != "posix", reason="POSIX FIFO acquisition control")
def test_download_refuses_replaced_fifo_without_waiting_for_a_writer(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    service, path = _download_service(tmp_path)
    original = service.export_file

    def replaced(export_id):
        admitted = original(export_id)
        admitted.unlink()
        os.mkfifo(admitted)
        return admitted

    monkeypatch.setattr(service, "export_file", replaced)
    with TestClient(create_app(service)) as client:
        response = client.get("/v1/exports/tg-9-2023/download")
    assert response.status_code == 422
    assert response.json()["rule_id"] == "lawvm_export_digest_failed"


def test_unverified_export_descriptor_cannot_download_raw_fallback(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    service, _path = _download_service(tmp_path)
    monkeypatch.setattr(service, "exports", lambda: ExportsResult(artifacts=(), residuals=(domain.ExportReadResidual(export_id="tg-9-2023", rule_id="lawvm_export_digest_failed", detail="no checked digest"),)))
    monkeypatch.setattr(service, "export_file", lambda _key: pytest.fail("unverified descriptor reached byte acquisition"))
    with TestClient(create_app(service)) as client:
        response = client.get("/v1/exports/tg-9-2023/download")
    assert response.status_code == 422
    assert response.json()["rule_id"] == "lawvm_export_digest_failed"


def test_descriptor_bound_download_supports_family_exports(tmp_path):
    from fastapi.testclient import TestClient

    directory = make_transition_dir(tmp_path)
    make_synthetic_family_db(directory / "family.db")
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    descriptor = next(item for item in service.exports().artifacts if item.kind == "statute_family_graph")
    expected = service.export_file(descriptor.export_id).read_bytes()
    with TestClient(create_app(service)) as client:
        complete = client.get(descriptor.download_path)
        partial = client.get(descriptor.download_path, headers={"Range": "bytes=0-9"})
    assert complete.status_code == 200 and complete.content == expected
    assert complete.headers["etag"] == f'"sha256:{hashlib.sha256(expected).hexdigest()}"'
    assert partial.status_code == 206 and partial.content == expected[:10]

TEST_RELEASE = ReleaseIdentity(
    release_id="dev",
    engine="lawvm",
    engine_version="0.1.0",
    data_snapshot="unset",
    immutable=False,
    note="",
)

class _FakeService:
    """Canned protocol implementation; no replay, no corpus."""

    def __init__(self) -> None:
        self.work_result: WorkSummary | None = WorkSummary(
            statute_id="9/2023",
            engine_id="2023/9",
            title="Luonnonsuojelulaki",
            jurisdiction="fi",
            change_dates=("2023-06-01", "2024-01-01"),
        )

    def healthz(self) -> Readiness:
        return Readiness(ok=True, checks=(("process", "ok"),))

    def readyz(self) -> Readiness:
        return Readiness(ok=True, checks=(("release", "ok"),))

    def capabilities(self) -> CapabilitiesResult:
        return CapabilitiesResult(
            api_version="v1",
            jurisdictions=("fi",),
            languages=("fi", "sv"),
            selection_profiles=("lawvm.selection.governing_text.v1",),
            operations=(("state", domain.MATURITY_STABLE),),
        )

    def current_release(self) -> ReleaseIdentity:
        return TEST_RELEASE

    def resolve(self, query: ResolveQuery) -> ResolveResult:
        return ResolveResult(
            reference=query.reference,
            jurisdiction=query.jurisdiction,
            outcome=ResolvedRef(
                kind="work", status="resolved", canonical_id="9/2023", engine_id="2023/9", display="9/2023"
            ),
        )

    def state(self, query: StateQuery) -> StateResult:
        return StateResult(
            query=query,
            release=TEST_RELEASE,
            payload={
                "schema": "lawvm.provision_state.v1",
                "spec_version": "0.4",
                "provision_status": "absent",
                "statute_id": query.statute_id,
                "provision": query.provision,
                "as_of": query.as_of,
                "source_locator": {"artifact": "x"},
                # An honest absent shape: §7.5 withholding is enforced at
                # StateResult admission, so the canned fake must not carry
                # a version value or a non-empty content hash.
                "version": None,
                "hashes": {"content_hash": "", "derived_state_hash": "d"},
                "text": {"available": False, "rendered": ""},
                "selection": {"status": "none"},
            },
        )

    def timeline(self, query: TimelineQuery) -> TimelineResult:
        return TimelineResult(
            statute_id="9/2023",
            provision=query.provision,
            change_dates=("2023-06-01",),
            versions=(),
        )

    def work(self, statute_id: str, jurisdiction: str) -> WorkSummary | None:
        return self.work_result

    # The canned fake implements the complete service protocol.  These
    # projection methods are intentionally inert: the generic HTTP fixture
    # does not exercise regime routes, while keeping the fake protocol-shaped
    # prevents a new read-only surface from weakening type checking for all
    # callers.
    def regimes(self) -> RegimesResult:
        return RegimesResult(regimes=())

    def regime(self, regime_id: str) -> RegimeSummary:
        raise AssertionError(f"regime route is not exercised by fake: {regime_id}")

    def regime_transitions(self, regime_id: str) -> RegimeTransitionsResult:
        raise AssertionError(f"regime transitions route is not exercised by fake: {regime_id}")

    def regime_effects(self, regime_id: str) -> RegimeEffectsResult:
        raise AssertionError(f"regime effects route is not exercised by fake: {regime_id}")

    def regime_correspondence(
        self, regime_id: str, *, boundary_id: str | None, limit: int
    ) -> RegimeCorrespondenceResult:
        raise AssertionError(f"regime correspondence route is not exercised by fake: {regime_id}")

    def regime_at_date(self, regime_id: str, as_of: str) -> RegimeAtDateResult:
        raise AssertionError(f"regime date route is not exercised by fake: {regime_id}/{as_of}")

    def regime_component_lineage(
        self,
        regime_id: str,
        *,
        work_id: str | None,
        address: str | None,
        limit: int,
    ) -> RegimeComponentLineageResult:
        raise AssertionError(
            f"regime component lineage route is not exercised by fake: {regime_id}/{work_id}/{address}/{limit}"
        )

    def batch(self, items: tuple[BatchItem, ...]) -> BatchResult:
        return BatchResult(
            release=TEST_RELEASE,
            items=tuple(BatchResultItem(key=i.key, op=i.op, ok=True, data={"op": i.op, "key": i.key}) for i in items),
        )

    def structure(self, query) -> StructureResult:
        return StructureResult(
            statute_id=query.statute_id,
            as_of=query.as_of,
            nodes=(StructureNode(address="section:1", kind="section", label="1", num="1 §", heading="Soveltamisala"),),
            query_type=query.query_type,
            territory=query.territory,
        )

    def compare(self, query) -> CompareResult:
        return CompareResult(
            statute_id=query.left.statute_id,
            provision=query.left.provision,
            left_status="selected",
            right_status="selected",
            comparison_status="compared",
            diff="",
            change_atoms=(),
        )

    def documents(self, reference: str | None = None) -> DocumentsResult:
        return DocumentsResult(
            documents=(
                Document(
                    document_id="9/2023",
                    kind="statute",
                    title="Luonnonsuojelulaki",
                    url="",
                    published_on="",
                    works=("9/2023",),
                ),
            )
        )

    def document_effects(self, document_id: str) -> EffectsResult | None:
        return EffectsResult(
            document_id="100/2024",
            document_kind="amendment",
            title="Laki luonnonsuojelulain muuttamisesta",
            works=("9/2023",),
            effects=(
                Effect(
                    work_id="9/2023",
                    transition_id="t2",
                    effective_date="2024-01-01",
                    action="set_subtree",
                    target_address="section:1",
                    source_id="100/2024",
                    source_ref="HE 42/2023 vp",
                ),
            ),
        )

    def document_provision_links(self, document_id: str) -> ProvisionLinksResult | None:
        return ProvisionLinksResult(document_id="100/2024", links=(("9/2023", "section:1"),))

    def effects_by_proposal_citation(self, reference: str, *, jurisdiction: str = "fi") -> HeEffectsResult:
        raise AssertionError(
            f"proposal-citation effects route is not exercised by fake: {reference}/{jurisdiction}"
        )

    def effect_set(self, query) -> EffectSetResult:
        return EffectSetResult(items=(), unresolved=query.documents, coverage="partial")

    def search(self, query) -> SearchResult:
        return SearchResult(q=query.q, hits=(), works=())

    def events(self, query) -> EventsResult:
        return EventsResult(events=(), next_cursor=None, has_more=False)

    def upcoming_effects(self, as_of: str, *, jurisdiction: str = "fi") -> UpcomingEffectsResult:
        return UpcomingEffectsResult(as_of=as_of, effects=())

    def exports(self) -> ExportsResult:
        return ExportsResult(artifacts=())

    def export_file(self, export_id: str):
        from lawvm.api.service import WorkNotFoundError

        raise WorkNotFoundError(export_id, "fake has no files")

    def stats(self) -> dict[str, object]:
        return {"runtime_cache": {"hits": 0, "misses": 0, "compiles": 0, "size": 0, "capacity": 50}, "release": "dev"}

    def document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> DocumentResult:
        from lawvm.api.profiles import adapter_for

        adapter_for(jurisdiction)
        return DocumentResult(
            work_id=work_id,
            jurisdiction=jurisdiction,
            language=language,
            title="Luonnonsuojelulaki",
            node_kinds=("chapter", "section", "subsection"),
            tree={
                "kind": "body",
                "children": [{"kind": "section", "label": "1", "eId": "sec_1", "num": "1 §"}],
            },
            source="lawvm://replay/9/2023" if as_of else "official_source",
            as_of=as_of,
            query_type=domain.normalize_query_type(query_type),
            territory=territory,
        )

    def document_node(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        address: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> domain.DocumentNodeResult:
        from lawvm.api.profiles import adapter_for

        adapter_for(jurisdiction)
        found = address in ("section:1", "chapter:1/section:1")
        return domain.DocumentNodeResult(
            work_id=work_id,
            jurisdiction=jurisdiction,
            language=language,
            address=address,
            found=found,
            node={"kind": "section", "label": "1", "eId": "sec_1", "address": address} if found else None,
            source="lawvm://replay/9/2023" if as_of else "official_source",
            as_of=as_of,
            query_type=domain.normalize_query_type(query_type),
            territory=territory,
        )

    def flat_document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> domain.FlatDocumentResult:
        from lawvm.api.profiles import adapter_for

        adapter_for(jurisdiction)
        return domain.FlatDocumentResult(
            work_id=work_id,
            jurisdiction=jurisdiction,
            language=language,
            title="Luonnonsuojelulaki",
            body=(
                domain.FlatDocumentRow(
                    address="chapter:1", kind="chapter", label="1", num="1 luku", heading="Yleiset säännökset"
                ),
                domain.FlatDocumentRow(
                    address="chapter:1/section:1",
                    kind="section",
                    label="1",
                    num="1 §",
                    heading="Soveltamisala",
                    eId="sec_1",
                    content="Esimerkkiteksti",
                ),
            ),
            as_of=as_of,
            source="lawvm://replay/9/2023" if as_of else "official_source",
            query_type=domain.normalize_query_type(query_type),
            territory=territory,
        )

    def provision_history(
        self, work_id: str, *, jurisdiction: str, language: str, address: str
    ) -> domain.ProvisionHistoryResult:
        from lawvm.api.profiles import adapter_for

        adapter_for(jurisdiction)
        if language != "fi":
            return domain.ProvisionHistoryResult(
                work_id=work_id,
                jurisdiction=jurisdiction,
                language=language,
                address=address,
                available=False,
                note="point-in-time history is only available in the default language",
            )
        return domain.ProvisionHistoryResult(
            work_id=work_id,
            jurisdiction=jurisdiction,
            language=language,
            address=address,
            available=True,
            versions=(
                domain.ProvisionHistoryVersion(
                    effective="2023-06-01",
                    expires="2024-01-01",
                    content="",
                    content_available=False,
                    content_hash="HASH1",
                ),
                domain.ProvisionHistoryVersion(
                    effective="2024-01-01",
                    expires=None,
                    content="Tämän lain tarkoituksena on metsätuhojen torjuminen.",
                    content_available=True,
                    content_hash="HASH2",
                    source_id="100/2024",
                    source_ref="HE 42/2023 vp",
                ),
            ),
        )

    def provision_text(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        address: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> ProvisionTextResult:
        from lawvm.api.profiles import adapter_for

        adapter_for(jurisdiction)
        available = address in ("section:1", "chapter:1/section:1")
        return ProvisionTextResult(
            work_id=work_id,
            jurisdiction=jurisdiction,
            language=language,
            address=address,
            available=available,
            text="Esimerkkiteksti" if available else "",
            source="lawvm://replay/9/2023" if as_of else "official_source",
            as_of=as_of,
            query_type=domain.normalize_query_type(query_type),
            territory=territory,
        )

    def work_versions(self, work_id: str, *, jurisdiction: str) -> WorkVersionsResult:
        from lawvm.api.profiles import adapter_for

        adapter_for(jurisdiction)
        return WorkVersionsResult(
            work_id=work_id,
            jurisdiction=jurisdiction,
            title="Luonnonsuojelulaki",
            enactment_date="2023-01-05",
            published="2023-01-12",
            commencement="2023-06-01",
            languages=("fi", "sv"),
            versions=(VersionInfo(effective="2023-06-01", kind="original"),),
            snapshots=(SnapshotInfo(id="fi@20230701", language="fi", date="2023-07-01"),),
        )

    def akn_document(self, *args: Any, **kwargs: Any) -> Any:
        # Canned fake: the AKN projection path is exercised by the dedicated
        # AKN projection tests, not by the canned HTTP routes here.
        raise AssertionError("akn_document is not exercised by the canned HTTP fake")

    def source_akn(self, *args: Any, **kwargs: Any) -> Any:
        # Canned fake: source AKN is exercised by the LocalService/API
        # projection tests, not by these generic HTTP route fixtures.
        raise AssertionError("source_akn is not exercised by the canned HTTP fake")

    def source_xml(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
    ) -> bytes:
        # Canned fake: exact source XML is exercised by the LocalService/API
        # projection tests, not by these generic HTTP route fixtures.
        raise AssertionError("source_xml is not exercised by the canned HTTP fake")


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    app = create_app(_FakeService())
    with TestClient(app) as c:
        yield c


def test_healthz(client) -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.text == "ok"


def test_degraded_materialization_maps_to_503_with_complete_account() -> None:
    """The wire refusal carries the degradation status and blocking rule ids."""
    from fastapi.testclient import TestClient

    address = LegalAddress(
        path=(("section", "1"), ("paragraph", "a")),
        special=FacetKind.HEADING,
        ordinals=((1, 2),),
        root="supplements",
    )
    statute = IRStatute(
        statute_id="2023/9",
        title="Test law",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
    )
    issue = TimelineIssue(
        kind="selected_absence_missing_replay_origin",
        message="selected absence has no sealed replay origin",
        address=address,
    )
    result = MaterializationResult(
        materialization_status="degraded_timeline_issues",
        statute=statute,
        ambiguous_addresses=(address,),
        issues=(issue,),
        certificate=MaterializationCoverage(
            as_of="2024-06-01",
            query_type="governing",
            selected_address_count=1,
            ambiguous_address_count=1,
            required_dimensions=(),
        ),
    )

    class _DegradedService(_FakeService):
        def document(
            self,
            work_id: str,
            *,
            jurisdiction: str,
            language: str,
            as_of: str | None = None,
            query_type: str = "governing",
            territory: str | None = None,
        ) -> DocumentResult:
            raise MaterializationUnavailableError(
                result,
                consumer="test._DegradedService.document",
                statute_id="9/2023",
                as_of=as_of or "",
            )

    app = create_app(_DegradedService())
    with TestClient(app) as c:
        resp = c.get(
            "/v1/works/9-2023/document",
            params={"jurisdiction": "fi", "language": "fi", "as_of": "2024-06-01"},
        )
    assert resp.status_code == 503
    body = resp.json()
    assert body["code"] == "LAWVM_MATERIALIZATION_UNAVAILABLE"
    assert body["materialization_status"] == "degraded_timeline_issues"
    assert body["blocking_rule_ids"] == ["timeline.selected_absence_missing_replay_origin"]
    assert body["as_of"] == "2024-06-01"
    assert body["materialization"]["statute_id"] == "9/2023"
    assert body["materialization"]["as_of"] == "2024-06-01"
    wire_address = body["materialization"]["issues"][0]["address"]
    assert wire_address["root"] == "supplements"
    assert wire_address["special"] == "heading"
    assert wire_address["ordinals"] == [{"path_index": 1, "ordinal": 2}]
    assert body["ambiguous_addresses"][0] == body["materialization"]["ambiguous_addresses"][0]


def _valid_materialization_refusal_payload() -> dict[str, object]:
    address = LegalAddress(path=(("section", "1"),))
    issue = TimelineIssue(
        kind="selected_absence_missing_replay_origin",
        message="selected absence has no sealed replay origin",
        address=address,
    )
    result = MaterializationResult(
        materialization_status="degraded_timeline_issues",
        statute=IRStatute(
            statute_id="2023/9",
            title="Test law",
            body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        ),
        ambiguous_addresses=(address,),
        issues=(issue,),
        certificate=MaterializationCoverage(
            as_of="2024-06-01",
            query_type="governing",
            selected_address_count=1,
            ambiguous_address_count=1,
            required_dimensions=(),
        ),
    )
    return MaterializationUnavailableError(
        result,
        consumer="test.sdk",
        statute_id="9/2023",
        as_of="2024-06-01",
        query_type="governing",
        territory=None,
    ).to_jsonable_dict()


def test_remote_sdk_preserves_missing_certificate_refusal() -> None:
    """A materialized status without a certificate remains a typed refusal."""
    import httpx

    result = MaterializationResult(
        materialization_status="materialized",
        statute=IRStatute(
            statute_id="2023/9",
            title="Test law",
            body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        ),
        certificate=None,
    )
    payload = MaterializationUnavailableError(
        result,
        consumer="test.sdk.missing_certificate",
        statute_id="9/2023",
        as_of="2024-06-01",
        query_type="governing",
        territory=None,
    ).to_jsonable_dict()

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json=payload)

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(MaterializationRemoteError) as excinfo:
        remote._get("/v1/works/9-2023/document")
    assert excinfo.value.materialization_status == "materialized"
    assert excinfo.value.blocking_rule_ids == (
        "materialization_missing_coverage_certificate",
    )
    assert excinfo.value.account.certificate is None
    assert excinfo.value.account.residuals[0].reason == (
        "materialization_missing_coverage_certificate"
    )


def test_remote_sdk_empty_as_of_is_not_a_source_document_request() -> None:
    import httpx

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"data": {}})

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    calls_under_test = (
        lambda: remote.document("9/2023", jurisdiction="fi", language="fi", as_of=""),
        lambda: remote.document_node(
            "9/2023", jurisdiction="fi", language="fi", as_of="", address="section:1"
        ),
        lambda: remote.flat_document("9/2023", jurisdiction="fi", language="fi", as_of=""),
        lambda: remote.akn_document("9/2023", jurisdiction="fi", language="fi", as_of=""),
        lambda: remote.provision_text(
            "9/2023", jurisdiction="fi", language="fi", as_of="", address="section:1"
        ),
    )
    for call in calls_under_test:
        with pytest.raises(ValueError, match="as_of"):
            call()
    assert calls == []

    remote.document("9/2023", jurisdiction="fi", language="fi")
    assert "as_of" not in calls[0].url.params
    assert calls[0].url.params.get("projection") is None

    remote.document(
        "9/2023",
        jurisdiction="fi",
        language="fi",
        as_of="2026-01-01",
    )
    assert calls[1].url.params["as_of"] == "2026-01-01"
    assert calls[1].url.params["projection"] == "pit"


def test_remote_sdk_rejects_inconsistent_materialization_account() -> None:
    """The SDK refuses forged outer/nested accounts and category mismatches."""
    import copy
    import httpx

    baseline = _valid_materialization_refusal_payload()
    cases: list[tuple[str, dict[str, object], int]] = []

    outer_statute = copy.deepcopy(baseline)
    outer_statute["statute_id"] = "wrong/1"
    cases.append(("statute ids", outer_statute, 503))

    outer_as_of = copy.deepcopy(baseline)
    outer_as_of["as_of"] = "2024-06-02"
    cases.append(("as_of values", outer_as_of, 503))

    outer_status = copy.deepcopy(baseline)
    outer_status["materialization_status"] = "degraded_missing_scope"
    cases.append(("statuses", outer_status, 503))

    outer_dimensions = copy.deepcopy(baseline)
    outer_dimensions["required_dimensions"] = ["territory"]
    cases.append(("dimensions", outer_dimensions, 503))

    outer_issues = copy.deepcopy(baseline)
    outer_issues["issues"] = []
    cases.append(("issues", outer_issues, 503))

    outer_blockers = copy.deepcopy(baseline)
    outer_blockers["blocking_rule_ids"] = []
    cases.append(("blockers", outer_blockers, 503))

    certificate_count = copy.deepcopy(baseline)
    nested = cast(dict[str, object], certificate_count["materialization"])
    certificate = cast(dict[str, object], nested["certificate"])
    certificate["ambiguous_address_count"] = 99
    cases.append(("certificate counts", certificate_count, 503))

    certificate_dimensions = copy.deepcopy(baseline)
    nested = cast(dict[str, object], certificate_dimensions["materialization"])
    certificate = cast(dict[str, object], nested["certificate"])
    certificate["required_dimensions"] = ["territory"]
    cases.append(("certificate dimensions", certificate_dimensions, 503))

    code_status = copy.deepcopy(baseline)
    code_status["code"] = "LAWVM_MATERIALIZATION_SCOPE_REQUIRED"
    cases.append(("code/status category", code_status, 422))

    degraded_without_blockers = copy.deepcopy(baseline)
    nested = cast(dict[str, object], degraded_without_blockers["materialization"])
    nested["issues"] = []
    nested["residuals"] = []
    degraded_without_blockers["issues"] = []
    degraded_without_blockers["residuals"] = []
    degraded_without_blockers["blocking_rule_ids"] = []
    cases.append(("degraded blockers", degraded_without_blockers, 503))

    clean_nested = copy.deepcopy(baseline)
    nested = cast(dict[str, object], clean_nested["materialization"])
    nested["materialization_status"] = "materialized"
    clean_nested["materialization_status"] = "materialized"
    cases.append(("clean refusal", clean_nested, 503))

    selector_mismatch = copy.deepcopy(baseline)
    nested = cast(dict[str, object], selector_mismatch["materialization"])
    nested["as_of"] = "2024-06-02"
    cases.append(("certificate selector", selector_mismatch, 503))

    for label, payload, status_code in cases:
        def handler(
            _request: httpx.Request,
            *,
            body: dict[str, object] = payload,
            response_status: int = status_code,
        ) -> httpx.Response:
            return httpx.Response(response_status, json=body)

        remote = RemoteService(
            "http://lawvm-test",
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(RemoteServiceError) as excinfo:
            remote._get("/v1/works/9-2023/document")
        assert excinfo.value.code == "LAWVM_MATERIALIZATION_ACCOUNT_INVALID", label


@pytest.mark.parametrize("location", ("outer", "nested", "certificate"))
def test_remote_sdk_rejects_duplicate_required_dimensions(location: str) -> None:
    """Every SDK account dimension carrier rejects duplicate names."""
    import copy
    import httpx

    payload = _valid_materialization_refusal_payload()
    duplicate_dimensions = ["territory", "territory"]
    if location == "outer":
        payload["required_dimensions"] = duplicate_dimensions
    elif location == "nested":
        nested = cast(dict[str, object], payload["materialization"])
        nested["required_dimensions"] = duplicate_dimensions
    else:
        nested = cast(dict[str, object], payload["materialization"])
        certificate = cast(dict[str, object], nested["certificate"])
        certificate["required_dimensions"] = duplicate_dimensions

    malformed = copy.deepcopy(payload)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json=malformed)

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RemoteServiceError) as excinfo:
        remote._get("/v1/works/9-2023/document")
    assert excinfo.value.code == "LAWVM_MATERIALIZATION_ACCOUNT_INVALID"
    assert "duplicate dimensions" in excinfo.value.detail


@pytest.mark.parametrize("location", ("ambiguous_addresses", "tombstones"))
def test_remote_sdk_rejects_duplicate_materialization_addresses(location: str) -> None:
    """The SDK applies Core uniqueness to every account address collection."""
    import copy
    import httpx

    payload = _valid_materialization_refusal_payload()
    nested = cast(dict[str, object], payload["materialization"])
    if location == "ambiguous_addresses":
        addresses = cast(tuple[object, ...], nested[location])
        nested[location] = [copy.deepcopy(addresses[0]), copy.deepcopy(addresses[0])]
    else:
        tombstone = {
            "address": {
                "path": [{"kind": "section", "label": "1"}],
                "special": None,
                "ordinals": [],
                "root": None,
                "text": "section:1",
            },
            "kind": "section",
            "label": "1",
            "source_statute": "2024/1",
            "effective": "",
            "enacted": "",
            "variant_kind": "permanent",
            "op_id": "",
            "disposition": "repeal",
        }
        nested[location] = [copy.deepcopy(tombstone), copy.deepcopy(tombstone)]
    malformed = copy.deepcopy(payload)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json=malformed)

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RemoteServiceError) as excinfo:
        remote._get("/v1/works/9-2023/document")
    assert excinfo.value.code == "LAWVM_MATERIALIZATION_ACCOUNT_INVALID"
    assert "unique addresses" in excinfo.value.detail, location


@pytest.mark.parametrize(
    ("field", "value"),
    (("as_of", "not-a-date"), ("query_type", None)),
)
def test_remote_sdk_validates_selector_without_certificate(
    field: str, value: object
) -> None:
    """Missing certificates do not exempt the remote selector from validation."""
    import copy
    import httpx

    # Start from a certificate-bearing account, then use the real missing-
    # certificate refusal producer so the remaining account shape is complete.
    result = MaterializationResult(
        materialization_status="materialized",
        statute=IRStatute(
            statute_id="2023/9",
            title="Test law",
            body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
        ),
        certificate=None,
    )
    payload = MaterializationUnavailableError(
        result,
        consumer="test.sdk.selector",
        statute_id="9/2023",
        as_of="2024-06-01",
        query_type="governing",
        territory=None,
    ).to_jsonable_dict()
    payload[field] = value
    nested = cast(dict[str, object], payload["materialization"])
    nested[field] = value
    malformed = copy.deepcopy(payload)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json=malformed)

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RemoteServiceError) as excinfo:
        remote._get("/v1/works/9-2023/document")
    assert excinfo.value.code == "LAWVM_MATERIALIZATION_ACCOUNT_INVALID"
    assert "selector" in excinfo.value.detail or field in excinfo.value.detail


def test_remote_sdk_does_not_infer_materialization_from_unknown_error_code() -> None:
    """An unrelated error containing a materialization key stays generic."""
    import httpx

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            500,
            json={
                "code": "LAWVM_INTERNAL_ERROR",
                "detail": "unrelated failure",
                "materialization": {"opaque": True},
            },
        )

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RemoteServiceError) as excinfo:
        remote._get("/v1/works/9-2023/document")
    assert type(excinfo.value) is RemoteServiceError
    assert excinfo.value.code == "LAWVM_INTERNAL_ERROR"


def test_remote_sdk_round_trips_all_materialization_address_identity() -> None:
    """The HTTP refusal wire path preserves address identity in every account row."""
    import copy
    import httpx

    ambiguous = LegalAddress(
        path=(("section", "1"), ("paragraph", "a")),
        special=FacetKind.HEADING,
        ordinals=((1, 2),),
        root="supplements",
    )
    tombstone_address = LegalAddress(
        path=(("section", "2"), ("paragraph", "b")),
        special=FacetKind.INTRO,
        ordinals=((1, 3),),
        root="annexes",
    )
    expiry_source = LegalAddress(
        path=(("section", "3"), ("paragraph", "c")),
        special=FacetKind.TABLE,
        ordinals=((1, 4),),
        root="schedules",
    )
    expiry_address = LegalAddress(
        path=(("section", "4"), ("paragraph", "d")),
        special=FacetKind.FOOTNOTE,
        ordinals=((1, 5),),
        root="schedules",
    )
    issue = TimelineIssue(
        kind="selected_absence_missing_replay_origin",
        message="selected absence has no sealed replay origin",
        address=ambiguous,
    )
    expiry_row = TemporaryExpiryPresenceRow(
        source_address=expiry_source,
        address=expiry_address,
        source_statute="2024/2",
        effective="2024-01-01",
        enacted="",
        expires="2024-12-31",
        content_hash="content-hash",
    )
    expiry_account = TemporaryExpiryPresenceAccount(
        work_id="2023/9",
        as_of="2024-06-01",
        expiry_horizon="2024-06-01",
        query_type="governing",
        territory=None,
        account_root="expiry-account-root",
        rows=(expiry_row,),
    )
    expiry_account = dc_replace(
        expiry_account,
        account_root=_recomputed_account_root(expiry_account),
    )
    statute = IRStatute(
        statute_id="2023/9",
        title="Test law",
        body=IRNode(kind=IRNodeKind.BODY, label=None, text="", children=()),
    )
    result = MaterializationResult(
        materialization_status="degraded_timeline_issues",
        statute=statute,
        ambiguous_addresses=(ambiguous,),
        issues=(issue,),
        certificate=MaterializationCoverage(
            as_of="2024-06-01",
            query_type="governing",
            selected_address_count=1,
            ambiguous_address_count=1,
            required_dimensions=(),
        ),
        tombstones=(
            TombstoneRecord(
                address=tombstone_address,
                kind="paragraph",
                label="b",
                source_statute="2024/3",
                effective="2024-02-01",
                enacted="2024-01-01",
                op_id="repeal-1",
            ),
        ),
        temporary_expiry_presence_account=expiry_account,
    )
    refusal = MaterializationUnavailableError(
        result,
        consumer="test.remote_sdk",
        statute_id="9/2023",
        as_of="2024-06-01",
        query_type="governing",
        territory=None,
    )
    account = refusal.account.to_jsonable_dict()
    assert "blocking_rule_ids" not in account

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={
                **refusal.to_jsonable_dict(),
            },
        )

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(MaterializationRemoteError) as excinfo:
        remote.document(
            "9/2023",
            jurisdiction="fi",
            language="fi",
            as_of="2024-06-01",
        )

    account = excinfo.value.account
    assert account.blocking_rule_ids == ("timeline.selected_absence_missing_replay_origin",)
    assert account.ambiguous_addresses[0].root == "supplements"
    assert account.ambiguous_addresses[0].special == "heading"
    assert account.ambiguous_addresses[0].ordinals == ((1, 2),)
    assert account.issues[0].address is not None
    assert account.issues[0].address.root == "supplements"
    assert account.tombstones[0].address.root == "annexes"
    assert account.tombstones[0].address.special == "intro"
    assert account.tombstones[0].address.ordinals == ((1, 3),)
    expiry = account.temporary_expiry_presence_account
    assert expiry is not None
    assert expiry.rows[0].source_address.root == "schedules"
    assert expiry.rows[0].source_address.special == "table"
    assert expiry.rows[0].source_address.ordinals == ((1, 4),)
    assert expiry.rows[0].address.root == "schedules"
    assert expiry.rows[0].address.special == "footnote"
    assert expiry.rows[0].address.ordinals == ((1, 5),)

    base_payload = refusal.to_jsonable_dict()
    expiry_cases = (
        ("replay_authorized", lambda expiry: expiry.update(replay_authorized=True)),
        ("schema", lambda expiry: expiry.update(schema="other.schema")),
        ("closed schema", lambda expiry: expiry.update(extra_field=True)),
        ("query_type", lambda expiry: expiry.update(query_type="unsupported")),
        ("as_of", lambda expiry: expiry.update(as_of="not-a-date")),
        ("expiry_horizon", lambda expiry: expiry.update(expiry_horizon="not-a-date")),
        (
            "row disposition",
            lambda expiry: cast(dict[str, object], expiry["rows"][0]).update(
                disposition="unsupported"
            ),
        ),
    )
    for label, mutate in expiry_cases:
        malformed = copy.deepcopy(base_payload)
        malformed_expiry = cast(
            dict[str, object],
            cast(dict[str, object], malformed["materialization"])[
                "temporary_expiry_presence_account"
            ],
        )
        mutate(malformed_expiry)

        def handler(_request: httpx.Request, *, body: dict[str, object] = malformed) -> httpx.Response:
            return httpx.Response(503, json=body)

        remote = RemoteService(
            "http://lawvm-test",
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(RemoteServiceError) as excinfo:
            remote._get("/v1/works/9-2023/document")
        assert excinfo.value.code == "LAWVM_MATERIALIZATION_ACCOUNT_INVALID", label

    identity_cases = (
        (
            "duplicate ordinals",
            lambda account: cast(
                dict[str, object],
                cast(tuple[object, ...], account["ambiguous_addresses"])[0],
            ).update(ordinals=[{"path_index": 1, "ordinal": 2}, {"path_index": 1, "ordinal": 3}]),
        ),
        (
            "ordinal out of range",
            lambda account: cast(
                dict[str, object],
                cast(tuple[object, ...], account["ambiguous_addresses"])[0],
            ).update(ordinals=[{"path_index": 99, "ordinal": 2}]),
        ),
        (
            "empty root",
            lambda account: cast(
                dict[str, object],
                cast(tuple[object, ...], account["ambiguous_addresses"])[0],
            ).update(root=""),
        ),
        (
            "unknown special",
            lambda account: cast(
                dict[str, object],
                cast(tuple[object, ...], account["ambiguous_addresses"])[0],
            ).update(special="unknown"),
        ),
        (
            "tombstone leaf",
            lambda account: cast(
                dict[str, object],
                cast(tuple[object, ...], account["tombstones"])[0],
            ).update(kind="section"),
        ),
        (
            "tombstone disposition",
            lambda account: cast(
                dict[str, object],
                cast(tuple[object, ...], account["tombstones"])[0],
            ).update(disposition="unsupported"),
        ),
    )
    for label, mutate in identity_cases:
        malformed = copy.deepcopy(base_payload)
        nested = cast(dict[str, object], malformed["materialization"])
        mutate(nested)

        def handler(_request: httpx.Request, *, body: dict[str, object] = malformed) -> httpx.Response:
            return httpx.Response(503, json=body)

        remote = RemoteService(
            "http://lawvm-test",
            transport=httpx.MockTransport(handler),
        )
        with pytest.raises(RemoteServiceError) as excinfo:
            remote._get("/v1/works/9-2023/document")
        assert excinfo.value.code == "LAWVM_MATERIALIZATION_ACCOUNT_INVALID", label


@pytest.mark.parametrize(
    ("account", "field"),
    (
        ({"materialization_status": "degraded_timeline_issues"}, "ambiguous_addresses"),
        (
            {
                "materialization_status": "degraded_timeline_issues",
                "statute_id": "2023/9",
                "as_of": "2024-06-01",
                "query_type": "governing",
                "territory": None,
                "required_dimensions": (),
                "ambiguous_addresses": [
                    {"path": [], "special": None, "ordinals": [], "root": None}
                ],
                "issues": [],
                "certificate": None,
                "tombstones": [],
                "temporary_expiry_presence_account": None,
            },
            "address.text",
        ),
    ),
)
def test_remote_sdk_rejects_malformed_materialization_account(
    account: dict[str, object], field: str
) -> None:
    """Required account fields never become plausible defaults at the SDK waist."""
    import httpx

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            json={
                "code": "LAWVM_MATERIALIZATION_UNAVAILABLE",
                "detail": "malformed fixture",
                "materialization": account,
            },
        )

    remote = RemoteService(
        "http://lawvm-test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(RemoteServiceError) as excinfo:
        remote._get("/v1/works/9-2023/document")
    assert excinfo.value.code == "LAWVM_MATERIALIZATION_ACCOUNT_INVALID"
    assert field in excinfo.value.detail


def test_readyz(client) -> None:
    resp = client.get("/readyz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert any(check["name"] == "release" for check in body["checks"])


def test_capabilities_envelope(client) -> None:
    resp = client.get("/v1/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.capabilities.v1"
    assert body["release"]["release_id"] == "dev"
    assert body["data"]["api_version"] == "v1"
    assert "request_id" in body
    assert "generated_at" in body


def test_release_headers(client) -> None:
    resp = client.get("/v1/releases/current")
    assert resp.headers["x-lawvm-release-id"] == "dev"
    assert resp.headers["etag"]
    # Q11: mutable dev revalidates via ETag; no shared immutable cache.
    assert resp.headers["cache-control"] == "no-cache"


def test_resolve_ok(client) -> None:
    resp = client.post("/v1/resolve", json={"reference": "1093/1996"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.resolve.v1"
    assert body["data"]["outcome"]["status"] == "resolved"
    assert body["data"]["outcome"]["canonical_id"] == "9/2023"


def test_state_typed_200_outcome(client) -> None:
    resp = client.post(
        "/v1/state/query",
        json={"statute_id": "9/2023", "provision": "section:1", "as_of": "2026-01-01"},
    )
    assert resp.status_code == 200
    body = resp.json()
    # legal absence is a successful typed outcome, not an HTTP error
    assert body["data"]["provision_status"] == "absent"
    assert body["data"]["spec_version"] == "0.4"


def test_state_invalid_query_422(client) -> None:
    resp = client.post(
        "/v1/state/query",
        json={"statute_id": "9/2023", "provision": "section:1", "as_of": "bad-date"},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["code"] == "LAWVM_INVALID_QUERY"


def test_malformed_json_400(client) -> None:
    resp = client.post("/v1/resolve", content=b"{not json", headers={"content-type": "application/json"})
    assert resp.status_code == 400
    assert resp.json()["code"] == "LAWVM_INVALID_JSON"


def test_request_body_bound_413(client) -> None:
    oversized = b'{"reference":"' + (b"x" * (1 << 20)) + b'"}'
    resp = client.post(
        "/v1/resolve",
        content=oversized,
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 413
    assert resp.json()["code"] == "LAWVM_REQUEST_BODY_TOO_LARGE"


def test_stale_release_pin_410(client) -> None:
    resp = client.get("/v1/releases/current", headers={"x-lawvm-release-id": "fi:release:2026-08-07"})
    assert resp.status_code == 410
    body = resp.json()
    assert body["code"] == "LAWVM_RELEASE_NOT_SERVED"
    assert body["release_id"] == "fi:release:2026-08-07"


def test_work_not_found_404() -> None:
    from fastapi.testclient import TestClient

    fake = _FakeService()
    fake.work_result = None
    app = create_app(fake)
    with TestClient(app) as c:
        resp = c.get("/v1/works/9-2023", params={"jurisdiction": "fi"})
    assert resp.status_code == 404
    assert resp.json()["code"] == "LAWVM_WORK_NOT_FOUND"


def test_work_ok_and_change_dates(client) -> None:
    resp = client.get("/v1/works/9-2023", params={"jurisdiction": "fi"})
    assert resp.status_code == 200
    assert resp.json()["data"]["title"] == "Luonnonsuojelulaki"
    resp = client.get("/v1/works/9-2023/change-dates", params={"jurisdiction": "fi"})
    assert resp.status_code == 200
    assert resp.json()["data"]["change_dates"] == ["2023-06-01", "2024-01-01"]


def test_convenience_state_route_uses_post(client) -> None:
    resp = client.post(
        "/v1/state/query",
        json={"statute_id": "9/2023", "provision": "section:1", "as_of": "2026-01-01"},
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["provision_status"] == "absent"


def test_batch_ok(client) -> None:
    resp = client.post(
        "/v1/batch",
        json={
            "items": [
                {"key": "a", "op": "resolve", "query": {"reference": "1093/1996"}},
                {
                    "key": "b",
                    "op": "state",
                    "query": {"statute_id": "9/2023", "provision": "section:1", "as_of": "2026-01-01"},
                },
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.batch.v1"
    assert all(item["ok"] for item in body["data"]["items"])


def test_batch_bad_item_422(client) -> None:
    resp = client.post("/v1/batch", json={"items": [{"key": "a", "op": "state", "query": {"statute_id": "9/2023"}}]})
    assert resp.status_code == 422
    assert resp.json()["code"] == "LAWVM_INVALID_QUERY"


def test_batch_release_pin_mismatch_410(client) -> None:
    resp = client.post(
        "/v1/batch",
        json={
            "release": "fi:release:stale",
            "items": [{"key": "a", "op": "resolve", "query": {"reference": "9/2023"}}],
        },
    )
    assert resp.status_code == 410
    assert resp.json()["code"] == "LAWVM_RELEASE_NOT_SERVED"


# ---------------------------------------------------------------------------
# Slice 2/3 route coverage (canned fake)
# ---------------------------------------------------------------------------


def test_structure_route(client) -> None:
    resp = client.post("/v1/structure/query", json={"statute_id": "9/2023", "as_of": "2024-01-01"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.structure.v1"
    assert body["data"]["nodes"][0]["address"] == "section:1"


def test_structure_route_carries_pit_selector(client) -> None:
    resp = client.post(
        "/v1/structure/query",
        json={
            "statute_id": "9/2023",
            "as_of": "2024-01-01",
            "query_type": "in_force",
            "territory": "FI",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["data"]["query_type"] == "in_force"
    assert resp.json()["data"]["territory"] == "FI"


def test_compare_route(client) -> None:
    resp = client.post(
        "/v1/compare",
        json={
            "left": {"statute_id": "9/2023", "provision": "section:1", "as_of": "2023-06-01"},
            "right": {"statute_id": "9/2023", "provision": "section:1", "as_of": "2024-01-01"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.compare.v2"
    assert body["data"]["comparison_status"] == "compared"


@pytest.mark.parametrize("detail", ("standard", "summary", "audit"))
@pytest.mark.parametrize(("right_status", "status_code"), (("withheld", 503), ("address_not_found", 200)))
def test_compare_transport_distinguishes_withheld_from_observed_absence(
    client, monkeypatch: pytest.MonkeyPatch, detail: str, right_status: str, status_code: int,
) -> None:
    def compare(_service: _FakeService, query: domain.CompareQuery) -> CompareResult:
        return CompareResult(
            statute_id=query.left.statute_id,
            provision=query.left.provision,
            left_status="selected",
            right_status=right_status,
            comparison_status="unavailable_state",
            diff=None,
            change_atoms=(),
            blocking_sides=("right",),
        )

    monkeypatch.setattr(_FakeService, "compare", compare)
    left = {"statute_id": "9/2023", "provision": "section:1", "as_of": "2023-06-01"}
    response = client.post(
        "/v1/compare",
        json={"left": left, "right": {**left, "as_of": "2024-01-01"}, "detail": detail},
    )
    assert response.status_code == status_code
    data = response.json()["data"]
    assert data["right_status"] == right_status
    assert data["blocking_sides"] == ["right"]
    assert data["diff"] is None


def test_documents_routes(client) -> None:
    resp = client.post("/v1/documents/query", json={})
    assert resp.status_code == 200
    assert resp.json()["data"]["documents"][0]["document_id"] == "9/2023"
    resp = client.get("/v1/documents/100-2024/effects")
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.effects.derived.v1"
    assert body["data"]["effects"][0]["source_ref"] == "HE 42/2023 vp"
    resp = client.get("/v1/documents/100-2024/provision-links")
    assert resp.status_code == 200
    assert resp.json()["data"]["links"] == [["9/2023", "section:1"]]


def test_effect_set_route(client) -> None:
    resp = client.post("/v1/effect-sets/resolve", json={"documents": ["100/2024", "9999/9999"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.effect_sets.v1"
    assert body["data"]["coverage"] == "partial"
    assert "9999/9999" in body["data"]["unresolved"]


def test_search_route(client) -> None:
    resp = client.post("/v1/search/diachronic", json={"q": "metsätuhojen"})
    assert resp.status_code == 200
    assert resp.json()["schema"] == "lawvm.search.v1"


def test_events_and_upcoming_routes(client) -> None:
    resp = client.get("/v1/events")
    assert resp.status_code == 200
    assert resp.json()["schema"] == "lawvm.events.v1"
    resp = client.get("/v1/upcoming-effects")
    assert resp.status_code == 200
    assert resp.json()["schema"] == "lawvm.upcoming_effects.v1"


def test_effects_by_proposal_citation_route(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    service = LocalService(LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)))
    with TestClient(create_app(service)) as client:
        resp = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["schema"] == "lawvm.effects.by_proposal_citation.derived.v1"
        assert body["detail"] == {"requested": "standard", "provided": "standard"}
        assert resp.headers["X-LawVM-Release-Id"] == body["release"]["release_id"]
        assert resp.headers["ETag"]
        data = body["data"]
        # Proposal evidence is named; the answer is enacted transitions, not proposal text.
        assert data["proposal_reference"] == "HE 42/2023 vp"
        assert data["proposal_resolution"] == "syntactic_only"
        assert data["proposal_document_available"] is False
        assert data["effect_basis"] == "enacted_amendment_cites_proposal"
        assert data["present"] is True
        assert data["coverage"] == "complete"
        assert [effect["transition_id"] for effect in data["effects"]] == ["t2", "t3"]
        assert {effect["source_ref"] for effect in data["effects"]} == {"HE 42/2023 vp"}
        assert data["limits"]

        empty = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 999/2023", "jurisdiction": "fi"},
        )
        assert empty.status_code == 200
        assert empty.json()["data"]["present"] is False
        assert empty.json()["data"]["coverage"] == "complete"

        stale = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
            headers={"X-LawVM-Release-Id": "some-other-release"},
        )
        assert stale.status_code == 410
        assert stale.json()["code"] == "LAWVM_RELEASE_NOT_SERVED"

        invalid = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "bogus", "jurisdiction": "fi"},
        )
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "LAWVM_INVALID_QUERY"

        missing_reference = client.get(
            "/v1/effects/by-proposal-citation", params={"jurisdiction": "fi"}
        )
        assert missing_reference.status_code == 422
        assert missing_reference.json()["code"] == "LAWVM_INVALID_QUERY"

        missing_jurisdiction = client.get(
            "/v1/effects/by-proposal-citation", params={"reference": "HE 42/2023"}
        )
        assert missing_jurisdiction.status_code == 422
        assert missing_jurisdiction.json()["code"] == "LAWVM_INVALID_QUERY"

        unsupported = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "xx"},
        )
        assert unsupported.status_code == 422
        assert unsupported.json()["code"] == "LAWVM_UNSUPPORTED_JURISDICTION"

        summary = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi", "detail": "summary"},
        )
        assert summary.status_code == 200
        assert summary.json()["detail"] == {"requested": "summary", "provided": "summary"}
        assert summary.json()["data"]["effect_count"] == 2
        assert "effects" not in summary.json()["data"]
        assert summary.json()["data"]["coverage"] == "complete"
        # A summary consumer still sees the basis of that coverage claim.
        assert summary.json()["data"]["limits"] == data["limits"]
        assert summary.json()["data"]["effect_basis"] == "enacted_amendment_cites_proposal"

        audit = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi", "detail": "audit"},
        )
        assert audit.status_code == 200
        assert audit.json()["detail"]["provided"] == "audit_unavailable"
        assert len(audit.json()["data"]["effects"]) == 2

        bad_detail = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi", "detail": "bogus"},
        )
        assert bad_detail.status_code == 422


def test_effects_by_proposal_citation_unavailable_is_typed() -> None:
    from fastapi.testclient import TestClient

    with TestClient(create_app(LocalService())) as client:
        resp = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )
        assert resp.status_code == 503
        assert resp.json()["code"] == "LAWVM_EFFECTS_UNAVAILABLE"
        assert resp.json()["rule_id"] == "lawvm_api_effects_unavailable"
        assert resp.json()["jurisdiction"] == "fi"


def test_effects_by_proposal_citation_carrier_identity_is_one_rule(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    directory = make_transition_dir(tmp_path)
    path = directory / "9-2023.db"
    # t2: the producer's zero-padded spelling is authoritative, its unpadded
    # mirror agrees. t3: the two carriers name different proposals.
    with sqlite3.connect(path) as conn:
        conn.execute(
            "UPDATE transitions SET source_ref = ?, he_ref = ? WHERE transition_id = 't2'",
            ("HE 0042/2023 vp", "HE 42/2023 vp"),
        )
        conn.execute(
            "UPDATE transitions SET source_ref = ?, he_ref = ? WHERE transition_id = 't3'",
            ("HE 7/2023 vp", "HE 42/2023 vp"),
        )

    with TestClient(create_app(LocalService(LocalServiceConfig(transition_dir=directory)))) as client:
        resp = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert [effect["transition_id"] for effect in data["effects"]] == ["t2"]
        # Evidence is the stored spelling, not the query spelling.
        assert data["effects"][0]["source_ref"] == "HE 0042/2023 vp"
        assert data["coverage"] == "partial"
        assert [(residual["work_id"], residual["rule_id"]) for residual in data["residuals"]] == [
            ("9/2023", "lawvm_api_he_effects_citation_contradictory")
        ]

        with sqlite3.connect(path) as conn:
            conn.execute(
                "UPDATE transitions SET source_ref = ?, he_ref = ? WHERE transition_id IN ('t2', 't3')",
                ("HE 42-43/2023 vp", "HE 42-43/2023 vp"),
            )
        whole = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42-43/2023 vp", "jurisdiction": "fi"},
        )
        assert [effect["transition_id"] for effect in whole.json()["data"]["effects"]] == ["t2", "t3"]
        assert {effect["source_ref"] for effect in whole.json()["data"]["effects"]} == {"HE 42-43/2023 vp"}
        # An emitted compound key is one whole key, never its components.
        component = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )
        assert component.status_code == 200
        assert component.json()["data"]["present"] is False
        assert component.json()["data"]["coverage"] == "complete"


def test_effects_by_proposal_citation_open_failure_is_accounted(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    directory = make_transition_dir(tmp_path)
    served = directory / "11-2023.db"
    make_synthetic_transition_db(served, statute_id="11/2023")
    app = create_app(LocalService(LocalServiceConfig(transition_dir=directory)))
    # Catalogued at startup, unopenable at request time.
    served.unlink()

    with TestClient(app) as client:
        mixed = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )
        assert mixed.status_code == 200
        data = mixed.json()["data"]
        assert [effect["transition_id"] for effect in data["effects"]] == ["t2", "t3"]
        assert data["coverage"] == "partial"
        assert [(residual["work_id"], residual["rule_id"]) for residual in data["residuals"]] == [
            ("11/2023", "lawvm_api_he_effects_open_failed")
        ]

        (directory / "9-2023.db").unlink()
        # No catalogued work is readable, so no empty answer is established.
        unavailable = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )
        assert unavailable.status_code == 503
        assert unavailable.json()["code"] == "LAWVM_EFFECTS_UNAVAILABLE"
        assert "carrier" in unavailable.json()["reason"]


def test_effects_by_proposal_citation_unparseable_he_shaped_carrier_is_accounted(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    directory = make_transition_dir(tmp_path)
    with sqlite3.connect(directory / "9-2023.db") as conn:
        conn.execute(
            "UPDATE transitions SET source_ref = ?, he_ref = ? WHERE transition_id = 't2'",
            ("HE 42/2023 vp (draft)", ""),
        )

    with TestClient(create_app(LocalService(LocalServiceConfig(transition_dir=directory)))) as client:
        resp = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )

    assert resp.status_code == 200
    data = resp.json()["data"]
    # The other row of the same work still answers over the ordinary route.
    assert [effect["transition_id"] for effect in data["effects"]] == ["t3"]
    assert data["coverage"] == "partial"
    assert [(residual["work_id"], residual["rule_id"]) for residual in data["residuals"]] == [
        ("9/2023", "lawvm_api_he_effects_citation_unparsed")
    ]
    assert "HE 42/2023 vp (draft)" in data["residuals"][0]["detail"]


def test_effects_by_proposal_citation_empty_answer_does_not_rule_out_unindexed_citation(
    tmp_path: Path,
) -> None:
    """Bounded two-citation fixture: the amendment source retains HE 42/2023 (the
    exporter's first proposal href) and cites HE 43/2023 second; only the first
    is represented in a retained carrier by construction."""

    from fastapi.testclient import TestClient

    with TestClient(
        create_app(LocalService(LocalServiceConfig(transition_dir=make_transition_dir(tmp_path))))
    ) as client:
        retained = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 42/2023", "jurisdiction": "fi"},
        )
        assert retained.status_code == 200
        assert retained.json()["data"]["present"] is True

        unindexed = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 43/2023", "jurisdiction": "fi"},
        )
        assert unindexed.status_code == 200
        data = unindexed.json()["data"]
        assert data["present"] is False
        assert data["effects"] == []
        assert data["coverage"] == "complete"
        boundary = [line for line in data["limits"] if "does not rule out" in line]
        assert boundary
        assert "not indexed" in boundary[0]

        summary = client.get(
            "/v1/effects/by-proposal-citation",
            params={"reference": "HE 43/2023", "jurisdiction": "fi", "detail": "summary"},
        )
        assert summary.status_code == 200
        summary_data = summary.json()["data"]
        assert summary_data["present"] is False
        assert summary_data["effect_count"] == 0
        assert summary_data["coverage"] == "complete"
        assert summary_data["limits"] == data["limits"]


def test_remote_effects_by_proposal_citation_uses_citation_endpoint() -> None:
    import httpx

    seen: list[httpx.Request] = []
    data = {
        "proposal_reference": "HE 42/2023 vp",
        "coverage": "complete",
        "present": True,
        "effects": [{"transition_id": "t2"}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"data": data})

    remote = RemoteService("http://lawvm-test", transport=httpx.MockTransport(handler))
    assert remote.effects_by_proposal_citation("HE 42/2023 vp", jurisdiction="fi") == data
    assert len(seen) == 1
    assert seen[0].url.path == "/v1/effects/by-proposal-citation"
    assert dict(seen[0].url.params) == {"reference": "HE 42/2023 vp", "jurisdiction": "fi"}


def test_exports_routes(client) -> None:
    resp = client.get("/v1/exports")
    assert resp.status_code == 200
    assert resp.json()["schema"] == "lawvm.exports.v1"
    resp = client.get("/v1/exports/tg-9-2023")
    assert resp.status_code == 404
    assert resp.json()["code"] == "LAWVM_WORK_NOT_FOUND"


def test_mixed_transition_and_family_catalog_exposes_regime_queries(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    make_synthetic_family_db(directory / "family.db")
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    exports = service.exports().artifacts
    family_export = next(item for item in exports if item.kind == "statute_family_graph")
    assert family_export.schema == "statute-family-graph.v2"
    regimes = service.regimes().regimes
    assert regimes[0].regime_id == "fi:test-family"
    regime_id = family_export.export_id
    summary = service.regime(regime_id)
    assert summary.schema == "statute-family-graph.v2"
    effects = service.regime_effects(regime_id)
    assert effects.effects[0].effect == "work_repeal"
    dated = service.regime_at_date(regime_id, "2020-01-01")
    assert dated.primary_work_ids == ("2/2020",)
    correspondence = service.regime_correspondence(regime_id, boundary_id=None, limit=1)
    assert correspondence.rows[0].status == "unmapped_predecessor"


def test_api_catalog_reads_legacy_family_v1_without_derivation_ledgers(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    make_synthetic_family_db(
        directory / "legacy-family.db",
        schema_version="statute-family-graph.v1",
    )
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    family_export = next(
        item for item in service.exports().artifacts if item.kind == "statute_family_graph"
    )
    assert family_export.schema == "statute-family-graph.v1"
    assert service.regime(family_export.export_id).schema == "statute-family-graph.v1"


def test_export_catalog_cors_is_explicit_and_read_only() -> None:
    from fastapi.middleware.cors import CORSMiddleware

    origin = "http://127.0.0.1:8000"
    app = create_app(_FakeService(), cors_origins=(origin,))
    middleware = next(item for item in app.user_middleware if item.cls is CORSMiddleware)
    assert middleware.kwargs["allow_origins"] == [origin]
    assert middleware.kwargs["allow_methods"] == ["GET", "OPTIONS"]
    assert middleware.kwargs["allow_headers"] == ["X-LawVM-Release-Id"]
    assert middleware.kwargs["expose_headers"] == ["ETag", "X-LawVM-Release-Id"]

    default_app = create_app(_FakeService())
    assert all(item.cls is not CORSMiddleware for item in default_app.user_middleware)


# ---------------------------------------------------------------------------
# Decision-driven (CONSULT_QUERIES.md) behaviors
# ---------------------------------------------------------------------------


def test_detail_envelope_present_on_all_responses(client) -> None:
    resp = client.get("/v1/capabilities")
    body = resp.json()
    assert body["detail"] == {"requested": "standard", "provided": "standard"}
    resp = client.post(
        "/v1/state/query",
        json={"statute_id": "9/2023", "provision": "section:1", "as_of": "2026-01-01", "detail": "summary"},
    )
    body = resp.json()
    assert body["detail"] == {"requested": "summary", "provided": "summary"}
    # summary trims the seam payload
    assert "version" in body["data"]
    assert "source_locator" not in body["data"]


def test_detail_audit_unavailable_on_derived(client) -> None:
    resp = client.get("/v1/documents/100-2024/effects", params={"detail": "audit"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["detail"]["requested"] == "audit"
    assert body["detail"]["provided"] == "audit_unavailable"
    assert "note" in body["detail"]
    assert body["data"]["effects"]  # standard content retained, no silent fallback


def test_detail_invalid_422(client) -> None:
    resp = client.post(
        "/v1/state/query",
        json={"statute_id": "9/2023", "provision": "section:1", "as_of": "2026-01-01", "detail": "bogus"},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "LAWVM_INVALID_QUERY"


def test_events_cursor_mismatch_422(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from lawvm.api.service import LocalService, LocalServiceConfig, _events_cursor
    from tests.api_support import make_transition_dir

    service = LocalService(LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)))
    app = create_app(service)
    with TestClient(app) as client:
        resp = client.get("/v1/events", params={"cursor": _events_cursor("other-release", "fi", "", 0)})
        assert resp.status_code == 422
        assert resp.json()["code"] == "LAWVM_INVALID_QUERY"


def test_stats_route(client) -> None:
    resp = client.get("/v1/stats")
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.stats.v1"
    assert "runtime_cache" in body["data"]
    assert body["data"]["release"] == "dev"


# ---------------------------------------------------------------------------
# Jurisdiction-neutral multilingual document surface
# ---------------------------------------------------------------------------


def test_document_route_requires_jurisdiction(client) -> None:
    resp = client.get("/v1/works/9-2023/document", params={"language": "fi"})
    assert resp.status_code == 422
    assert resp.json()["code"] == "LAWVM_INVALID_QUERY"


def test_document_and_text_routes(client) -> None:
    resp = client.get("/v1/works/9-2023/document", params={"jurisdiction": "fi", "language": "fi"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.document.v1"
    assert body["data"]["jurisdiction"] == "fi"
    assert body["data"]["language"] == "fi"
    assert "section" in body["data"]["node_kinds"]
    resp = client.post(
        "/v1/works/9-2023/provisions/text",
        json={"jurisdiction": "fi", "language": "fi", "address": "chapter:1/section:1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.provision_text.v1"
    assert body["data"]["available"] is True


def test_work_versions_route(client) -> None:
    resp = client.get("/v1/works/9-2023/versions", params={"jurisdiction": "fi"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.work_versions.v1"
    assert body["data"]["enactment_date"] == "2023-01-05"
    assert body["data"]["commencement"] == "2023-06-01"
    assert body["data"]["languages"] == ["fi", "sv"]


def test_unsupported_jurisdiction_route(client) -> None:
    resp = client.get("/v1/works/9-2023/versions", params={"jurisdiction": "xx"})
    assert resp.status_code == 422
    assert resp.json()["code"] == "LAWVM_UNSUPPORTED_JURISDICTION"


def test_capabilities_lists_jurisdictions_without_default(client) -> None:
    resp = client.get("/v1/capabilities")
    body = resp.json()
    assert "jurisdiction" not in body["data"]  # no default jurisdiction baked in
    assert body["data"]["jurisdictions"] == ["fi"]
    assert "fi" in body["data"]["languages"]


def test_document_node_route(client) -> None:
    resp = client.get(
        "/v1/works/9-2023/document",
        params={"jurisdiction": "fi", "language": "fi", "address": "chapter:1/section:1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.document_node.v1"
    assert body["data"]["found"] is True
    assert body["data"]["node"]["kind"] == "section"
    # unknown address is a typed 200 outcome, never a 404
    resp = client.get(
        "/v1/works/9-2023/document",
        params={"jurisdiction": "fi", "language": "fi", "address": "section:999"},
    )
    body = resp.json()
    assert body["data"]["found"] is False
    assert body["data"]["node"] is None
    # empty address is invalid
    resp = client.get(
        "/v1/works/9-2023/document",
        params={"jurisdiction": "fi", "language": "fi", "address": "  "},
    )
    assert resp.status_code == 422


def test_document_flat_route(client) -> None:
    resp = client.get(
        "/v1/works/9-2023/document",
        params={"jurisdiction": "fi", "language": "fi", "format": "flat"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.document.flat.v1"
    rows = body["data"]["body"]
    assert rows[0]["address"] == "chapter:1"
    assert rows[1]["num"] == "1 §"
    assert rows[1]["eId"] == "sec_1"
    # flat is an explicit JSON representation, not an AKN negotiation
    assert body["data"]["best_effort"] is True


def test_document_pit_json_route(client) -> None:
    # projection=pit with the JSON family now materializes into the document tree
    resp = client.get(
        "/v1/works/9-2023/document",
        params={"jurisdiction": "fi", "language": "fi", "projection": "pit", "as_of": "2024-01-01", "format": "json"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.document.v1"
    assert body["data"]["tree"]["children"][0]["num"] == "1 §"


def test_document_pit_selector_applies_to_all_json_views(client) -> None:
    params = {
        "jurisdiction": "fi",
        "language": "fi",
        "projection": "pit",
        "as_of": "2024-01-01",
        "query_type": "in_force",
        "territory": "FI",
    }
    tree = client.get("/v1/works/9-2023/document", params={**params, "format": "tree"})
    assert tree.status_code == 200
    assert tree.json()["data"]["query_type"] == "in_force"
    assert tree.json()["data"]["territory"] == "FI"
    flat = client.get("/v1/works/9-2023/document", params={**params, "format": "flat"})
    assert flat.status_code == 200
    assert flat.json()["data"]["as_of"] == "2024-01-01"
    node = client.get("/v1/works/9-2023/document", params={**params, "address": "section:1"})
    assert node.status_code == 200
    assert node.json()["data"]["source"].startswith("lawvm://replay/")
    text = client.post(
        "/v1/works/9-2023/provisions/text",
        json={"jurisdiction": "fi", "language": "fi", "address": "section:1", **params},
    )
    assert text.status_code == 200
    assert text.json()["data"]["query_type"] == "in_force"


def test_diagnostic_mode_cannot_be_silently_dropped_from_json(client) -> None:
    response = client.get(
        "/v1/works/9-2023/document",
        params={"jurisdiction": "fi", "language": "fi", "format": "json", "diagnostics": "all"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "LAWVM_INVALID_QUERY"


def test_document_flat_with_address_is_a_document_node(client) -> None:
    # explicit address selection wins over the format negotiation
    resp = client.get(
        "/v1/works/9-2023/document",
        params={"jurisdiction": "fi", "language": "fi", "format": "flat", "address": "section:1"},
    )
    assert resp.status_code == 200
    assert resp.json()["schema"] == "lawvm.document_node.v1"


def test_provision_history_route(client) -> None:
    resp = client.post(
        "/v1/works/9-2023/provisions/history",
        json={"jurisdiction": "fi", "language": "fi", "address": "section:1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "lawvm.provision_history.v1"
    assert body["data"]["available"] is True
    versions = body["data"]["versions"]
    assert len(versions) == 2
    assert (versions[0]["effective"], versions[0]["expires"]) == ("2023-06-01", "2024-01-01")
    assert versions[0]["content_available"] is False
    assert versions[1]["source_id"] == "100/2024"
    assert "metsätuhojen" in versions[1]["content"]
    # sv is typed unavailable, not an empty fake history
    resp = client.post(
        "/v1/works/9-2023/provisions/history",
        json={"jurisdiction": "fi", "language": "sv", "address": "section:1"},
    )
    body = resp.json()
    assert body["data"]["available"] is False
    assert body["data"]["versions"] == []
    assert body["data"]["note"]


# ---------------------------------------------------------------------------
# Local-vs-HTTP parity (the same service behind both transports)
# ---------------------------------------------------------------------------


def _fake_state_resolver(engine_id, provision, as_of, jurisdiction, query_type, territory, include_ir=False):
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


def test_local_http_parity(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    directory = make_transition_dir(tmp_path)
    service = LocalService(
        LocalServiceConfig(transition_dir=directory),
        state_resolver=_fake_state_resolver,
        corpus_present=lambda engine_id: True,
    )
    app = create_app(service)

    state_query = StateQuery(statute_id="9/2023", provision="section:1", as_of="2026-01-01")
    resolve_query = ResolveQuery(reference="9/2023")
    timeline_query = TimelineQuery(statute_id="9/2023", provision="section:1")

    with TestClient(app) as client:
        # state: wire data == seam payload, byte-for-byte semantics
        remote_state = client.post("/v1/state/query", json=to_jsonable(state_query)).json()["data"]
        local_state = dict(service.state(state_query).payload)
        assert remote_state == local_state

        # resolve: wire data == to_jsonable(local result)
        remote_resolve = client.post("/v1/resolve", json=to_jsonable(resolve_query)).json()["data"]
        local_resolve = to_jsonable(service.resolve(resolve_query))
        assert remote_resolve == local_resolve

        # timeline: wire data == to_jsonable(local result)
        remote_timeline = client.post("/v1/timeline/query", json=to_jsonable(timeline_query)).json()["data"]
        local_timeline = to_jsonable(service.timeline(timeline_query))
        assert remote_timeline == local_timeline

        # work: wire data == to_jsonable(local result)
        remote_work = client.get("/v1/works/9-2023", params={"jurisdiction": "fi"}).json()["data"]
        local_work = to_jsonable(service.work("9/2023", "fi"))
        assert remote_work == local_work

        # batch: same wire data both ways
        items = (
            BatchItem(key="a", op="resolve", query=resolve_query),
            BatchItem(key="b", op="state", query=state_query),
        )
        remote_batch = client.post(
            "/v1/batch",
            json={"items": [{"key": i.key, "op": i.op, "query": to_jsonable(i.query)} for i in items]},
        ).json()["data"]
        local_batch = to_jsonable(service.batch(items))
        assert remote_batch == local_batch

        # slice 2/3 parity: structure, documents, search, effect-sets, events
        structure_query = StructureQuery(statute_id="9/2023", as_of="2024-01-01")
        remote_structure = client.post("/v1/structure/query", json=to_jsonable(structure_query)).json()["data"]
        local_structure = to_jsonable(service.structure(structure_query))
        assert remote_structure == local_structure

        remote_documents = client.post("/v1/documents/query", json={}).json()["data"]
        local_documents = to_jsonable(service.documents())
        assert remote_documents == local_documents

        search_query = SearchQuery(q="metsätuhojen")
        remote_search = client.post("/v1/search/diachronic", json=to_jsonable(search_query)).json()["data"]
        local_search = to_jsonable(service.search(search_query))
        assert remote_search == local_search

        effect_query = EffectSetQuery(documents=("100/2024", "9999/9999"))
        remote_effect = client.post("/v1/effect-sets/resolve", json=to_jsonable(effect_query)).json()["data"]
        local_effect = to_jsonable(service.effect_set(effect_query))
        assert remote_effect == local_effect

        events_query = EventsQuery(limit=2)
        remote_events = client.get("/v1/events", params=to_jsonable(events_query)).json()["data"]
        local_events = to_jsonable(service.events(events_query))
        assert remote_events == local_events


def test_remote_sdk_parity(tmp_path: Path) -> None:
    """RemoteService over real HTTP yields the same wire data as LocalService."""
    directory = make_transition_dir(tmp_path)
    service = LocalService(
        LocalServiceConfig(transition_dir=directory),
        corpus_present=lambda engine_id: True,
    )
    app = create_app(service)
    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        state_query = StateQuery(statute_id="9/2023", provision="section:1", as_of="2026-01-01")
        local_state = service.state(state_query)
        assert local_state.status == "unavailable"
        with pytest.raises(RemoteServiceError) as remote_state:
            remote.state(state_query)
        assert remote_state.value.status_code == 503
        assert remote_state.value.payload is not None
        assert remote_state.value.payload["data"] == to_jsonable(local_state.payload)
        assert to_jsonable(remote.resolve(ResolveQuery(reference="9/2023"))) == to_jsonable(
            service.resolve(ResolveQuery(reference="9/2023"))
        )
        summary = remote.work("9/2023", "fi")
        assert summary is not None
        assert summary.title == "Luonnonsuojelulaki"


def test_remote_sdk_404_and_410(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    app = create_app(service)
    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        assert remote.work("does-not-exist/9999", "fi") is None
        with pytest.raises(RemoteServiceError) as excinfo:
            remote._get("/v1/releases/current", headers={"x-lawvm-release-id": "stale"})
        assert excinfo.value.status_code == 410


def test_remote_sdk_document_surface_parity(tmp_path: Path) -> None:
    """The universal document surface returns the same wire data locally and over HTTP."""
    from tests.test_api_service import _bilingual_service

    service = _bilingual_service(tmp_path)
    app = create_app(service)
    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        assert remote.flat_document("9/2023", jurisdiction="fi", language="fi") == to_jsonable(
            service.flat_document("9/2023", jurisdiction="fi", language="fi")
        )
        assert remote.provision_history(
            "9/2023", jurisdiction="fi", language="fi", address="section:1"
        ) == to_jsonable(service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:1"))
        node = remote.document_node("9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1")
        assert node["found"] is False
        assert node["available"] is False
        assert node["node"] is None
