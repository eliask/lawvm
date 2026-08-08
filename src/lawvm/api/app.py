"""LawVM Semantic API — HTTP/OpenAPI adapter (layer C).

A thin FastAPI transport over :class:`~lawvm.api.service.LawVMService`. The
route layer only: parses/validates JSON, pins the release, negotiates the
envelope, serializes domain results, and maps transport errors. **No legal
semantics live here** — the service is the only semantic owner (pro note b).

FastAPI is imported lazily so the base package works without it; install the
``api`` extra (``uv sync --extra api``) to serve.

Run:  ``uv run uvicorn lawvm.api.app:app``  or  ``lawvm-api --port 8088``
"""

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any

from lawvm.api.domain import (
    BatchItem,
    CompareQuery,
    DETAIL_STANDARD,
    EffectSetQuery,
    EventsQuery,
    QueryValidationError,
    ResolveQuery,
    SearchQuery,
    StateQuery,
    StructureQuery,
    TimelineQuery,
    to_jsonable,
)
from lawvm.api.projection import project_detail
from lawvm.api.service import (
    LocalService,
    LocalServiceConfig,
    LawVMService,
    MAX_BATCH_ITEMS,
    WorkNotFoundError,
    envelope_data,
    envelope_etag,
    statute_id_from_path,
)


class MalformedJsonError(ValueError):
    """Request body was not a JSON object. Maps to HTTP 400."""


class GoneReleaseError(Exception):
    """The client pinned a release this service does not serve. Maps to HTTP 410."""

    def __init__(self, release_id: str) -> None:
        self.release_id = release_id
        super().__init__(f"release {release_id!r} is not served")


class RequestBodyTooLargeError(ValueError):
    """The HTTP request body exceeded the transport's structural bound."""


MAX_REQUEST_BODY_BYTES = 1 << 20


def _require_fastapi() -> None:
    try:
        import fastapi  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "lawvm[api] extra is not installed; run `uv sync --extra api` or `pip install 'lawvm[api]'`"
        ) from exc


def _decode_json(raw: bytes) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MalformedJsonError("malformed JSON body") from exc
    if not isinstance(value, dict):
        raise MalformedJsonError("request body must be a JSON object")
    return value


def _batch_item_from_dict(item: dict[str, Any]) -> BatchItem:
    op = item.get("op")
    if not isinstance(op, str) or op not in {"resolve", "state", "timeline"}:
        raise QueryValidationError(f"batch: unknown or missing op {op!r}")
    key = item.get("key")
    if not isinstance(key, str) or not key:
        raise QueryValidationError("batch: each item needs a non-empty string 'key'")
    raw_query = item.get("query")
    if not isinstance(raw_query, dict):
        raise QueryValidationError(f"batch[{key}]: missing 'query' object")
    if op == "resolve":
        query: Any = ResolveQuery.from_dict(raw_query)
    elif op == "state":
        query = StateQuery.from_dict(raw_query)
    else:
        query = TimelineQuery.from_dict(raw_query)
    return BatchItem(key=key, op=op, query=query)


def create_app(service: LawVMService | None = None):
    """Build the FastAPI app over a service instance (defaults to LocalService)."""
    _require_fastapi()
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse, PlainTextResponse
    from starlette.concurrency import run_in_threadpool

    svc: LawVMService = service or LocalService()

    app = FastAPI(
        title="LawVM Semantic API",
        version="0.1.0-dev",
        description=(
            "Versioned read surface over precomputed, checked LawVM projections. "
            "Not legal information; every response is pinned to a release."
        ),
    )

    def _request_id(request: Request) -> str:
        return str(request.headers.get("x-request-id") or uuid.uuid4().hex[:16])

    def _pin(request: Request) -> None:
        pinned = request.headers.get("x-lawvm-release-id")
        current = svc.current_release().release_id
        if pinned and pinned != current:
            raise GoneReleaseError(pinned)

    def _respond(
        schema: str,
        data: Any,
        request_id: str,
        *,
        detail_requested: str = DETAIL_STANDARD,
        detail_provided: str = DETAIL_STANDARD,
        detail_note: str = "",
        cache_control: str | None = None,
    ):
        body = envelope_data(svc.current_release(), schema, data)
        body["request_id"] = request_id
        body["detail"] = {"requested": detail_requested, "provided": detail_provided}
        if detail_note:
            body["detail"]["note"] = detail_note
        etag = envelope_etag(body)
        if cache_control is None:
            # CONSULT_QUERIES.md Q11: mutable dev revalidates via ETag; only
            # immutable releases may use a long-lived shared cache.
            cache_control = "public, max-age=31536000, immutable" if svc.current_release().immutable else "no-cache"
        return JSONResponse(
            body,
            headers={
                "X-LawVM-Release-Id": svc.current_release().release_id,
                "ETag": etag,
                "Cache-Control": cache_control,
            },
        )

    async def _read_object(request: Request) -> dict[str, Any]:
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_REQUEST_BODY_BYTES:
                raise RequestBodyTooLargeError(f"request body exceeds {MAX_REQUEST_BODY_BYTES} bytes")
            raw.extend(chunk)
        return _decode_json(bytes(raw))

    @app.exception_handler(GoneReleaseError)
    async def _gone_handler(request: Request, exc: GoneReleaseError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse({"code": "LAWVM_RELEASE_NOT_SERVED", "release_id": exc.release_id}, status_code=410)

    @app.exception_handler(QueryValidationError)
    async def _validation_handler(request: Request, exc: QueryValidationError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse({"code": "LAWVM_INVALID_QUERY", "detail": str(exc)}, status_code=422)

    @app.exception_handler(RequestBodyTooLargeError)
    async def _body_too_large_handler(
        request: Request,
        exc: RequestBodyTooLargeError,  # noqa: ARG001
    ) -> JSONResponse:
        return JSONResponse(
            {"code": "LAWVM_REQUEST_BODY_TOO_LARGE", "detail": str(exc)},
            status_code=413,
        )

    @app.exception_handler(WorkNotFoundError)
    async def _work_handler(request: Request, exc: WorkNotFoundError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {"code": "LAWVM_WORK_NOT_FOUND", "statute_id": exc.statute_id, "detail": exc.reason},
            status_code=404,
        )

    @app.exception_handler(MalformedJsonError)
    async def _json_handler(request: Request, exc: MalformedJsonError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse({"code": "LAWVM_INVALID_JSON", "detail": str(exc)}, status_code=400)

    @app.get("/healthz")
    def healthz() -> PlainTextResponse:
        return PlainTextResponse("ok")

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        ready = svc.readyz()
        return JSONResponse(
            {
                "ok": ready.ok,
                "checks": [{"name": name, "status": status} for name, status in ready.checks],
            },
            status_code=200 if ready.ok else 503,
        )

    @app.get("/v1/capabilities")
    async def capabilities(request: Request) -> JSONResponse:
        data = await run_in_threadpool(svc.capabilities)
        return _respond("lawvm.capabilities.v1", to_jsonable(data), _request_id(request))

    @app.get("/v1/stats")
    async def stats(request: Request) -> JSONResponse:
        _pin(request)
        data = await run_in_threadpool(svc.stats)
        return _respond("lawvm.stats.v1", data, _request_id(request))

    @app.get("/v1/releases/current")
    async def release_current(request: Request) -> JSONResponse:
        _pin(request)
        data = await run_in_threadpool(svc.current_release)
        return _respond("lawvm.release.v1", to_jsonable(data), _request_id(request))

    @app.post("/v1/resolve")
    async def resolve(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = ResolveQuery.from_dict(body)
        result = await run_in_threadpool(svc.resolve, query)
        return _respond("lawvm.resolve.v1", to_jsonable(result), _request_id(request))

    @app.post("/v1/state/query")
    async def state_query(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = StateQuery.from_dict(body)
        result = await run_in_threadpool(svc.state, query)
        data, provided, note = project_detail("state", dict(result.payload), query.detail)
        return _respond(
            "lawvm.state.v1",
            data,
            _request_id(request),
            detail_requested=query.detail,
            detail_provided=provided,
            detail_note=note,
        )

    @app.post("/v1/timeline/query")
    async def timeline_query(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = TimelineQuery.from_dict(body)
        result = await run_in_threadpool(svc.timeline, query)
        data, provided, note = project_detail("timeline", result, query.detail)
        return _respond(
            "lawvm.timeline.v1",
            data,
            _request_id(request),
            detail_requested=query.detail,
            detail_provided=provided,
            detail_note=note,
        )

    @app.post("/v1/batch")
    async def batch(request: Request) -> JSONResponse:
        body = await _read_object(request)
        pinned = body.get("release")
        if isinstance(pinned, str) and pinned != svc.current_release().release_id:
            raise GoneReleaseError(pinned)
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise QueryValidationError("batch: 'items' must be a non-empty list")
        if len(raw_items) > MAX_BATCH_ITEMS:
            raise QueryValidationError(f"batch: at most {MAX_BATCH_ITEMS} items are allowed")
        items = tuple(_batch_item_from_dict(item) for item in raw_items if isinstance(item, dict))
        if len(items) != len(raw_items):
            raise QueryValidationError("batch: every item must be an object")
        result = await run_in_threadpool(svc.batch, items)
        return _respond("lawvm.batch.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/works/{statute_id}")
    async def work_get(statute_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(statute_id)
        summary = await run_in_threadpool(svc.work, canonical)
        if summary is None:
            raise WorkNotFoundError(canonical, "no work record served")
        return _respond("lawvm.work.v1", to_jsonable(summary), _request_id(request))

    @app.get("/v1/works/{statute_id}/change-dates")
    async def change_dates(statute_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(statute_id)
        summary = await run_in_threadpool(svc.work, canonical)
        if summary is None:
            raise WorkNotFoundError(canonical, "no transition-graph export served")
        data = {"statute_id": summary.statute_id, "change_dates": list(summary.change_dates)}
        return _respond("lawvm.change_dates.v1", data, _request_id(request))

    @app.post("/v1/structure/query")
    async def structure_query(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = StructureQuery.from_dict(body)
        result = await run_in_threadpool(svc.structure, query)
        return _respond("lawvm.structure.v1", to_jsonable(result), _request_id(request))

    @app.post("/v1/compare")
    async def compare(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = CompareQuery.from_dict(body)
        result = await run_in_threadpool(svc.compare, query)
        data, provided, note = project_detail("compare", result, query.detail)
        return _respond(
            "lawvm.compare.v1",
            data,
            _request_id(request),
            detail_requested=query.detail,
            detail_provided=provided,
            detail_note=note,
        )

    @app.post("/v1/documents/query")
    async def documents_query(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        reference = body.get("reference") if isinstance(body.get("reference"), str) else None
        result = await run_in_threadpool(svc.documents, reference)
        detail = body.get("detail", DETAIL_STANDARD)
        data, provided, note = project_detail("documents", result, detail)
        return _respond(
            "lawvm.documents.v1",
            data,
            _request_id(request),
            detail_requested=str(detail) if isinstance(detail, str) else DETAIL_STANDARD,
            detail_provided=provided,
            detail_note=note,
        )

    @app.get("/v1/documents/{document_id}")
    async def document_get(document_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(document_id)
        found = next(
            (d for d in (await run_in_threadpool(svc.documents)).documents if d.document_id == canonical),
            None,
        )
        if found is None:
            raise WorkNotFoundError(canonical, "no such document in served source artifacts")
        detail = request.query_params.get("detail", DETAIL_STANDARD)
        data, provided, note = project_detail("document", found, detail)
        return _respond(
            "lawvm.document.v1",
            data,
            _request_id(request),
            detail_requested=str(detail),
            detail_provided=provided,
            detail_note=note,
        )

    @app.get("/v1/documents/{document_id}/effects")
    async def document_effects(document_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(document_id)
        result = await run_in_threadpool(svc.document_effects, canonical)
        if result is None:
            raise WorkNotFoundError(canonical, "no effects found for this document")
        detail = request.query_params.get("detail", DETAIL_STANDARD)
        data, provided, note = project_detail("effects", result, detail)
        return _respond(
            # Q1: versioned as *derived* so replacing it with a canonical
            # LegalEffect projection cannot silently strengthen its claim.
            "lawvm.effects.derived.v1",
            data,
            _request_id(request),
            detail_requested=str(detail),
            detail_provided=provided,
            detail_note=note,
        )

    @app.get("/v1/documents/{document_id}/provision-links")
    async def document_provision_links(document_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(document_id)
        result = await run_in_threadpool(svc.document_provision_links, canonical)
        if result is None:
            raise WorkNotFoundError(canonical, "no provision links found for this document")
        return _respond("lawvm.provision_links.v1", to_jsonable(result), _request_id(request))

    @app.post("/v1/effect-sets/resolve")
    async def effect_set(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = EffectSetQuery.from_dict(body)
        result = await run_in_threadpool(svc.effect_set, query)
        return _respond("lawvm.effect_sets.v1", to_jsonable(result), _request_id(request))

    @app.post("/v1/search/diachronic")
    async def search(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = SearchQuery.from_dict(body)
        result = await run_in_threadpool(svc.search, query)
        data, provided, note = project_detail("search", result, query.detail)
        return _respond(
            "lawvm.search.v1",
            data,
            _request_id(request),
            detail_requested=query.detail,
            detail_provided=provided,
            detail_note=note,
        )

    @app.get("/v1/events")
    async def events(request: Request) -> JSONResponse:
        _pin(request)
        raw = {
            "jurisdiction": request.query_params.get("jurisdiction", "fi"),
            "since_date": request.query_params.get("since_date") or None,
            "cursor": request.query_params.get("cursor") or None,
            "limit": request.query_params.get("limit", "50"),
        }
        query = EventsQuery.from_dict(raw)
        result = await run_in_threadpool(svc.events, query)
        return _respond("lawvm.events.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/upcoming-effects")
    async def upcoming_effects(request: Request) -> JSONResponse:
        _pin(request)
        from lawvm.api.domain import iso_utc_now

        today = request.query_params.get("as_of", iso_utc_now()[:10])
        result = await run_in_threadpool(
            svc.upcoming_effects, today, jurisdiction=request.query_params.get("jurisdiction", "fi")
        )
        return _respond("lawvm.upcoming_effects.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/exports")
    async def exports(request: Request) -> JSONResponse:
        _pin(request)
        result = await run_in_threadpool(svc.exports)
        return _respond("lawvm.exports.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/exports/{export_id}")
    async def export_descriptor(export_id: str, request: Request) -> JSONResponse:
        _pin(request)
        result = await run_in_threadpool(svc.exports)
        found = next((a for a in result.artifacts if a.export_id == export_id), None)
        if found is None:
            raise WorkNotFoundError(export_id, "no such export")
        return _respond("lawvm.export.v1", to_jsonable(found), _request_id(request))

    @app.get("/v1/exports/{export_id}/download")
    async def export_download(export_id: str, request: Request) -> Any:
        _pin(request)
        from fastapi.responses import FileResponse

        path = await run_in_threadpool(svc.export_file, export_id)
        return FileResponse(path, media_type="application/x-sqlite3", filename=path.name)

    return app


def main(argv: list[str] | None = None) -> None:
    """Console entry: run the HTTP server (requires the ``api`` extra)."""
    _require_fastapi()
    try:
        import uvicorn
    except ImportError as exc:
        print("error: lawvm[api] extra not installed; run `uv sync --extra api`", file=sys.stderr)
        raise SystemExit(2) from exc

    parser = argparse.ArgumentParser(prog="lawvm-api")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument(
        "--transition-dir",
        default=None,
        help="directory of transition-graph.v1 .db exports (for timeline/change-dates/work)",
    )
    parser.add_argument("--runtime-cache-size", type=int, default=50)
    args = parser.parse_args(argv)

    config = LocalServiceConfig(
        transition_dir=Path(args.transition_dir) if args.transition_dir else None,
        runtime_cache_size=args.runtime_cache_size,
    )
    service = LocalService(config)
    app = create_app(service)
    uvicorn.run(app, host=args.host, port=args.port)
