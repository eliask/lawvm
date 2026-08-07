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
    QueryValidationError,
    ResolveQuery,
    StateQuery,
    TimelineQuery,
    to_jsonable,
)
from lawvm.api.service import (
    LocalService,
    LocalServiceConfig,
    LawVMService,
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

    def _respond(schema: str, data: Any, request_id: str):
        body = envelope_data(svc.current_release(), schema, data)
        body["request_id"] = request_id
        etag = envelope_etag(body)
        return JSONResponse(
            body,
            headers={
                "X-LawVM-Release-Id": svc.current_release().release_id,
                "ETag": etag,
                "Cache-Control": "public, max-age=60",
            },
        )

    async def _read_object(request: Request) -> dict[str, Any]:
        raw = await request.body()
        return _decode_json(raw)

    @app.exception_handler(GoneReleaseError)
    async def _gone_handler(request: Request, exc: GoneReleaseError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse({"code": "LAWVM_RELEASE_NOT_SERVED", "release_id": exc.release_id}, status_code=410)

    @app.exception_handler(QueryValidationError)
    async def _validation_handler(request: Request, exc: QueryValidationError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse({"code": "LAWVM_INVALID_QUERY", "detail": str(exc)}, status_code=422)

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
        return _respond("lawvm.state.v1", dict(result.payload), _request_id(request))

    @app.post("/v1/timeline/query")
    async def timeline_query(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = TimelineQuery.from_dict(body)
        result = await run_in_threadpool(svc.timeline, query)
        return _respond("lawvm.timeline.v1", to_jsonable(result), _request_id(request))

    @app.post("/v1/batch")
    async def batch(request: Request) -> JSONResponse:
        body = await _read_object(request)
        pinned = body.get("release")
        if isinstance(pinned, str) and pinned != svc.current_release().release_id:
            raise GoneReleaseError(pinned)
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise QueryValidationError("batch: 'items' must be a non-empty list")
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
    parser.add_argument("--runtime-cache-size", type=int, default=8)
    args = parser.parse_args(argv)

    config = LocalServiceConfig(
        transition_dir=Path(args.transition_dir) if args.transition_dir else None,
        runtime_cache_size=args.runtime_cache_size,
    )
    service = LocalService(config)
    app = create_app(service)
    uvicorn.run(app, host=args.host, port=args.port)
