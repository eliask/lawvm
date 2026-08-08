"""LawVM Semantic API — remote client (layer D, minimal).

A thin HTTP client implementing the same :class:`~lawvm.api.service.LawVMService`
protocol so local and remote usage return the same wire data (parity contract).
Requires ``httpx`` (part of the ``api`` extra).

Slice-1 scope: methods return the canonical envelope ``data`` values (the same
JSON the local service produces via ``to_jsonable`` / the seam payload). Typed
domain-object reconstruction and the ergonomic ``open_local``/``connect`` SDK
are deferred to a later iteration.
"""

from __future__ import annotations

from typing import Any

from lawvm.api.domain import (
    BatchItem,
    CapabilitiesResult,
    Readiness,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    StateQuery,
    StateResult,
    TimelineQuery,
    TimelineResult,
    WorkSummary,
    to_jsonable,
)


def _path_statute_id(statute_id: str) -> str:
    """Map a canonical ``num/year`` statute id to the URL-path dash form ``num-year``."""
    from lawvm.finland.statute_id import canonical_statute_id

    return canonical_statute_id(statute_id).replace("/", "-")


class RemoteServiceError(RuntimeError):
    """A transport/HTTP error from the remote LawVM service."""

    def __init__(self, status_code: int, code: str, detail: str) -> None:
        self.status_code = status_code
        self.code = code
        self.detail = detail
        super().__init__(f"HTTP {status_code} {code}: {detail}")


class RemoteService:
    """LawVMService over HTTP (same wire data as LocalService)."""

    def __init__(self, base_url: str, *, timeout: float = 30.0, transport: Any = None) -> None:
        import httpx

        self._base_url = base_url.rstrip("/")
        self._http = httpx.Client(base_url=self._base_url, timeout=timeout, transport=transport)

    def _get(self, path: str, **kwargs: Any) -> dict[str, Any]:
        return self._request(self._http.get, path, **kwargs)

    def _post(self, path: str, body: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        return self._request(self._http.post, path, json=body, **kwargs)

    def _request(self, method: Any, path: str, **kwargs: Any) -> dict[str, Any]:
        response = method(path, **kwargs)
        try:
            payload = response.json()
        except ValueError as exc:
            raise RemoteServiceError(response.status_code, "LAWVM_NON_JSON", "response was not JSON") from exc
        if response.status_code >= 400:
            code = str(payload.get("code") or "LAWVM_ERROR") if isinstance(payload, dict) else "LAWVM_ERROR"
            detail = str(payload.get("detail") or "") if isinstance(payload, dict) else ""
            raise RemoteServiceError(response.status_code, code, detail)
        if not isinstance(payload, dict) or "data" not in payload:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_ENVELOPE", "missing envelope data")
        return payload

    def healthz(self) -> Readiness:
        return Readiness(ok=True, checks=(("remote", "ok"),))

    def readyz(self) -> Readiness:
        payload = self._get("/readyz")
        return Readiness(ok=bool(payload.get("ok")), checks=())

    def capabilities(self) -> CapabilitiesResult:
        payload = self._get("/v1/capabilities")
        data = payload["data"]
        return CapabilitiesResult(
            api_version=str(data.get("api_version") or "v1"),
            jurisdiction=str(data.get("jurisdiction") or ""),
            languages=tuple(str(x) for x in data.get("languages") or ()),
            selection_profiles=tuple(str(x) for x in data.get("selection_profiles") or ()),
            operations=tuple((str(o), str(m)) for o, m in data.get("operations") or ()),
        )

    def current_release(self) -> ReleaseIdentity:
        payload = self._get("/v1/releases/current")
        data = payload["data"]
        return ReleaseIdentity(
            release_id=str(data.get("release_id") or ""),
            engine=str(data.get("engine") or ""),
            engine_version=str(data.get("engine_version") or ""),
            data_snapshot=str(data.get("data_snapshot") or ""),
            immutable=bool(data.get("immutable")),
            note=str(data.get("note") or ""),
        )

    def resolve(self, query: ResolveQuery) -> ResolveResult:
        payload = self._post("/v1/resolve", {"reference": query.reference, "jurisdiction": query.jurisdiction, "work": query.work})
        data = payload["data"]
        from lawvm.api.domain import ResolvedRef

        outcome_data = data.get("outcome")
        if not isinstance(outcome_data, dict):
            outcome_data = {}
        outcome = ResolvedRef(
            kind=str(outcome_data.get("kind") or ""),
            status=str(outcome_data.get("status") or ""),
            canonical_id=outcome_data.get("canonical_id"),
            engine_id=outcome_data.get("engine_id"),
            address=outcome_data.get("address"),
            display=str(outcome_data.get("display") or ""),
            note=str(outcome_data.get("note") or ""),
        )
        return ResolveResult(
            reference=str(data.get("reference") or query.reference),
            jurisdiction=str(data.get("jurisdiction") or query.jurisdiction),
            outcome=outcome,
        )

    def state(self, query: StateQuery) -> StateResult:
        payload = self._post(
            "/v1/state/query",
            {
                "statute_id": query.statute_id,
                "provision": query.provision,
                "as_of": query.as_of,
                "jurisdiction": query.jurisdiction,
                "query_type": query.query_type,
                "territory": query.territory,
                "include_ir": query.include_ir,
            },
        )
        return StateResult(query=query, release=self.current_release(), payload=payload["data"])

    def timeline(self, query: TimelineQuery) -> TimelineResult:
        body = to_jsonable(query)
        assert isinstance(body, dict)
        payload = self._post("/v1/timeline/query", body)
        data = payload["data"]
        from lawvm.api.domain import TimelineVersion

        versions = tuple(
            TimelineVersion(
                effective=str(v.get("effective") or ""),
                expires=v.get("expires"),
                content_hash=v.get("content_hash"),
                content_state=str(v.get("content_state") or ""),
                action=v.get("action"),
                source_id=v.get("source_id"),
                source_ref=v.get("source_ref"),
            )
            for v in data.get("versions") or ()
        )
        return TimelineResult(
            statute_id=str(data.get("statute_id") or ""),
            provision=str(data.get("provision") or ""),
            change_dates=tuple(str(d) for d in data.get("change_dates") or ()),
            versions=versions,
            derived=bool(data.get("derived", True)),
        )

    def work(self, statute_id: str, jurisdiction: str = "fi") -> WorkSummary | None:
        try:
            payload = self._get(f"/v1/works/{_path_statute_id(statute_id)}")
        except RemoteServiceError as exc:
            if exc.status_code == 404:
                return None
            raise
        data = payload["data"]
        return WorkSummary(
            statute_id=str(data.get("statute_id") or ""),
            engine_id=str(data.get("engine_id") or ""),
            title=str(data.get("title") or ""),
            jurisdiction=str(data.get("jurisdiction") or ""),
            change_dates=tuple(str(d) for d in data.get("change_dates") or ()),
            current_url=str(data.get("current_url") or ""),
            amendment_url=str(data.get("amendment_url") or ""),
        )

    def batch(self, items: tuple[BatchItem, ...]) -> dict[str, Any]:
        payload = self._post(
            "/v1/batch",
            {"items": [{"key": i.key, "op": i.op, "query": to_jsonable(i.query)} for i in items]},
        )
        return payload["data"]

    # -- slice 2/3: wire-data accessors (typed reconstruction deferred, Q10) --

    def structure(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        assert isinstance(body, dict)
        return self._post("/v1/structure/query", body)["data"]

    def compare(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        assert isinstance(body, dict)
        return self._post("/v1/compare", body)["data"]

    def documents(self, reference: str | None = None) -> dict[str, Any]:
        payload = self._post("/v1/documents/query", {"reference": reference})
        return payload["data"]

    def document_effects(self, document_id: str) -> dict[str, Any]:
        return self._get(f"/v1/documents/{_path_statute_id(document_id)}/effects")["data"]

    def document_provision_links(self, document_id: str) -> dict[str, Any]:
        return self._get(f"/v1/documents/{_path_statute_id(document_id)}/provision-links")["data"]

    def effect_set(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        assert isinstance(body, dict)
        return self._post("/v1/effect-sets/resolve", body)["data"]

    def search(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        assert isinstance(body, dict)
        return self._post("/v1/search/diachronic", body)["data"]

    def events(self, query: Any) -> dict[str, Any]:
        body = to_jsonable(query)
        assert isinstance(body, dict)
        params = {
            k: v
            for k, v in body.items()
            if k in {"jurisdiction", "since_date", "cursor", "limit"}
        }
        return self._get("/v1/events", params=params)["data"]

    def upcoming_effects(self, as_of: str, *, jurisdiction: str = "fi") -> dict[str, Any]:
        return self._get("/v1/upcoming-effects", params={"as_of": as_of, "jurisdiction": jurisdiction})["data"]

    def exports(self) -> dict[str, Any]:
        return self._get("/v1/exports")["data"]
