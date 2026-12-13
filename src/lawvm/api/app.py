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
import hashlib
import json
import os
import secrets
import stat
import sys
import uuid
from pathlib import Path
from typing import Any, override

from lawvm.api.domain import (
    BatchItem,
    CompareQuery,
    DETAIL_STANDARD,
    EffectSetQuery,
    EventsQuery,
    ExportArtifact,
    QueryValidationError,
    ResolveQuery,
    SearchQuery,
    StateQuery,
    StructureQuery,
    TimelineQuery,
    to_jsonable,
)
from lawvm.api.projection import project_detail
from lawvm.api.profiles import UnsupportedJurisdictionError
from lawvm.api.selected_read import AKN_SELECTED_LEGAL_STATE_UNAVAILABLE, legal_source
from lawvm.api.service import (
    ContentBlobUndecodable,
    EffectsUnavailableError,
    ExportUnreadable,
    LocalService,
    LocalServiceConfig,
    LawVMService,
    MAX_BATCH_ITEMS,
    StructureDateNotCheckpoint,
    WorkNotFoundError,
    _projection_parts,
    envelope_data,
    envelope_etag,
    statute_id_from_path,
)
from lawvm.core.akn_projection import AKN_SOURCE_PROFILE, AknDiagnosticMode, AknProjectionResult
from lawvm.core.timeline_results import MaterializationUnavailableError
from lawvm.substrate.transition_graph_replay import TransitionGraphProjectionError


def _same_file_generation(left: os.stat_result, right: os.stat_result) -> bool:
    """Receive the same immutable file, including same-size replacements."""
    return (
        left.st_dev, left.st_ino, left.st_size, left.st_mtime_ns, left.st_ctime_ns,
    ) == (
        right.st_dev, right.st_ino, right.st_size, right.st_mtime_ns, right.st_ctime_ns,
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
    if not isinstance(op, str) or op not in {"resolve", "state", "timeline", "compare"}:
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
    elif op == "compare":
        query = CompareQuery.from_dict(raw_query)
    else:
        query = TimelineQuery.from_dict(raw_query)
    return BatchItem(key=key, op=op, query=query)


def create_app(
    service: LawVMService | None = None,
    *,
    cors_origins: tuple[str, ...] = (),
):
    """Build the FastAPI app over a service instance (defaults to LocalService)."""
    _require_fastapi()
    from fastapi import FastAPI, Request
    from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
    import anyio
    from anyio import AsyncFile
    from starlette.concurrency import run_in_threadpool
    from starlette.datastructures import MutableHeaders
    from starlette.types import Receive, Scope, Send

    svc: LawVMService = service or LocalService()

    async def _send_response_start(send: Send, status_code: int, raw_headers: list[tuple[bytes, bytes]]) -> None:
        # ASGI ``http.response.start`` requires this exact key; it is the
        # protocol's wire field, not a LawVM schema field.
        await send({"type": "http.response.start", "status": status_code, "headers": raw_headers})

    class DescriptorBoundFileResponse(FileResponse):
        """One immutable export handle, admitted before any response headers.

        LOCAL_PROTOCOL: the locked Starlette FileResponse owns range parsing,
        If-Range and multipart layout. Only its three byte-source hooks change;
        no handler or pathsend extension may reopen the pathname after admission.
        Published export files must remain immutable; atomic replacement is safe.
        """

        def __init__(self, path: Path, descriptor: ExportArtifact, *, headers: dict[str, str]) -> None:
            super().__init__(path, media_type=descriptor.media_type, filename=path.name, headers=headers)
            self._descriptor = descriptor
            self._file: AsyncFile[bytes] | None = None

        def _held_file(self) -> AsyncFile[bytes]:
            if self._file is None:
                raise RuntimeError("export response has no admitted file")
            return self._file

        @staticmethod
        def _open_readonly(path: str, flags: int) -> int:
            # A replaced POSIX FIFO must not block acquisition before fstat
            # can reject it. NONBLOCK has no effect on regular export files.
            if os.name == "posix":
                flags |= os.O_NONBLOCK
            return os.open(path, flags)

        @override
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            descriptor = self._descriptor
            if type(descriptor.size_bytes) is not int or descriptor.size_bytes < 0 or type(descriptor.sha256) is not str:
                raise ExportUnreadable(descriptor.export_id, "export descriptor has invalid size/digest fields")
            # Register ownership before cancellation can leave the acquisition
            # await; cleanup below also covers verification and range failures.
            with anyio.CancelScope(shield=True):
                try:
                    self._file = await anyio.open_file(self.path, "rb", opener=self._open_readonly)
                except OSError as exc:
                    raise ExportUnreadable(descriptor.export_id, "export bytes are unavailable") from exc
            file = self._file
            if file is None:
                # A scope that swallowed the acquisition leaves no file to own.
                raise ExportUnreadable(descriptor.export_id, "export bytes are unavailable")
            try:
                try:
                    after = await self._receive_file(file)
                except OSError as exc:
                    raise ExportUnreadable(descriptor.export_id, "export bytes could not be checked") from exc
                self.stat_result = after
                self.set_stat_headers(after)
                await super().__call__(scope, receive, send)
            finally:
                self._file = None
                with anyio.CancelScope(shield=True):
                    await file.aclose()

        async def _receive_file(self, file: AsyncFile[bytes]) -> os.stat_result:
            descriptor = self._descriptor
            before = await run_in_threadpool(os.fstat, file.wrapped.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size != descriptor.size_bytes:
                raise ExportUnreadable(descriptor.export_id, "export size differs from its descriptor")
            digest = hashlib.sha256()
            size = 0
            while size <= descriptor.size_bytes:
                chunk = await file.read(min(1 << 20, descriptor.size_bytes + 1 - size))
                if not chunk:
                    break
                digest.update(chunk)
                size += len(chunk)
            after = await run_in_threadpool(os.fstat, file.wrapped.fileno())
            if not _same_file_generation(before, after) or size != descriptor.size_bytes:
                raise ExportUnreadable(descriptor.export_id, "export changed while its descriptor was checked")
            if digest.hexdigest() != descriptor.sha256:
                raise ExportUnreadable(descriptor.export_id, "export digest differs from its descriptor")
            await file.seek(0)
            return after

        async def _send_interval(self, send: Send, start: int, end: int, *, final: bool) -> None:
            file = self._held_file()
            await file.seek(start)
            if start == end:
                await send({"type": "http.response.body", "body": b"", "more_body": not final})
            while start < end:
                chunk = await file.read(min(self.chunk_size, end - start))
                if not chunk:
                    raise ExportUnreadable(self._descriptor.export_id, "admitted export was truncated during response")
                start += len(chunk)
                await send({"type": "http.response.body", "body": chunk, "more_body": start < end or not final})

        @override
        async def _handle_simple(self, send: Send, send_header_only: bool, send_pathsend: bool) -> None:
            await _send_response_start(send, self.status_code, self.raw_headers)
            if send_header_only:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            else:
                await self._send_interval(send, 0, self._descriptor.size_bytes, final=True)

        @override
        async def _handle_single_range(self, send: Send, start: int, end: int, file_size: int, send_header_only: bool) -> None:
            headers = MutableHeaders(raw=list(self.raw_headers))
            headers["content-range"] = f"bytes {start}-{end - 1}/{file_size}"
            headers["content-length"] = str(end - start)
            await _send_response_start(send, 206, headers.raw)
            if send_header_only:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            else:
                await self._send_interval(send, start, end, final=True)

        @override
        async def _handle_multiple_ranges(self, send: Send, ranges: list[tuple[int, int]], file_size: int, send_header_only: bool) -> None:
            boundary = secrets.token_hex(13)
            content_length, header_generator = self.generate_multipart(ranges, boundary, file_size, self.headers["content-type"])
            headers = MutableHeaders(raw=list(self.raw_headers))
            headers["content-type"] = f"multipart/byteranges; boundary={boundary}"
            headers["content-length"] = str(content_length)
            await _send_response_start(send, 206, headers.raw)
            if send_header_only:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            else:
                for start, end in ranges:
                    await send({"type": "http.response.body", "body": header_generator(start, end), "more_body": True})
                    await self._send_interval(send, start, end, final=False)
                    await send({"type": "http.response.body", "body": b"\r\n", "more_body": True})
                await send({"type": "http.response.body", "body": f"--{boundary}--".encode("latin-1"), "more_body": False})

    app = FastAPI(
        title="LawVM Semantic API",
        version="0.1.0-dev",
        description=(
            "Versioned read surface over precomputed, checked LawVM projections. "
            "Not legal information; every response is pinned to a release."
        ),
    )

    # The browser timeline can consume the read-only export catalog and SQLite
    # download routes directly.  CORS stays opt-in: deployments which serve the
    # viewer from another origin name that origin explicitly, while the default
    # API surface remains same-origin only.  Only GET/OPTIONS and the release
    # pin header needed by that projection lane are admitted.
    if cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_methods=["GET", "OPTIONS"],
            allow_headers=["X-LawVM-Release-Id"],
            expose_headers=["ETag", "X-LawVM-Release-Id"],
        )

    def _request_id(request: Request) -> str:
        return str(request.headers.get("x-request-id") or uuid.uuid4().hex[:16])

    def _pin(request: Request) -> None:
        pinned = request.headers.get("x-lawvm-release-id")
        current = svc.current_release().release_id
        if pinned and pinned != current:
            raise GoneReleaseError(pinned)

    def _require_jurisdiction(request: Request) -> str:
        jurisdiction = request.query_params.get("jurisdiction")
        if not jurisdiction or not jurisdiction.strip():
            raise QueryValidationError("jurisdiction: required query parameter")
        return jurisdiction.strip()

    def _check_required_str(body: dict[str, Any], key: str) -> str:
        value = body.get(key)
        if not isinstance(value, str) or not value.strip():
            raise QueryValidationError(f"{key}: required string field")
        return value.strip()

    dated_read_unavailable_detail = "The selected legal state is unavailable for this date."
    dated_read_errors: dict[int | str, dict[str, Any]] = {
        503: {"description": dated_read_unavailable_detail},
    }
    refused_state_statuses = ("unavailable", "withheld")

    def _respond(
        schema: str,
        data: Any,
        request_id: str,
        *,
        detail_requested: str = DETAIL_STANDARD,
        detail_provided: str = DETAIL_STANDARD,
        detail_note: str = "",
        cache_control: str | None = None,
        selected_state_unavailable: bool = False,
    ):
        body = envelope_data(svc.current_release(), schema, data)
        body["request_id"] = request_id
        body["detail"] = {"requested": detail_requested, "provided": detail_provided}
        if selected_state_unavailable:
            detail_note = (
                f"{dated_read_unavailable_detail} {detail_note}" if detail_note else dated_read_unavailable_detail
            )
            cache_control = "no-store"
        if detail_note:
            body["detail"]["note"] = detail_note
        etag = envelope_etag(body)
        if cache_control is None:
            # CONSULT_QUERIES.md Q11: mutable dev revalidates via ETag; only
            # immutable releases may use a long-lived shared cache.
            cache_control = "public, max-age=31536000, immutable" if svc.current_release().immutable else "no-cache"
        return JSONResponse(
            body,
            status_code=503 if selected_state_unavailable else 200,
            headers={
                "X-LawVM-Release-Id": svc.current_release().release_id,
                "ETag": etag,
                "Cache-Control": cache_control,
            },
        )

    def _wants_akn(request: Request) -> bool:
        """Return whether the caller explicitly requested an AKN XML view.

        ``*/*`` (the default emitted by many HTTP clients) intentionally keeps
        the existing JSON representation.  Clients can use either the explicit
        ``Accept: application/akn+xml``/``application/xml`` header or
        ``?format=akn`` when a generic client cannot set ``Accept``.
        """
        requested_format = request.query_params.get("format", "").strip().lower()
        if requested_format:
            if requested_format not in {"json", "tree", "flat", "akn", "xml", "source"}:
                raise QueryValidationError("format: must be 'json', 'tree', 'flat', 'akn', 'xml' or 'source'")
            if requested_format in {"json", "tree", "flat"}:
                return False
            if requested_format in {"akn", "xml"}:
                return True
        accept = request.headers.get("accept", "")
        for media_range in accept.lower().split(","):
            media_type = media_range.split(";", 1)[0].strip()
            if media_type in {"application/akn+xml", "application/xml", "text/xml"}:
                return True
        return False

    def _wants_source_projection(request: Request) -> bool:
        """Return whether the caller explicitly requested ``lawvm.source``."""

        requested_format = request.query_params.get("format", "").strip().lower()
        if requested_format == "source":
            return True
        accept = request.headers.get("accept", "")
        return any(
            media_range.split(";", 1)[0].strip()
            == "application/vnd.lawvm.source+xml"
            for media_range in accept.lower().split(",")
        )

    def _respond_akn(result: AknProjectionResult, request_id: str) -> Response:
        current_release = svc.current_release()
        if result.as_of is not None:
            refusal = next(
                (
                    diagnostic for diagnostic in result.diagnostics
                    if diagnostic.code == AKN_SELECTED_LEGAL_STATE_UNAVAILABLE and diagnostic.blocking
                ),
                None,
            )
            if refusal is not None:
                # The AKN client consumes errors as JSON, even when it requested XML.
                return JSONResponse(
                    {
                        "code": refusal.code,
                        "detail": refusal.detail,
                        "statute_id": result.statute_id,
                        "as_of": result.as_of,
                        "query_type": result.query_type,
                        "territory": result.territory,
                    },
                    status_code=503,
                    headers={
                        "X-LawVM-Release-Id": current_release.release_id,
                        "X-LawVM-Request-Id": request_id,
                        "Cache-Control": "no-store",
                    },
                )
        cache_control = "public, max-age=31536000, immutable" if current_release.immutable else "no-cache"
        representation = (
            AKN_SOURCE_PROFILE
            if result.profile == AKN_SOURCE_PROFILE
            else "canonical_akn"
        )
        media_type = (
            "application/vnd.lawvm.source+xml"
            if representation == AKN_SOURCE_PROFILE
            else "application/xml"
        )
        return Response(
            content=result.xml,
            media_type=media_type,
            headers={
                "X-LawVM-Release-Id": current_release.release_id,
                "X-LawVM-Request-Id": request_id,
                "X-LawVM-Representation": representation,
                "X-LawVM-Projection-Profile": result.profile,
                "X-LawVM-Projection-Kind": result.kind,
                "X-LawVM-Projection-Status": result.status,
                "X-LawVM-Projection-Diagnostics": str(result.diagnostic_count()),
                "X-LawVM-Projection-Diagnostics-Mode": result.diagnostic_mode or "none",
                "X-LawVM-Projection-Query-Type": result.query_type,
                **({"X-LawVM-Projection-Territory": result.territory} if result.territory else {}),
                "ETag": f'"{result.content_sha256}"',
                "Cache-Control": cache_control,
                "Link": f'<{result.profile_uri}>; rel="profile"',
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

    @app.exception_handler(MaterializationUnavailableError)
    async def _degraded_handler(request: Request, exc: MaterializationUnavailableError) -> JSONResponse:  # noqa: ARG001
        account = exc.account.to_jsonable_dict()
        return JSONResponse(
            {
                "code": exc.error_code,
                "statute_id": exc.statute_id,
                "as_of": exc.as_of,
                "query_type": exc.query_type,
                "territory": exc.territory,
                "materialization_status": exc.materialization_status,
                "blocking_rule_ids": list(exc.blocking_rule_ids),
                "required_dimensions": list(exc.required_dimensions),
                # These rows are owned by the complete account.  Do not
                # rebuild them from path-only legacy projections at HTTP.
                "ambiguous_addresses": account["ambiguous_addresses"],
                "issues": account["issues"],
                "residuals": account["residuals"],
                "materialization": account,
                "detail": str(exc),
            },
            status_code=exc.http_status,
        )

    @app.exception_handler(WorkNotFoundError)
    async def _work_handler(request: Request, exc: WorkNotFoundError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {"code": "LAWVM_WORK_NOT_FOUND", "statute_id": exc.statute_id, "detail": exc.reason},
            status_code=404,
        )

    @app.exception_handler(ContentBlobUndecodable)
    async def _blob_handler(request: Request, exc: ContentBlobUndecodable) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {"code": "LAWVM_CONTENT_BLOB_UNDECODABLE", "rule_id": exc.rule_id, "detail": exc.detail},
            status_code=422,
        )

    @app.exception_handler(TransitionGraphProjectionError)
    async def _transition_projection_handler(request: Request, exc: TransitionGraphProjectionError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {"code": "LAWVM_TRANSITION_PROJECTION_REFUSED", "rule_id": exc.rule_id, "detail": str(exc)},
            status_code=422,
        )

    @app.exception_handler(StructureDateNotCheckpoint)
    async def _structure_date_handler(request: Request, exc: StructureDateNotCheckpoint) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {
                "code": "LAWVM_STRUCTURE_DATE_NOT_CHANGE_DATE",
                "rule_id": exc.rule_id,
                "statute_id": exc.statute_id,
                "as_of": exc.as_of,
                "detail": str(exc),
            },
            status_code=422,
        )

    @app.exception_handler(ExportUnreadable)
    async def _export_unreadable_handler(request: Request, exc: ExportUnreadable) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {
                "code": "LAWVM_EXPORT_UNREADABLE",
                "rule_id": exc.rule_id,
                "export_id": exc.export_id,
                "detail": exc.detail,
            },
            status_code=422,
        )

    @app.exception_handler(EffectsUnavailableError)
    async def _effects_unavailable_handler(request: Request, exc: EffectsUnavailableError) -> JSONResponse:  # noqa: ARG001
        # No served graph establishes nothing about the requested citation; this
        # is operational unavailability, not a verified empty effect set.
        return JSONResponse(
            {
                "code": "LAWVM_EFFECTS_UNAVAILABLE",
                "rule_id": exc.rule_id,
                "jurisdiction": exc.jurisdiction,
                "reason": exc.reason,
                "detail": str(exc),
            },
            status_code=503,
        )

    @app.exception_handler(MalformedJsonError)
    async def _json_handler(request: Request, exc: MalformedJsonError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse({"code": "LAWVM_INVALID_JSON", "detail": str(exc)}, status_code=400)

    @app.exception_handler(UnsupportedJurisdictionError)
    async def _jurisdiction_handler(request: Request, exc: UnsupportedJurisdictionError) -> JSONResponse:  # noqa: ARG001
        return JSONResponse(
            {"code": "LAWVM_UNSUPPORTED_JURISDICTION", "jurisdiction": exc.jurisdiction, "detail": str(exc)},
            status_code=422,
        )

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

    @app.post("/v1/state/query", responses=dated_read_errors)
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
            selected_state_unavailable=result.status in refused_state_statuses,
        )

    @app.post("/v1/timeline/query")
    async def timeline_query(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = TimelineQuery.from_dict(body)
        result = await run_in_threadpool(svc.timeline, query)
        data, provided, note = _projection_parts("timeline", result, query.detail)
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
        _pin(request)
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
        jurisdiction = _require_jurisdiction(request)
        summary = await run_in_threadpool(svc.work, canonical, jurisdiction)
        if summary is None:
            raise WorkNotFoundError(canonical, "no work record served")
        return _respond("lawvm.work.v1", to_jsonable(summary), _request_id(request))

    @app.get("/v1/works/{statute_id}/change-dates")
    async def change_dates(statute_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(statute_id)
        jurisdiction = _require_jurisdiction(request)
        summary = await run_in_threadpool(svc.work, canonical, jurisdiction)
        if summary is None:
            raise WorkNotFoundError(canonical, "no transition-graph export served")
        data = {"statute_id": summary.statute_id, "change_dates": list(summary.change_dates)}
        return _respond("lawvm.change_dates.v1", data, _request_id(request))

    @app.get("/v1/works/{statute_id}/document", responses=dated_read_errors)
    async def work_document_get(statute_id: str, request: Request) -> Any:
        _pin(request)
        canonical = statute_id_from_path(statute_id)
        jurisdiction = _require_jurisdiction(request)
        language = request.query_params.get("language")
        if not language or not language.strip():
            raise QueryValidationError("language: required query parameter")
        fmt = request.query_params.get("format", "").strip().lower()
        if fmt and fmt not in {"json", "tree", "flat", "akn", "xml", "source"}:
            raise QueryValidationError("format: must be 'json', 'tree', 'flat', 'akn', 'xml' or 'source'")
        projection = request.query_params.get("projection", "source").strip().lower()
        as_of = request.query_params.get("as_of")
        if as_of is not None:
            as_of = as_of.strip()
            if not as_of:
                raise QueryValidationError("as_of: must be YYYY-MM-DD when supplied")
            if projection == "source":
                projection = "pit"
        if projection not in {"source", "pit"}:
            raise QueryValidationError("projection: must be 'source' or 'pit'")
        if projection == "pit" and not as_of:
            raise QueryValidationError("projection=pit requires as_of=YYYY-MM-DD")
        query_type = request.query_params.get("query_type", "governing").strip() or "governing"
        territory = request.query_params.get("territory")
        territory = territory.strip() if territory is not None else None
        if territory == "":
            territory = None
        diagnostic_mode: AknDiagnosticMode | None = None
        raw_diagnostic_mode = request.query_params.get("diagnostics")
        if raw_diagnostic_mode is not None:
            if raw_diagnostic_mode.strip().lower() != "all":
                raise QueryValidationError("diagnostics: only 'all' is supported")
            diagnostic_mode = "all"
        wants_source_projection = _wants_source_projection(request)
        address = request.query_params.get("address")
        if address is not None:
            address = address.strip()
            if not address:
                raise QueryValidationError("address: must be non-empty when supplied")
            if wants_source_projection:
                raise QueryValidationError("lawvm.source cannot select one address")
            if diagnostic_mode is not None:
                raise QueryValidationError("address selection is not available with diagnostics")
            node_kwargs: dict[str, Any] = {
                "jurisdiction": jurisdiction,
                "language": language.strip(),
                "address": address,
            }
            if as_of is not None:
                node_kwargs["as_of"] = as_of
            if query_type != "governing":
                node_kwargs["query_type"] = query_type
            if territory is not None:
                node_kwargs["territory"] = territory
            result = await run_in_threadpool(
                svc.document_node,
                canonical,
                **node_kwargs,
            )
            return _respond(
                "lawvm.document_node.v1", to_jsonable(result), _request_id(request),
                selected_state_unavailable=result.as_of is not None and not result.available,
            )
        if wants_source_projection:
            if projection != "source" or as_of is not None:
                raise QueryValidationError("lawvm.source requires projection=source without as_of")
            if query_type != "governing" or territory is not None:
                raise QueryValidationError("lawvm.source cannot select query_type or territory")
            if fmt not in {"", "source"}:
                raise QueryValidationError(
                    "format conflicts with the lawvm.source Accept media type; "
                    "use format=source or remove that Accept value"
                )
            result = await run_in_threadpool(
                svc.source_akn,
                canonical,
                jurisdiction=jurisdiction,
                language=language.strip(),
                diagnostic_mode=diagnostic_mode,
            )
            return _respond_akn(result, _request_id(request))
        if fmt == "flat":
            if diagnostic_mode is not None:
                raise QueryValidationError("format=flat is not available with diagnostics")
            flat_kwargs: dict[str, Any] = {
                "jurisdiction": jurisdiction,
                "language": language.strip(),
            }
            if as_of is not None:
                flat_kwargs["as_of"] = as_of
            if query_type != "governing":
                flat_kwargs["query_type"] = query_type
            if territory is not None:
                flat_kwargs["territory"] = territory
            result = await run_in_threadpool(svc.flat_document, canonical, **flat_kwargs)
            return _respond(
                "lawvm.document.flat.v1", to_jsonable(result), _request_id(request),
                selected_state_unavailable=result.as_of is not None and not result.available,
            )
        wants_akn = _wants_akn(request)
        # The explicit diagnostic mode is itself a request for the rich XML
        # projection unless the caller explicitly forced the legacy JSON view.
        if diagnostic_mode == "all" and fmt in {"json", "tree"}:
            raise QueryValidationError("diagnostics=all requires the AKN XML projection")
        if diagnostic_mode == "all" and not fmt:
            wants_akn = True
        if wants_akn:
            result = await run_in_threadpool(
                svc.akn_document,
                canonical,
                jurisdiction=jurisdiction,
                language=language.strip(),
                as_of=as_of if projection == "pit" else None,
                query_type=query_type,
                territory=territory,
                diagnostic_mode="all" if diagnostic_mode == "all" else None,
            )
            return _respond_akn(result, _request_id(request))
        # JSON PIT: projection=pit with the JSON family (no AKN negotiation)
        # materializes the consolidated state into the same document tree.
        document_kwargs: dict[str, Any] = {
            "jurisdiction": jurisdiction,
            "language": language.strip(),
        }
        if as_of is not None:
            document_kwargs["as_of"] = as_of
        if query_type != "governing":
            document_kwargs["query_type"] = query_type
        if territory is not None:
            document_kwargs["territory"] = territory
        result = await run_in_threadpool(svc.document, canonical, **document_kwargs)
        return _respond(
            "lawvm.document.v1", to_jsonable(result), _request_id(request),
            selected_state_unavailable=result.as_of is not None and not result.available,
        )

    @app.post("/v1/works/{statute_id}/provisions/text", responses=dated_read_errors)
    async def provision_text_post(statute_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(statute_id)
        body = await _read_object(request)
        jurisdiction = _check_required_str(body, "jurisdiction")
        language = _check_required_str(body, "language")
        address = _check_required_str(body, "address")
        as_of = body.get("as_of")
        if as_of is not None and (not isinstance(as_of, str) or not as_of.strip()):
            raise QueryValidationError("as_of: must be YYYY-MM-DD when supplied")
        query_type = body.get("query_type", "governing")
        if not isinstance(query_type, str):
            raise QueryValidationError("query_type: must be a string")
        territory = body.get("territory")
        if territory is not None and not isinstance(territory, str):
            raise QueryValidationError("territory: must be a string when supplied")
        text_kwargs: dict[str, Any] = {
            "jurisdiction": jurisdiction,
            "language": language,
            "address": address,
        }
        if isinstance(as_of, str):
            text_kwargs["as_of"] = as_of.strip()
        if query_type != "governing":
            text_kwargs["query_type"] = query_type
        if isinstance(territory, str) and territory.strip():
            text_kwargs["territory"] = territory.strip()
        result = await run_in_threadpool(svc.provision_text, canonical, **text_kwargs)
        return _respond(
            "lawvm.provision_text.v1", to_jsonable(result), _request_id(request),
            selected_state_unavailable=result.as_of is not None and result.source == legal_source(False),
        )

    @app.post("/v1/works/{statute_id}/provisions/history")
    async def provision_history_post(statute_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(statute_id)
        body = await _read_object(request)
        jurisdiction = _check_required_str(body, "jurisdiction")
        language = _check_required_str(body, "language")
        address = _check_required_str(body, "address")
        result = await run_in_threadpool(
            svc.provision_history, canonical, jurisdiction=jurisdiction, language=language, address=address
        )
        return _respond("lawvm.provision_history.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/works/{statute_id}/versions")
    async def work_versions_get(statute_id: str, request: Request) -> JSONResponse:
        _pin(request)
        canonical = statute_id_from_path(statute_id)
        jurisdiction = _require_jurisdiction(request)
        result = await run_in_threadpool(svc.work_versions, canonical, jurisdiction=jurisdiction)
        return _respond("lawvm.work_versions.v1", to_jsonable(result), _request_id(request))

    @app.post("/v1/structure/query", responses=dated_read_errors)
    async def structure_query(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = StructureQuery.from_dict(body)
        result = await run_in_threadpool(svc.structure, query)
        return _respond(
            "lawvm.structure.v1", to_jsonable(result), _request_id(request),
            selected_state_unavailable=not result.available,
        )

    @app.post("/v1/compare", responses=dated_read_errors)
    async def compare(request: Request) -> JSONResponse:
        _pin(request)
        body = await _read_object(request)
        query = CompareQuery.from_dict(body)
        result = await run_in_threadpool(svc.compare, query)
        data, provided, note = _projection_parts("compare", result, query.detail)
        # v2: diff became str|null behind a comparison_status control signal —
        # a wire-type change, so the envelope version bumps rather than
        # silently mutating v1.
        return _respond(
            "lawvm.compare.v2",
            data,
            _request_id(request),
            detail_requested=query.detail,
            detail_provided=provided,
            detail_note=note,
            selected_state_unavailable=(
                data.get("left_status") in refused_state_statuses
                or data.get("right_status") in refused_state_statuses
            ),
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

    @app.get(
        "/v1/effects/by-proposal-citation",
        responses={503: {"description": "no served transition graph can answer this citation"}},
    )
    async def effects_by_proposal_citation(request: Request) -> JSONResponse:
        _pin(request)
        reference = request.query_params.get("reference")
        if not reference or not reference.strip():
            raise QueryValidationError("reference: required query parameter")
        jurisdiction = _require_jurisdiction(request)
        result = await run_in_threadpool(
            svc.effects_by_proposal_citation, reference, jurisdiction=jurisdiction
        )
        detail = request.query_params.get("detail", DETAIL_STANDARD)
        data, provided, note = project_detail("proposal_citation_effects", result, detail)
        return _respond(
            "lawvm.effects.by_proposal_citation.derived.v1",
            data,
            _request_id(request),
            detail_requested=str(detail),
            detail_provided=provided,
            detail_note=note,
        )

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
            residual = next((item for item in result.residuals if item.export_id == export_id), None)
            if residual is None:
                raise WorkNotFoundError(export_id, "no such export")
            raise ExportUnreadable(export_id, residual.detail)
        return _respond("lawvm.export.v1", to_jsonable(found), _request_id(request))

    @app.api_route("/v1/exports/{export_id}/download", methods=["GET", "HEAD"])
    async def export_download(export_id: str, request: Request) -> Any:
        _pin(request)
        exports_result = await run_in_threadpool(svc.exports)
        descriptor = next(
            (artifact for artifact in exports_result.artifacts if artifact.export_id == export_id),
            None,
        )
        residual = next(
            (item for item in exports_result.residuals if item.export_id == export_id),
            None,
        )
        if descriptor is None and residual is None:
            raise WorkNotFoundError(export_id, "no such export")
        if descriptor is None:
            raise ExportUnreadable(export_id, residual.detail if residual is not None else "export descriptor is unavailable")
        path = await run_in_threadpool(svc.export_file, export_id)
        release = svc.current_release()
        cache_control = "public, max-age=31536000, immutable" if release.immutable else "no-cache"
        return DescriptorBoundFileResponse(
            path,
            descriptor,
            headers={
                "X-LawVM-Release-Id": release.release_id,
                "ETag": f'"sha256:{descriptor.sha256}"',
                "Cache-Control": cache_control,
            },
        )

    @app.get("/v1/regimes")
    async def regimes(request: Request) -> JSONResponse:
        _pin(request)
        result = await run_in_threadpool(svc.regimes)
        return _respond("lawvm.regimes.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/regimes/{regime_id}/transitions")
    async def regime_transitions(regime_id: str, request: Request) -> JSONResponse:
        _pin(request)
        result = await run_in_threadpool(svc.regime_transitions, regime_id)
        return _respond("lawvm.regime_transitions.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/regimes/{regime_id}/effects")
    async def regime_effects(regime_id: str, request: Request) -> JSONResponse:
        _pin(request)
        result = await run_in_threadpool(svc.regime_effects, regime_id)
        return _respond("lawvm.regime_effects.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/regimes/{regime_id}/correspondence")
    async def regime_correspondence(regime_id: str, request: Request) -> JSONResponse:
        _pin(request)
        raw_limit = request.query_params.get("limit", "100")
        try:
            limit = int(raw_limit)
        except ValueError as exc:
            raise QueryValidationError("regime correspondence limit must be an integer") from exc
        result = await run_in_threadpool(
            svc.regime_correspondence,
            regime_id,
            boundary_id=request.query_params.get("boundary_id") or None,
            limit=limit,
        )
        return _respond("lawvm.regime_correspondence.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/regimes/{regime_id}/component-lineage")
    async def regime_component_lineage(regime_id: str, request: Request) -> JSONResponse:
        _pin(request)
        raw_limit = request.query_params.get("limit", "100")
        try:
            limit = int(raw_limit)
        except ValueError as exc:
            raise QueryValidationError("regime component lineage limit must be an integer") from exc
        result = await run_in_threadpool(
            svc.regime_component_lineage,
            regime_id,
            work_id=request.query_params.get("work_id") or None,
            address=request.query_params.get("address") or None,
            limit=limit,
        )
        return _respond("lawvm.regime_component_lineage.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/regimes/{regime_id}/at-date")
    async def regime_at_date(regime_id: str, request: Request) -> JSONResponse:
        _pin(request)
        as_of = request.query_params.get("as_of")
        if not as_of:
            raise QueryValidationError("regime at-date requires as_of")
        result = await run_in_threadpool(svc.regime_at_date, regime_id, as_of)
        return _respond("lawvm.regime_at_date.v1", to_jsonable(result), _request_id(request))

    @app.get("/v1/regimes/{regime_id}")
    async def regime(regime_id: str, request: Request) -> JSONResponse:
        _pin(request)
        result = await run_in_threadpool(svc.regime, regime_id)
        return _respond("lawvm.regime.v1", to_jsonable(result), _request_id(request))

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
        help="directory of transition-graph.v1/v2 .db exports (for timeline/change-dates/work)",
    )
    parser.add_argument("--runtime-cache-size", type=int, default=50)
    parser.add_argument("--pit-cache-size", type=int, default=50)
    parser.add_argument(
        "--cors-origin",
        action="append",
        default=[],
        help=(
            "browser origin allowed to read API exports (repeatable; "
            "for example http://127.0.0.1:8000)"
        ),
    )
    args = parser.parse_args(argv)

    config = LocalServiceConfig(
        transition_dir=Path(args.transition_dir) if args.transition_dir else None,
        runtime_cache_size=args.runtime_cache_size,
        pit_cache_size=args.pit_cache_size,
    )
    service = LocalService(config)
    app = create_app(service, cors_origins=tuple(args.cors_origin))
    uvicorn.run(app, host=args.host, port=args.port)
