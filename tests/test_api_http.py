"""HTTP adapter (layer C) and local-vs-HTTP parity (layer B/C/D) tests.

The route tests use a canned fake service so they are fast and hermetic; the
parity test drives the real LocalService both directly and over HTTP and
requires identical wire data.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.api import domain
from lawvm.api.app import create_app
from lawvm.api.domain import (
    BatchItem,
    BatchResult,
    BatchResultItem,
    CapabilitiesResult,
    Readiness,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    ResolvedRef,
    StateQuery,
    StateResult,
    TimelineQuery,
    TimelineResult,
    WorkSummary,
    to_jsonable,
)
from lawvm.api.service import LocalService, LocalServiceConfig
from lawvm.api.sdk import RemoteService, RemoteServiceError

from tests.api_support import make_transition_dir, serve_app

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
            jurisdiction="fi",
            languages=("fi",),
            selection_profiles=("lawvm.selection.governing_text.v1",),
            operations=(("state", domain.MATURITY_STABLE),),
        )

    def current_release(self) -> ReleaseIdentity:
        return TEST_RELEASE

    def resolve(self, query: ResolveQuery) -> ResolveResult:
        return ResolveResult(
            reference=query.reference,
            jurisdiction=query.jurisdiction,
            outcome=ResolvedRef(kind="work", status="resolved", canonical_id="9/2023", engine_id="2023/9", display="9/2023"),
        )

    def state(self, query: StateQuery) -> StateResult:
        return StateResult(
            query=query,
            release=TEST_RELEASE,
            payload={
                "schema": "lawvm.provision_state.v1",
                "spec_version": "0.3",
                "provision_status": "absent",
                "statute_id": query.statute_id,
                "provision": query.provision,
                "as_of": query.as_of,
            },
        )

    def timeline(self, query: TimelineQuery) -> TimelineResult:
        return TimelineResult(
            statute_id="9/2023",
            provision=query.provision,
            change_dates=("2023-06-01",),
            versions=(),
        )

    def work(self, statute_id: str, jurisdiction: str = "fi") -> WorkSummary | None:
        return self.work_result

    def batch(self, items: tuple[BatchItem, ...]) -> BatchResult:
        return BatchResult(
            release=TEST_RELEASE,
            items=tuple(BatchResultItem(key=i.key, op=i.op, ok=True, data={"op": i.op, "key": i.key}) for i in items),
        )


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
    assert "max-age" in resp.headers["cache-control"]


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
    assert body["data"]["spec_version"] == "0.3"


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
        resp = c.get("/v1/works/9-2023")
    assert resp.status_code == 404
    assert resp.json()["code"] == "LAWVM_WORK_NOT_FOUND"


def test_work_ok_and_change_dates(client) -> None:
    resp = client.get("/v1/works/9-2023")
    assert resp.status_code == 200
    assert resp.json()["data"]["title"] == "Luonnonsuojelulaki"
    resp = client.get("/v1/works/9-2023/change-dates")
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
                {"key": "b", "op": "state", "query": {"statute_id": "9/2023", "provision": "section:1", "as_of": "2026-01-01"}},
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
        json={"release": "fi:release:stale", "items": [{"key": "a", "op": "resolve", "query": {"reference": "9/2023"}}]},
    )
    assert resp.status_code == 410
    assert resp.json()["code"] == "LAWVM_RELEASE_NOT_SERVED"


# ---------------------------------------------------------------------------
# Local-vs-HTTP parity (the same service behind both transports)
# ---------------------------------------------------------------------------


def _fake_state_resolver(engine_id, provision, as_of, jurisdiction, query_type, territory):
    return {
        "schema": "lawvm.provision_state.v1",
        "spec_version": "0.3",
        "provision_status": "selected",
        "statute_id": engine_id,
        "provision": provision,
        "as_of": as_of,
        "query_type": query_type,
        "version": {"effective": "0000-00-00", "content_state": "live"},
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
        remote_work = client.get("/v1/works/9-2023").json()["data"]
        local_work = to_jsonable(service.work("9/2023"))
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


def test_remote_sdk_parity(tmp_path: Path) -> None:
    """RemoteService over real HTTP yields the same wire data as LocalService."""
    directory = make_transition_dir(tmp_path)
    service = LocalService(
        LocalServiceConfig(transition_dir=directory),
        state_resolver=_fake_state_resolver,
        corpus_present=lambda engine_id: True,
    )
    app = create_app(service)
    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        state_query = StateQuery(statute_id="9/2023", provision="section:1", as_of="2026-01-01")
        assert dict(remote.state(state_query).payload) == dict(service.state(state_query).payload)
        assert to_jsonable(remote.resolve(ResolveQuery(reference="9/2023"))) == to_jsonable(
            service.resolve(ResolveQuery(reference="9/2023"))
        )
        summary = remote.work("9/2023")
        assert summary is not None
        assert summary.title == "Luonnonsuojelulaki"


def test_remote_sdk_404_and_410(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    app = create_app(service)
    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        assert remote.work("does-not-exist/9999") is None
        with pytest.raises(RemoteServiceError) as excinfo:
            remote._get("/v1/releases/current", headers={"x-lawvm-release-id": "stale"})
        assert excinfo.value.status_code == 410
