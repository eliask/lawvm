"""LawVM Semantic API — service protocol and local implementation (layer B).

``LawVMService`` is the stable Python service protocol; ``LocalService`` is the
first implementation over real, precomputed seams:

- ``state`` → the ``lawvm.provision_state.v1`` seam (hash-pinned consumer
  contract) via a bounded, thread-safe ``ProvisionStateRuntime`` LRU.
- ``timeline`` / ``change_dates`` / ``work`` → a read-only reader over
  ``transition-graph.v1`` SQLite exports (the same artifacts the viewer reads).
- ``resolve`` → deterministic statute-id canonicalization and provision-address
  validation; no silent best-guess resolution.
- ``release`` → an honest (non-immutable) dev identity until a real release
  registry exists.

No framework imports; zero extra deps beyond the base package. The HTTP
adapter (``app.py``) and the remote client (``sdk.py``) both sit on this
protocol, so the same semantics run locally and over HTTP (parity test).
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from lawvm.api import domain
from lawvm.api.domain import (
    BatchItem,
    BatchResult,
    BatchResultItem,
    CapabilitiesResult,
    QueryValidationError,
    Readiness,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    ResolvedRef,
    StateQuery,
    StateResult,
    TimelineQuery,
    TimelineResult,
    TimelineVersion,
    WorkSummary,
    canonical_json,
    to_jsonable,
)


class WorkNotFoundError(LookupError):
    """The referenced work cannot be served by this service. Maps to HTTP 404."""

    def __init__(self, statute_id: str, reason: str) -> None:
        self.statute_id = statute_id
        self.reason = reason
        super().__init__(f"work {statute_id!r} not served: {reason}")


@runtime_checkable
class LawVMService(Protocol):
    """Stable Python service protocol for the LawVM Semantic API.

    Implementations: :class:`LocalService` (in-process over projections) and
    :class:`~lawvm.api.sdk.RemoteService` (over HTTP). Both must return the
    same wire data for the same query (parity contract).
    """

    def healthz(self) -> Readiness: ...
    def readyz(self) -> Readiness: ...
    def capabilities(self) -> CapabilitiesResult: ...
    def current_release(self) -> ReleaseIdentity: ...
    def resolve(self, query: ResolveQuery) -> ResolveResult: ...
    def state(self, query: StateQuery) -> StateResult: ...
    def timeline(self, query: TimelineQuery) -> TimelineResult: ...
    def work(self, statute_id: str, jurisdiction: str = "fi") -> WorkSummary | None: ...
    def batch(self, items: tuple[BatchItem, ...]) -> BatchResult: ...


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------


def default_release() -> ReleaseIdentity:
    from importlib.metadata import PackageNotFoundError, version

    try:
        ver = version("lawvm")
    except PackageNotFoundError:
        ver = "unknown"
    return ReleaseIdentity(
        release_id="dev",
        engine="lawvm",
        engine_version=ver,
        data_snapshot="unset",
        immutable=False,
        note="dev identity; immutable release registry not yet built",
    )


def _fi_current_urls(canonical_id: str, engine_id: str) -> tuple[str, str]:
    from lawvm.finland.transition_graph_profile import fi_amendment_url, fi_current_statute_url

    return fi_current_statute_url(canonical_id, engine_id), fi_amendment_url(canonical_id, engine_id)


# ---------------------------------------------------------------------------
# Bounded runtime LRU (AGENTS.md §2.7 memory discipline)
# ---------------------------------------------------------------------------


class _RuntimeCache:
    """Thread-safe bounded LRU of provision-state runtimes per engine statute id."""

    def __init__(self, maxsize: int) -> None:
        import threading

        self._maxsize = max(1, maxsize)
        self._lock = threading.Lock()
        self._items: OrderedDict[str, Any] = OrderedDict()

    def get(self, key: str) -> Any:
        with self._lock:
            if key not in self._items:
                return None
            self._items.move_to_end(key)
            return self._items[key]

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
            self._items[key] = value
            while len(self._items) > self._maxsize:
                self._items.popitem(last=False)


# ---------------------------------------------------------------------------
# Read-only transition-graph.v1 SQLite reader
# ---------------------------------------------------------------------------


def _json_meta(raw: Any) -> Any:
    if raw is None:
        return None
    import json

    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return raw


class _TransitionGraphReader:
    """Read-only accessor for ``transition-graph.v1`` SQLite exports."""

    def __init__(self, directory: Path) -> None:
        import sqlite3

        self._sqlite3 = sqlite3
        self._directory = directory

    def _db_path(self, statute_id: str) -> Path | None:
        canonical = domain_statute_canonical(statute_id)
        num, _, year = canonical.partition("/")
        if not num or not year:
            return None
        for name in (f"{num}-{year}.db", f"{year}-{num}.db"):
            p = self._directory / name
            if p.is_file():
                return p
        return None

    def _connect(self, statute_id: str) -> Any:
        path = self._db_path(statute_id)
        if path is None:
            raise WorkNotFoundError(statute_id, "no transition-graph export in " + str(self._directory))
        conn = self._sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        conn.row_factory = self._sqlite3.Row
        return conn

    def work_summary(self, statute_id: str) -> WorkSummary:
        canonical = domain_statute_canonical(statute_id)
        engine = domain_statute_engine(statute_id)
        conn = self._connect(statute_id)
        try:
            meta: dict[str, Any] = {}
            for row in conn.execute("SELECT key, value FROM meta"):
                meta[row["key"]] = row["value"]
            title = _json_meta(meta.get("title")) or canonical
            change_dates = _json_meta(meta.get("change_dates")) or ()
            if isinstance(change_dates, str):
                change_dates = (change_dates,)
            current_url, amendment_url = _fi_current_urls(canonical, engine)
            return WorkSummary(
                statute_id=canonical,
                engine_id=engine,
                title=str(title),
                jurisdiction=str(meta.get("jurisdiction") or "fi"),
                change_dates=tuple(str(d) for d in change_dates),
                current_url=current_url,
                amendment_url=amendment_url,
            )
        finally:
            conn.close()

    def provision_timeline(self, statute_id: str, address: str) -> TimelineResult:
        conn = self._connect(statute_id)
        try:
            rows = conn.execute(
                "SELECT date, content_hash, transition_id FROM active_at "
                "WHERE address = ? ORDER BY date ASC",
                (address,),
            ).fetchall()
            versions: list[TimelineVersion] = []
            group: list[tuple[str, str | None, str | None]] = []
            last_hash: str | None = None
            for row in rows:
                date = row["date"]
                ch = row["content_hash"]
                if ch != last_hash:
                    if group:
                        versions.append(self._make_version(conn, group, expires=date))
                    group = [(date, ch, row["transition_id"])]
                    last_hash = ch
                else:
                    group.append((date, ch, row["transition_id"]))
            if group:
                versions.append(self._make_version(conn, group, expires=None))
            change_dates = self._change_dates(conn, statute_id)
            return TimelineResult(
                statute_id=domain_statute_canonical(statute_id),
                provision=address,
                change_dates=change_dates,
                versions=tuple(versions),
                derived=True,
            )
        finally:
            conn.close()

    def _change_dates(self, conn: Any, statute_id: str) -> tuple[str, ...]:
        row = conn.execute("SELECT value FROM meta WHERE key = 'change_dates'").fetchone()
        if row is None:
            return ()
        value = _json_meta(row["value"])
        if isinstance(value, str):
            return (value,)
        return tuple(str(d) for d in value) if isinstance(value, (list, tuple)) else ()

    def _make_version(
        self, conn: Any, group: list[tuple[str, str | None, str | None]], *, expires: str | None
    ) -> TimelineVersion:
        effective = group[0][0]
        content_hash = group[0][1]
        transition_id = next((t for (_, _, t) in group if t), None)
        action = source_id = source_ref = None
        if transition_id:
            row = conn.execute(
                "SELECT action, source_id, source_ref FROM transitions WHERE transition_id = ?",
                (transition_id,),
            ).fetchone()
            if row is not None:
                action = row["action"]
                source_id = row["source_id"]
                source_ref = row["source_ref"]
        return TimelineVersion(
            effective=effective,
            expires=expires,
            content_hash=content_hash,
            content_state="tombstone" if content_hash is None else "live",
            action=action,
            source_id=source_id,
            source_ref=source_ref,
        )


# ---------------------------------------------------------------------------
# Statute-id / reference helpers (fi)
# ---------------------------------------------------------------------------


def domain_statute_canonical(statute_id: str) -> str:
    from lawvm.finland.statute_id import canonical_statute_id

    return canonical_statute_id(statute_id)


def domain_statute_engine(statute_id: str) -> str:
    from lawvm.finland.statute_id import engine_statute_id

    return engine_statute_id(statute_id)


def statute_id_from_path(raw: str) -> str:
    """Normalize a URL-path statute reference to the ``num/year`` form.

    Path segments cannot carry a ``/`` (Starlette leaves ``%2F`` unmatched), so
    GET convenience routes use the dash form ``1093-1996``; this maps it back to
    ``1093/1996`` and passes the slash form through untouched.
    """
    if "/" not in raw and "-" in raw:
        parts = raw.split("-")
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            return f"{parts[0]}/{parts[1]}"
    return raw


_HE_REFERENCE_RE: Any = None


def _he_reference_re():
    global _HE_REFERENCE_RE
    if _HE_REFERENCE_RE is None:
        from lawvm.core.regex_safety import compile_classifier_regex

        _HE_REFERENCE_RE = compile_classifier_regex(
            r"\bHE\s+\d{1,4}/\s*\d{4}(?:\svp)?\b",
            classifier_id="lawvm.api.resolve.he_reference",
        )
    return _HE_REFERENCE_RE


# ---------------------------------------------------------------------------
# LocalService
# ---------------------------------------------------------------------------

StateResolver = Callable[[str, str, str, str, str, str | None], Mapping[str, object]]
CorpusPresentCheck = Callable[[str], bool]


@dataclass(frozen=True, slots=True)
class LocalServiceConfig:
    transition_dir: Path | None = None
    runtime_cache_size: int = 8
    release: ReleaseIdentity | None = None


class LocalService:
    """In-process implementation over the real seams."""

    def __init__(
        self,
        config: LocalServiceConfig | None = None,
        *,
        state_resolver: StateResolver | None = None,
        corpus_present: CorpusPresentCheck | None = None,
    ) -> None:
        self._config = config or LocalServiceConfig()
        self._release = self._config.release or default_release()
        self._runtime_cache = _RuntimeCache(self._config.runtime_cache_size)
        self._reader = (
            _TransitionGraphReader(self._config.transition_dir) if self._config.transition_dir is not None else None
        )
        self._state_resolver = state_resolver or self._default_state_resolver
        self._corpus_present = corpus_present or self._default_corpus_present
        self._known_missing: set[str] = set()

    def healthz(self) -> Readiness:
        return Readiness(ok=True, checks=(("process", "ok"),))

    def readyz(self) -> Readiness:
        checks: list[tuple[str, str]] = [("release", "ok" if self._release else "missing")]
        checks.append(("transition_dir", "configured" if self._reader is not None else "not_configured"))
        checks.append(("state_runtime", "available"))
        return Readiness(ok=True, checks=tuple(checks))

    def capabilities(self) -> CapabilitiesResult:
        return CapabilitiesResult(
            api_version="v1",
            jurisdiction="fi",
            languages=("fi",),
            selection_profiles=("lawvm.selection.governing_text.v1", "lawvm.selection.in_force_text.v1"),
            operations=(
                ("resolve", domain.MATURITY_STABLE),
                ("state", domain.MATURITY_STABLE),
                ("timeline", domain.MATURITY_PREVIEW),
                ("change_dates", domain.MATURITY_PREVIEW),
                ("work", domain.MATURITY_PREVIEW),
                ("batch", domain.MATURITY_PREVIEW),
                ("release", domain.MATURITY_PREVIEW),
            ),
        )

    def current_release(self) -> ReleaseIdentity:
        return self._release

    def resolve(self, query: ResolveQuery) -> ResolveResult:
        reference = query.reference.strip()
        outcome = self._resolve_reference(reference, jurisdiction=query.jurisdiction, work=query.work)
        return ResolveResult(reference=reference, jurisdiction=query.jurisdiction, outcome=outcome)

    def state(self, query: StateQuery) -> StateResult:
        engine_id = domain_statute_engine(query.statute_id)
        if not self._corpus_has(engine_id):
            raise WorkNotFoundError(engine_id, "source/oracle not present in the local corpus")
        payload = self._state_resolver(
            engine_id,
            query.provision,
            query.as_of,
            query.jurisdiction,
            query.query_type,
            query.territory,
        )
        return StateResult(query=query, release=self._release, payload=dict(payload))

    def timeline(self, query: TimelineQuery) -> TimelineResult:
        if self._reader is None:
            raise WorkNotFoundError(query.statute_id, "transition_dir not configured")
        return self._reader.provision_timeline(query.statute_id, query.provision)

    def work(self, statute_id: str, jurisdiction: str = "fi") -> WorkSummary | None:
        if self._reader is None:
            return None
        try:
            return self._reader.work_summary(statute_id)
        except WorkNotFoundError:
            return None

    def batch(self, items: tuple[BatchItem, ...]) -> BatchResult:
        result_items: list[BatchResultItem] = []
        for item in items:
            try:
                if item.op == "resolve":
                    assert isinstance(item.query, ResolveQuery)
                    data = to_jsonable(self.resolve(item.query))
                elif item.op == "state":
                    assert isinstance(item.query, StateQuery)
                    result = self.state(item.query)
                    data = to_jsonable(dict(result.payload))
                elif item.op == "timeline":
                    assert isinstance(item.query, TimelineQuery)
                    data = to_jsonable(self.timeline(item.query))
                else:
                    raise QueryValidationError(f"batch: unknown op {item.op!r}")
            except (WorkNotFoundError, QueryValidationError) as exc:
                result_items.append(BatchResultItem(key=item.key, op=item.op, ok=False, error=str(exc)))
            else:
                result_items.append(BatchResultItem(key=item.key, op=item.op, ok=True, data=data))
        return BatchResult(release=self._release, items=tuple(result_items))

    def _corpus_has(self, engine_id: str) -> bool:
        if engine_id in self._known_missing:
            return False
        if self._corpus_present(engine_id):
            return True
        self._known_missing.add(engine_id)
        return False

    def _default_corpus_present(self, engine_id: str) -> bool:
        try:
            from lawvm.finland.corpus import _get_corpus_store

            store = _get_corpus_store()
            return store.read_source(engine_id) is not None or store.read_oracle(engine_id) is not None
        except Exception:
            # Corpus read failure == source unavailable; the state query will
            # emit a typed failure from the seam or stay unsupported.
            return False

    def _default_state_resolver(
        self,
        engine_id: str,
        provision: str,
        as_of: str,
        jurisdiction: str,
        query_type: str,
        territory: str | None,
    ) -> Mapping[str, object]:
        runtime = self._runtime_cache.get(engine_id)
        if runtime is None:
            from lawvm.provision_state import compile_provision_state_runtime

            runtime = compile_provision_state_runtime(statute_id=engine_id)
            self._runtime_cache.put(engine_id, runtime)
        return runtime.resolve(
            provision=provision,
            as_of=as_of,
            jurisdiction=jurisdiction,
            query_type=query_type,
            territory=territory,
        )

    def _resolve_reference(self, reference: str, *, jurisdiction: str, work: str | None) -> ResolvedRef:
        from lawvm.finland.statute_id import split_year_num

        if reference.startswith(("section:", "chapter:", "item:", "paragraph:")) or "§" in reference:
            if work is None:
                return ResolvedRef(
                    kind="provision",
                    status=domain.RESOLVE_UNRESOLVED,
                    address=reference,
                    display=reference,
                    note="provision reference requires a work context (query.work)",
                )
            diagnostic = self._provision_selector_diagnostic(jurisdiction, reference)
            if diagnostic is not None:
                message = str(diagnostic.get("message") or str(diagnostic))
                return ResolvedRef(
                    kind="provision",
                    status=domain.RESOLVE_INVALID,
                    address=reference,
                    display=reference,
                    note=message,
                )
            return ResolvedRef(
                kind="provision",
                status=domain.RESOLVE_RESOLVED,
                canonical_id=domain_statute_canonical(work),
                engine_id=domain_statute_engine(work),
                address=reference,
                display=f"{domain_statute_canonical(work)} {reference}",
            )

        if split_year_num(reference) is not None:
            return ResolvedRef(
                kind="work",
                status=domain.RESOLVE_RESOLVED,
                canonical_id=domain_statute_canonical(reference),
                engine_id=domain_statute_engine(reference),
                display=domain_statute_canonical(reference),
            )

        if _he_reference_re().search(reference):
            return ResolvedRef(
                kind="government_proposal",
                status=domain.RESOLVE_UNRESOLVED,
                display=reference,
                note="HE document registry deferred (slice 1); reference recognized by pattern only",
            )

        return ResolvedRef(
            kind="other",
            status=domain.RESOLVE_INVALID,
            display=reference,
            note="unrecognized reference",
        )

    def _provision_selector_diagnostic(self, jurisdiction: str, provision: str) -> Mapping[str, object] | None:
        from lawvm.tools.provision_state import provision_selector_diagnostic

        return provision_selector_diagnostic(jurisdiction=jurisdiction, provision=provision)


# ---------------------------------------------------------------------------
# Shared wire helpers (used by the HTTP adapter)
# ---------------------------------------------------------------------------


def envelope_data(release: ReleaseIdentity, schema: str, data: Any) -> dict[str, Any]:
    """Build the canonical response envelope body (pre-ETag)."""
    from lawvm.api.domain import iso_utc_now

    return {
        "schema": schema,
        "release": to_jsonable(release),
        "generated_at": iso_utc_now(),
        "data": to_jsonable(data),
    }


def envelope_etag(body: dict[str, Any]) -> str:
    return '"' + domain.sha256_hex(canonical_json(body)) + '"'
