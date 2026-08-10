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

import hashlib
from collections.abc import Mapping
from typing import Any, Literal, cast

from lawvm.api.domain import (
    BatchItem,
    CapabilitiesResult,
    DocumentNodeResult,
    DocumentResult,
    FlatDocumentResult,
    FlatDocumentRow,
    Readiness,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    ProvisionHistoryResult,
    ProvisionHistoryVersion,
    ProvisionTextResult,
    SnapshotInfo,
    StateQuery,
    StateResult,
    TimelineQuery,
    TimelineResult,
    VersionInfo,
    WorkSummary,
    WorkVersionsResult,
    QueryType,
    to_jsonable,
)
from lawvm.core.akn_projection import (
    AKN_CANONICAL_PROFILE,
    AKN_CANONICAL_PROFILE_URI,
    AKN_SOURCE_PROFILE,
    AKN_SOURCE_PROFILE_URI,
    AKN_NS,
    LAWVM_AKN_NS,
    AknDiagnosticMode,
    AknProjectionDiagnostic,
    AknProjectionResult,
)
from lawvm.core.xml_parse import parse_corpus_xml


def _path_statute_id(statute_id: str) -> str:
    """Map a canonical ``num/year`` statute id to the URL-path dash form ``num-year``."""
    from lawvm.finland.statute_id import canonical_statute_id

    return canonical_statute_id(statute_id).replace("/", "-")


def _payload_mapping(value: object) -> Mapping[str, object]:
    return cast(Mapping[str, object], value) if isinstance(value, Mapping) else {}


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _str_value(value: object, fallback: str = "") -> str:
    return value if isinstance(value, str) else fallback


def _str_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(item for item in value if isinstance(item, str))


def _query_type(value: object) -> QueryType:
    if value in {"governing", "in_force"}:
        return cast(QueryType, value)
    raise ValueError(f"remote response had an invalid query_type: {value!r}")


def _document_result(data: object, *, work_id: str, jurisdiction: str, language: str) -> DocumentResult:
    value = _payload_mapping(data)
    tree = _payload_mapping(value.get("tree"))
    return DocumentResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        title=_str_value(value.get("title")),
        node_kinds=_str_tuple(value.get("node_kinds")),
        tree=tree,
        source=str(value.get("source") or "official_source"),
        best_effort=bool(value.get("best_effort", True)),
        as_of=_str_or_none(value.get("as_of")),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
    )


def _flat_document_result(data: object, *, work_id: str, jurisdiction: str, language: str) -> FlatDocumentResult:
    value = _payload_mapping(data)
    rows: list[FlatDocumentRow] = []
    raw_body = value.get("body")
    if isinstance(raw_body, list):
        for raw_row in raw_body:
            row = _payload_mapping(raw_row)
            rows.append(
                FlatDocumentRow(
                    address=_str_value(row.get("address")),
                    kind=_str_value(row.get("kind")),
                    label=_str_value(row.get("label")),
                    num=_str_value(row.get("num")),
                    heading=_str_value(row.get("heading")),
                    eId=_str_or_none(row.get("eId")),
                    content=_str_value(row.get("content")),
                )
            )
    return FlatDocumentResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        title=_str_value(value.get("title")),
        body=tuple(rows),
        as_of=_str_or_none(value.get("as_of")),
        source=_str_value(value.get("source"), "official_source"),
        best_effort=bool(value.get("best_effort", True)),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
    )


def _document_node_result(data: object, *, work_id: str, jurisdiction: str, language: str, address: str) -> DocumentNodeResult:
    value = _payload_mapping(data)
    node_value = value.get("node")
    return DocumentNodeResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        address=_str_value(value.get("address"), address),
        found=bool(value.get("found")),
        node=_payload_mapping(node_value) if isinstance(node_value, Mapping) else None,
        source=_str_value(value.get("source"), "official_source"),
        as_of=_str_or_none(value.get("as_of")),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
    )


def _provision_text_result(data: object, *, work_id: str, jurisdiction: str, language: str, address: str) -> ProvisionTextResult:
    value = _payload_mapping(data)
    return ProvisionTextResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        address=_str_value(value.get("address"), address),
        available=bool(value.get("available")),
        text=_str_value(value.get("text")),
        source=_str_value(value.get("source"), "official_source"),
        as_of=_str_or_none(value.get("as_of")),
        query_type=_query_type(value.get("query_type") or "governing"),
        territory=_str_or_none(value.get("territory")),
    )


def _provision_history_result(data: object, *, work_id: str, jurisdiction: str, language: str, address: str) -> ProvisionHistoryResult:
    value = _payload_mapping(data)
    versions: list[ProvisionHistoryVersion] = []
    raw_versions = value.get("versions")
    if isinstance(raw_versions, list):
        for raw_version in raw_versions:
            version = _payload_mapping(raw_version)
            versions.append(
                ProvisionHistoryVersion(
                    effective=_str_value(version.get("effective")),
                    expires=_str_or_none(version.get("expires")),
                    content=_str_value(version.get("content")),
                    content_available=bool(version.get("content_available")),
                    content_hash=_str_or_none(version.get("content_hash")),
                    action=_str_or_none(version.get("action")),
                    source_id=_str_or_none(version.get("source_id")),
                    source_title=_str_or_none(version.get("source_title")),
                    published_on=_str_or_none(version.get("published_on")),
                    source_ref=_str_or_none(version.get("source_ref")),
                    transition_id=_str_or_none(version.get("transition_id")),
                )
            )
    return ProvisionHistoryResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        language=_str_value(value.get("language"), language),
        address=_str_value(value.get("address"), address),
        available=bool(value.get("available")),
        versions=tuple(versions),
        note=_str_value(value.get("note")),
        resolved_address=_str_or_none(value.get("resolved_address")),
    )


def _work_versions_result(data: object, *, work_id: str, jurisdiction: str) -> WorkVersionsResult:
    value = _payload_mapping(data)
    versions: list[VersionInfo] = []
    raw_versions = value.get("versions")
    if isinstance(raw_versions, list):
        for raw_version in raw_versions:
            version = _payload_mapping(raw_version)
            versions.append(
                VersionInfo(
                    effective=_str_value(version.get("effective")),
                    kind=_str_value(version.get("kind")),
                    source_id=_str_or_none(version.get("source_id")),
                    title=_str_or_none(version.get("title")),
                    published_on=_str_or_none(version.get("published_on")),
                    source_ref=_str_or_none(version.get("source_ref")),
                )
            )
    snapshots: list[SnapshotInfo] = []
    raw_snapshots = value.get("snapshots")
    if isinstance(raw_snapshots, list):
        for raw_snapshot in raw_snapshots:
            snapshot = _payload_mapping(raw_snapshot)
            snapshots.append(
                SnapshotInfo(
                    id=_str_value(snapshot.get("id")),
                    language=_str_value(snapshot.get("language")),
                    date=_str_or_none(snapshot.get("date")),
                )
            )
    return WorkVersionsResult(
        work_id=_str_value(value.get("work_id"), work_id),
        jurisdiction=_str_value(value.get("jurisdiction"), jurisdiction),
        title=_str_value(value.get("title")),
        enactment_date=_str_or_none(value.get("enactment_date")),
        published=_str_or_none(value.get("published")),
        commencement=_str_or_none(value.get("commencement")),
        languages=_str_tuple(value.get("languages")),
        versions=tuple(versions),
        snapshots=tuple(snapshots),
        best_effort=bool(value.get("best_effort", True)),
    )


class RemoteServiceError(RuntimeError):
    """A transport/HTTP error from the remote LawVM service."""

    def __init__(self, status_code: int, code: str, detail: str) -> None:
        self.status_code = status_code
        self.code = code
        self.detail = detail
        super().__init__(f"HTTP {status_code} {code}: {detail}")


class RemoteService:
    """LawVMService over HTTP (same wire data as LocalService)."""

    def __init__(self, base_url: str, *, timeout: float = 300.0, transport: Any = None) -> None:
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
            jurisdictions=tuple(str(x) for x in data.get("jurisdictions") or ()),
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
                transition_id=v.get("transition_id"),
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

    def work(self, statute_id: str, jurisdiction: str) -> WorkSummary | None:
        try:
            payload = self._get(f"/v1/works/{_path_statute_id(statute_id)}", params={"jurisdiction": jurisdiction})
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

    def regimes(self) -> dict[str, Any]:
        return self._get("/v1/regimes")["data"]

    def regime(self, regime_id: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}")["data"]

    def regime_transitions(self, regime_id: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}/transitions")["data"]

    def regime_effects(self, regime_id: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}/effects")["data"]

    def regime_correspondence(
        self, regime_id: str, *, boundary_id: str | None = None, limit: int = 100
    ) -> dict[str, Any]:
        params: dict[str, str] = {"limit": str(limit)}
        if boundary_id:
            params["boundary_id"] = boundary_id
        return self._get(f"/v1/regimes/{regime_id}/correspondence", params=params)["data"]

    def regime_at_date(self, regime_id: str, as_of: str) -> dict[str, Any]:
        return self._get(f"/v1/regimes/{regime_id}/at-date", params={"as_of": as_of})["data"]

    def regime_component_lineage(
        self,
        regime_id: str,
        *,
        work_id: str | None = None,
        address: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if work_id is not None:
            params["work_id"] = work_id
        if address is not None:
            params["address"] = address
        return self._get(f"/v1/regimes/{regime_id}/component-lineage", params=params)["data"]

    # -- jurisdiction-neutral multilingual document surface ------------------

    def document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"jurisdiction": jurisdiction, "language": language}
        if as_of:
            params["as_of"] = as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
        )["data"]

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
    ) -> dict[str, Any]:
        params: dict[str, str] = {
            "jurisdiction": jurisdiction,
            "language": language,
            "address": address,
        }
        if as_of:
            params["as_of"] = as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
        )["data"]

    def flat_document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"jurisdiction": jurisdiction, "language": language, "format": "flat"}
        if as_of:
            params["as_of"] = as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
        )["data"]

    def provision_history(
        self, work_id: str, *, jurisdiction: str, language: str, address: str
    ) -> dict[str, Any]:
        return self._post(
            f"/v1/works/{_path_statute_id(work_id)}/provisions/history",
            {"jurisdiction": jurisdiction, "language": language, "address": address},
        )["data"]

    def akn_document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
        diagnostic_mode: AknDiagnosticMode | None = None,
        format: Literal["akn", "source"] = "akn",
    ) -> AknProjectionResult:
        """Fetch the negotiated AKN source/PIT representation."""
        if diagnostic_mode not in {None, "all"}:
            raise ValueError(f"unsupported AKN diagnostic mode: {diagnostic_mode!r}")
        if format not in {"akn", "source"}:
            raise ValueError(f"unsupported AKN format: {format!r}")
        params: dict[str, str] = {
            "jurisdiction": jurisdiction,
            "language": language,
            "format": format,
        }
        if as_of:
            params["as_of"] = as_of
            params["projection"] = "pit"
        if query_type != "governing":
            params["query_type"] = query_type
        if territory:
            params["territory"] = territory
        if diagnostic_mode == "all":
            params["diagnostics"] = "all"
        response = self._http.get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params=params,
            headers={
                "Accept": (
                    "application/vnd.lawvm.source+xml"
                    if format == "source"
                    else "application/akn+xml"
                )
            },
        )
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            code = str(payload.get("code") or "LAWVM_ERROR") if isinstance(payload, dict) else "LAWVM_ERROR"
            detail = str(payload.get("detail") or "") if isinstance(payload, dict) else response.text[:400]
            raise RemoteServiceError(response.status_code, code, detail)
        content = bytes(response.content)
        etag = response.headers.get("etag", "").strip('"')
        digest = etag if len(etag) == 64 else hashlib.sha256(content).hexdigest()
        status_header = response.headers.get("x-lawvm-projection-status", "qualified")
        status = "complete" if status_header == "complete" else "qualified"
        from lxml.etree import XMLSyntaxError

        try:
            root = parse_corpus_xml(content)
        except XMLSyntaxError as exc:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_AKN", "response was not valid XML") from exc
        projection = root.find(f".//{{{LAWVM_AKN_NS}}}projection")
        if projection is None:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_AKN", "response lacked LawVM projection metadata")
        projection_kind = projection.get("kind")
        kind = "pit" if projection_kind == "pit" else "source"
        statute_id_node = projection.find(f"{{{LAWVM_AKN_NS}}}statuteId")
        language_node = projection.find(f"{{{LAWVM_AKN_NS}}}language")
        as_of_node = projection.find(f"{{{LAWVM_AKN_NS}}}asOf")
        diagnostics = tuple(
            AknProjectionDiagnostic(
                code=str(node.get("code") or "AKN.UNKNOWN_DIAGNOSTIC"),
                path=str(node.get("path") or ""),
                detail=node.text or "",
                blocking=node.get("blocking") == "true",
            )
            for node in projection.findall(f"{{{LAWVM_AKN_NS}}}diagnostic")
        )
        projection_diagnostic_mode = projection.get("diagnostics")
        returned_diagnostic_mode: AknDiagnosticMode | None = (
            "all" if projection_diagnostic_mode == "all" or response.headers.get("x-lawvm-projection-diagnostics-mode") == "all" else None
        )
        body = root.find(f".//{{{AKN_NS}}}body")
        node_count = max(0, sum(1 for _node in body.iter()) - 1) if body is not None else 0
        returned_query_type = projection.get("queryType", "governing")
        if returned_query_type not in {"governing", "in_force"}:
            raise RemoteServiceError(response.status_code, "LAWVM_BAD_AKN", "response had an invalid PIT query type")
        returned_territory = projection.get("territory")
        return AknProjectionResult(
            xml=content,
            profile=response.headers.get(
                "x-lawvm-projection-profile",
                AKN_SOURCE_PROFILE if format == "source" else AKN_CANONICAL_PROFILE,
            ),
            profile_uri=response.headers.get("link", "").split(";", 1)[0].strip("<>")
            or (AKN_SOURCE_PROFILE_URI if format == "source" else AKN_CANONICAL_PROFILE_URI),
            kind=kind,
            statute_id=statute_id_node.text if statute_id_node is not None and statute_id_node.text else work_id,
            language=language_node.text if language_node is not None and language_node.text else language,
            as_of=as_of_node.text if as_of_node is not None and as_of_node.text else as_of,
            status=status,
            diagnostics=diagnostics,
            node_count=node_count,
            content_sha256=digest,
            diagnostic_mode=returned_diagnostic_mode,
            query_type=cast(Literal["governing", "in_force"], returned_query_type),
            territory=returned_territory,
        )

    def source_akn(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        diagnostic_mode: AknDiagnosticMode | None = None,
    ) -> AknProjectionResult:
        """Fetch the repaired source-document AKN projection."""

        return self.akn_document(
            work_id,
            jurisdiction=jurisdiction,
            language=language,
            diagnostic_mode=diagnostic_mode,
            format="source",
        )

    def source_xml(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
    ) -> bytes:
        """Fetch repaired ``lawvm.source`` projection bytes."""

        response = self._http.get(
            f"/v1/works/{_path_statute_id(work_id)}/document",
            params={
                "jurisdiction": jurisdiction,
                "language": language,
                "format": "source",
            },
            headers={"Accept": "application/vnd.lawvm.source+xml"},
        )
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            code = str(payload.get("code") or "LAWVM_ERROR") if isinstance(payload, dict) else "LAWVM_ERROR"
            detail = str(payload.get("detail") or "") if isinstance(payload, dict) else response.text[:400]
            raise RemoteServiceError(response.status_code, code, detail)
        return bytes(response.content)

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
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"jurisdiction": jurisdiction, "language": language, "address": address}
        if as_of:
            body["as_of"] = as_of
        if query_type != "governing":
            body["query_type"] = query_type
        if territory:
            body["territory"] = territory
        return self._post(
            f"/v1/works/{_path_statute_id(work_id)}/provisions/text",
            body,
        )["data"]

    def work_versions(self, work_id: str, *, jurisdiction: str) -> dict[str, Any]:
        return self._get(
            f"/v1/works/{_path_statute_id(work_id)}/versions",
            params={"jurisdiction": jurisdiction},
        )["data"]
