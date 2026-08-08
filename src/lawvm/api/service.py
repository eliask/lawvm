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

import hashlib
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast, runtime_checkable

from lawvm.api import domain
from lawvm.api.domain import (
    BatchItem,
    BatchResult,
    BatchResultItem,
    CapabilitiesResult,
    ChangeAtom,
    CompareQuery,
    CompareResult,
    Document,
    DocumentsResult,
    Effect,
    EffectSetQuery,
    EffectSetResult,
    EffectSetResultItem,
    EffectsResult,
    Event,
    EventsQuery,
    EventsResult,
    ExportArtifact,
    ExportsResult,
    ProvisionLinksResult,
    QueryValidationError,
    Readiness,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    ResolvedRef,
    SearchHit,
    SearchQuery,
    SearchResult,
    StateQuery,
    StateResult,
    StateSelector,
    StructureNode,
    StructureQuery,
    StructureResult,
    TimelineQuery,
    TimelineResult,
    TimelineVersion,
    UpcomingEffectsResult,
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


class TransitionGraphCatalogError(RuntimeError):
    """A configured transition artifact cannot be catalogued safely."""


MAX_BATCH_ITEMS = 100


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
    def structure(self, query: StructureQuery) -> StructureResult: ...
    def compare(self, query: CompareQuery) -> CompareResult: ...
    def documents(self, reference: str | None = None) -> DocumentsResult: ...
    def document_effects(self, document_id: str) -> EffectsResult | None: ...
    def document_provision_links(self, document_id: str) -> ProvisionLinksResult | None: ...
    def effect_set(self, query: EffectSetQuery) -> EffectSetResult: ...
    def search(self, query: SearchQuery) -> SearchResult: ...
    def events(self, query: EventsQuery) -> EventsResult: ...
    def upcoming_effects(self, as_of: str, *, jurisdiction: str = "fi") -> UpcomingEffectsResult: ...
    def exports(self) -> ExportsResult: ...
    def export_file(self, export_id: str) -> Path: ...
    def stats(self) -> dict[str, object]: ...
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


@dataclass(slots=True)
class _CompileFlight:
    lock: threading.Lock
    users: int = 0


class _RuntimeCache:
    """Thread-safe bounded LRU of provision-state runtimes per engine statute id.

    Single-flight discipline (CONSULT_QUERIES.md Q11): each key has a lock so
    concurrent cold misses compile exactly once; the first waiter publishes the
    runtime atomically and the rest reuse it. A flight is retired after its last
    holder/waiter, so arbitrary past statute ids do not accumulate lock objects.
    """

    def __init__(self, maxsize: int) -> None:
        self._maxsize = max(1, maxsize)
        self._lock = threading.Lock()
        self._flights_guard = threading.Lock()
        self._items: OrderedDict[str, Any] = OrderedDict()
        self._flights: dict[str, _CompileFlight] = {}
        self.stats = {"hits": 0, "misses": 0, "compiles": 0}

    def get(self, key: str) -> Any:
        with self._lock:
            if key not in self._items:
                self.stats["misses"] += 1
                return None
            self.stats["hits"] += 1
            self._items.move_to_end(key)
            return self._items[key]

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
            self._items[key] = value
            while len(self._items) > self._maxsize:
                self._items.popitem(last=False)

    @contextmanager
    def compile_flight(self, key: str) -> Iterator[None]:
        """Serialize one key's compile and retire its lock after the last waiter."""
        with self._flights_guard:
            flight = self._flights.get(key)
            if flight is None:
                flight = _CompileFlight(lock=threading.Lock())
                self._flights[key] = flight
            flight.users += 1

        flight.lock.acquire()
        try:
            yield
        finally:
            flight.lock.release()
            with self._flights_guard:
                flight.users -= 1
                if flight.users == 0 and self._flights.get(key) is flight:
                    del self._flights[key]

    def note_compile(self) -> None:
        with self._lock:
            self.stats["compiles"] += 1

    def stats_snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self.stats)

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._items)

    @property
    def capacity(self) -> int:
        return self._maxsize


# ---------------------------------------------------------------------------
# Read-only transition-graph.v1 SQLite reader
# ---------------------------------------------------------------------------


def _json_meta(raw: Any) -> Any:
    if raw is None:
        return None
    import json

    try:
        return json.loads(raw)
    except ValueError, TypeError:
        return raw


@dataclass(frozen=True, slots=True)
class _TransitionGraphArtifact:
    statute_id: str
    engine_id: str
    jurisdiction: str
    title: str
    schema: str
    export_id: str
    path: Path


def _transition_export_id(statute_id: str) -> str:
    """Return a URL-safe artifact id without treating it as a file locator."""
    parts = statute_id.split("/")
    if len(parts) == 2 and all(part.isdigit() for part in parts):
        return f"tg-{parts[0]}-{parts[1]}"

    import base64

    encoded = base64.urlsafe_b64encode(statute_id.encode("utf-8")).decode("ascii").rstrip("=")
    return f"tg-id-{encoded}"


class _TransitionGraphReader:
    """Read-only accessor for ``transition-graph.v1`` SQLite exports."""

    def __init__(self, directory: Path) -> None:
        import sqlite3

        self._sqlite3 = sqlite3
        try:
            self._directory = directory.resolve(strict=True)
        except OSError as exc:
            raise TransitionGraphCatalogError(f"transition artifact directory is unavailable: {directory}") from exc
        if not self._directory.is_dir():
            raise TransitionGraphCatalogError(f"transition artifact path is not a directory: {directory}")
        # Q8: size/digest computed once per (path, mtime), never read_bytes()
        # on every catalog request. Bounded: cleared when it grows too large.
        self._export_meta_cache: dict[str, tuple[int, int, str]] = {}
        artifacts = self._load_catalog()
        self._artifacts = tuple(sorted(artifacts, key=lambda artifact: artifact.statute_id))
        self._artifact_paths = frozenset(artifact.path for artifact in artifacts)
        self._artifacts_by_id = {artifact.statute_id: artifact for artifact in artifacts}
        self._artifacts_by_export_id = {artifact.export_id: artifact for artifact in artifacts}

    def _load_catalog(self) -> list[_TransitionGraphArtifact]:
        try:
            candidates = sorted(
                (entry for entry in self._directory.iterdir() if entry.suffix == ".db"),
                key=lambda entry: entry.name,
            )
        except OSError as exc:
            raise TransitionGraphCatalogError(
                f"cannot enumerate transition artifact directory: {self._directory}"
            ) from exc

        artifacts: list[_TransitionGraphArtifact] = []
        statute_owners: dict[str, str] = {}
        export_owners: dict[str, str] = {}
        for candidate in candidates:
            try:
                path = candidate.resolve(strict=True)
            except OSError as exc:
                raise TransitionGraphCatalogError(f"transition artifact cannot be resolved: {candidate.name}") from exc
            try:
                path.relative_to(self._directory)
            except ValueError as exc:
                raise TransitionGraphCatalogError(
                    f"transition artifact escapes configured directory: {candidate.name}"
                ) from exc
            if not path.is_file():
                raise TransitionGraphCatalogError(f"transition artifact is not a regular file: {candidate.name}")

            try:
                conn = self._open_uncatalogued(path)
            except self._sqlite3.DatabaseError as exc:
                raise TransitionGraphCatalogError(
                    f"transition artifact is not a readable SQLite database: {candidate.name}"
                ) from exc
            try:
                meta = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}
            except self._sqlite3.DatabaseError as exc:
                raise TransitionGraphCatalogError(
                    f"transition artifact has no readable meta table: {candidate.name}"
                ) from exc
            finally:
                conn.close()

            schema = self._required_meta_text(meta, "schema_version", candidate.name)
            if schema != "transition-graph.v1":
                raise TransitionGraphCatalogError(
                    f"transition artifact has unsupported schema {schema!r}: {candidate.name}"
                )
            statute_id = self._required_meta_text(meta, "statute_id", candidate.name)
            jurisdiction = self._required_meta_text(meta, "jurisdiction", candidate.name)
            title_value = _json_meta(meta.get("title"))
            title = title_value.strip() if isinstance(title_value, str) and title_value.strip() else statute_id
            engine_id = domain_statute_engine(statute_id) if jurisdiction == "fi" else statute_id
            export_id = _transition_export_id(statute_id)

            prior = statute_owners.get(statute_id)
            if prior is not None:
                raise TransitionGraphCatalogError(
                    f"duplicate statute_id {statute_id!r} in {prior} and {candidate.name}"
                )
            prior_export = export_owners.get(export_id)
            if prior_export is not None:
                raise TransitionGraphCatalogError(
                    f"duplicate export id {export_id!r} in {prior_export} and {candidate.name}"
                )
            statute_owners[statute_id] = candidate.name
            export_owners[export_id] = candidate.name
            artifacts.append(
                _TransitionGraphArtifact(
                    statute_id=statute_id,
                    engine_id=engine_id,
                    jurisdiction=jurisdiction,
                    title=title,
                    schema=schema,
                    export_id=export_id,
                    path=path,
                )
            )
        return artifacts

    @staticmethod
    def _required_meta_text(meta: Mapping[str, Any], key: str, filename: str) -> str:
        value = _json_meta(meta.get(key))
        if not isinstance(value, str) or not value.strip():
            raise TransitionGraphCatalogError(f"transition artifact has missing/invalid {key!r} metadata: {filename}")
        return value.strip()

    def _artifact(self, statute_id: str) -> _TransitionGraphArtifact | None:
        exact = self._artifacts_by_id.get(statute_id)
        if exact is not None:
            return exact
        canonical = domain_statute_canonical(statute_id)
        candidate = self._artifacts_by_id.get(canonical)
        if candidate is not None and candidate.jurisdiction == "fi":
            return candidate
        return None

    def _require_artifact(self, statute_id: str) -> _TransitionGraphArtifact:
        artifact = self._artifact(statute_id)
        if artifact is None:
            raise WorkNotFoundError(statute_id, "no catalogued transition-graph export for this id")
        return artifact

    def _connect(self, statute_id: str) -> Any:
        artifact = self._require_artifact(statute_id)
        return self._open(artifact.path)

    def _open_uncatalogued(self, path: Path) -> Any:
        conn = self._sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        conn.row_factory = self._sqlite3.Row
        return conn

    def _open(self, path: Path) -> Any:
        if path not in self._artifact_paths:
            raise TransitionGraphCatalogError("attempted to open an uncatalogued transition artifact")
        return self._open_uncatalogued(path)

    def work_summary(self, statute_id: str) -> WorkSummary:
        artifact = self._require_artifact(statute_id)
        conn = self._open(artifact.path)
        try:
            meta: dict[str, Any] = {}
            for row in conn.execute("SELECT key, value FROM meta"):
                meta[row["key"]] = row["value"]
            change_dates = _json_meta(meta.get("change_dates")) or ()
            if isinstance(change_dates, str):
                change_dates = (change_dates,)
            current_url, amendment_url = (
                _fi_current_urls(artifact.statute_id, artifact.engine_id) if artifact.jurisdiction == "fi" else ("", "")
            )
            return WorkSummary(
                statute_id=artifact.statute_id,
                engine_id=artifact.engine_id,
                title=artifact.title,
                jurisdiction=artifact.jurisdiction,
                change_dates=tuple(str(d) for d in change_dates),
                current_url=current_url,
                amendment_url=amendment_url,
            )
        finally:
            conn.close()

    def provision_timeline(self, statute_id: str, address: str) -> TimelineResult:
        artifact = self._require_artifact(statute_id)
        conn = self._open(artifact.path)
        try:
            rows = conn.execute(
                "SELECT date, content_hash, transition_id FROM active_at WHERE address = ? ORDER BY date ASC",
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
            change_dates = self._change_dates(conn)
            return TimelineResult(
                statute_id=artifact.statute_id,
                provision=address,
                change_dates=change_dates,
                versions=tuple(versions),
                derived=True,
            )
        finally:
            conn.close()

    def _change_dates(self, conn: Any) -> tuple[str, ...]:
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

    # -- slice 2/3: cross-work derived projections --------------------------

    def _served(self, *, jurisdiction: str = "fi") -> tuple[_TransitionGraphArtifact, ...]:
        """Return catalogued artifacts matching the requested jurisdiction."""
        return tuple(
            artifact for artifact in self._artifacts if not jurisdiction or artifact.jurisdiction == jurisdiction
        )

    def structure(self, statute_id: str, as_of: str) -> StructureResult:
        artifact = self._require_artifact(statute_id)
        conn = self._open(artifact.path)
        try:
            rows = conn.execute(
                "SELECT address, kind, label, num, heading FROM display_nodes WHERE date = ? ORDER BY address",
                (as_of,),
            ).fetchall()
            nodes = tuple(
                StructureNode(
                    address=row["address"],
                    kind=row["kind"],
                    label=row["label"] or "",
                    num=row["num"] or "",
                    heading=row["heading"] or "",
                )
                for row in rows
            )
            return StructureResult(statute_id=artifact.statute_id, as_of=as_of, nodes=nodes)
        finally:
            conn.close()

    def change_atoms_between(
        self, statute_id: str, address: str, from_date: str, to_date: str
    ) -> tuple[ChangeAtom, ...]:
        conn = self._connect(statute_id)
        try:
            rows = conn.execute(
                "SELECT transition_id, effective_date, action, target_address, pre_hash, post_hash, "
                "source_id, source_ref FROM transitions "
                "WHERE (target_address = ? OR target_address LIKE ?) AND effective_date > ? AND effective_date <= ? "
                "ORDER BY effective_date",
                (address, address + "/%", from_date, to_date),
            ).fetchall()
            return tuple(
                ChangeAtom(
                    effective_date=row["effective_date"],
                    action=row["action"],
                    target_address=row["target_address"],
                    transition_id=row["transition_id"],
                    source_id=row["source_id"],
                    source_ref=row["source_ref"],
                    pre_hash=row["pre_hash"],
                    post_hash=row["post_hash"],
                )
                for row in rows
            )
        finally:
            conn.close()

    def document_effects(self, document_id: str) -> EffectsResult | None:
        canonical = domain_statute_canonical(document_id)
        all_effects: list[Effect] = []
        works: list[str] = []
        kind = title = None
        for work in self._served(jurisdiction="fi"):
            conn = self._open(work.path)
            try:
                rows = conn.execute(
                    "SELECT transition_id, effective_date, action, target_address, pre_hash, post_hash, "
                    "source_id, source_ref FROM transitions WHERE source_id = ? ORDER BY effective_date",
                    (canonical,),
                ).fetchall()
                if rows:
                    works.append(work.statute_id)
                for row in rows:
                    all_effects.append(
                        Effect(
                            work_id=work.statute_id,
                            transition_id=row["transition_id"],
                            effective_date=row["effective_date"],
                            action=row["action"],
                            target_address=row["target_address"],
                            pre_hash=row["pre_hash"],
                            post_hash=row["post_hash"],
                            source_id=row["source_id"],
                            source_ref=row["source_ref"],
                        )
                    )
                if kind is None:
                    artifact = conn.execute(
                        "SELECT kind, title FROM source_artifacts WHERE canonical_id = ?", (canonical,)
                    ).fetchone()
                    if artifact is not None:
                        kind = artifact["kind"]
                        title = artifact["title"]
            finally:
                conn.close()
        if not all_effects and kind is None:
            return None
        return EffectsResult(
            document_id=canonical,
            document_kind=kind,
            title=title,
            works=tuple(sorted(set(works))),
            effects=tuple(all_effects),
            derived=True,
        )

    def document_provision_links(self, document_id: str) -> ProvisionLinksResult | None:
        canonical = domain_statute_canonical(document_id)
        links: set[tuple[str, str]] = set()
        found = False
        for work in self._served(jurisdiction="fi"):
            conn = self._open(work.path)
            try:
                rows = conn.execute(
                    "SELECT DISTINCT target_address FROM transitions WHERE source_id = ?",
                    (canonical,),
                ).fetchall()
                if rows:
                    found = True
                for row in rows:
                    links.add((work.statute_id, row["target_address"]))
            finally:
                conn.close()
        if not found:
            return None
        return ProvisionLinksResult(
            document_id=canonical,
            links=tuple(sorted(links)),
            derived=True,
        )

    def documents(self, reference: str | None = None) -> DocumentsResult:
        seen: dict[str, tuple[str, str, str, str, list[str]]] = {}
        for work in self._served(jurisdiction="fi"):
            conn = self._open(work.path)
            try:
                rows = conn.execute(
                    "SELECT source_id, kind, canonical_id, title, url, date FROM source_artifacts"
                ).fetchall()
            finally:
                conn.close()
            for row in rows:
                doc_id = str(row["canonical_id"] or row["source_id"] or "")
                if not doc_id:
                    continue
                if reference and reference not in doc_id:
                    continue
                entry = seen.setdefault(
                    doc_id, (row["kind"], row["title"] or "", row["url"] or "", row["date"] or "", [])
                )
                if work.statute_id not in entry[4]:
                    entry[4].append(work.statute_id)
        documents = tuple(
            Document(
                document_id=doc_id,
                kind=str(kind or ""),
                title=str(title),
                url=str(url),
                published_on=str(date),
                works=tuple(sorted(works)),
            )
            for doc_id, (kind, title, url, date, works) in sorted(seen.items())
        )
        return DocumentsResult(documents=documents)

    def diachronic_search(
        self, q: str, *, jurisdiction: str, max_hits: int, skip: int = 0
    ) -> tuple[tuple[SearchHit, ...], tuple[str, ...], int, int, bool, bool]:
        """Bounded-memory diachronic search over served works.

        Streams ``content_blobs`` row by row (never materializing the whole
        table), keeps only matching blobs capped at ``max_hits``, and reports
        works/bytes inspected plus ``scan_complete`` so zero hits cannot be
        misread as a full-corpus negative when the hit limit cut the scan short
        (CONSULT_QUERIES.md Q9). ``skip`` resumes past already-emitted hits.
        """
        needle = q.strip().lower()
        hits: list[SearchHit] = []
        works_hit: set[str] = set()
        works_inspected = 0
        bytes_inspected = 0
        total_found = 0
        hit_limit = False
        for work in self._served(jurisdiction=jurisdiction):
            works_inspected += 1
            conn = self._open(work.path)
            try:
                matched: dict[str, str] = {}
                for row in conn.execute("SELECT content_hash, content_json FROM content_blobs"):
                    blob = row["content_json"]
                    if blob is not None:
                        bytes_inspected += len(blob)
                    text = _extract_blob_text(blob) if blob else ""
                    if needle in text.lower():
                        matched[row["content_hash"]] = text
                        if len(matched) >= max_hits:
                            break
                if matched:
                    placeholders = ",".join("?" for _ in matched)
                    for ar in conn.execute(
                        f"SELECT date, address, content_hash FROM active_at "
                        f"WHERE content_hash IN ({placeholders}) ORDER BY date",
                        tuple(matched),
                    ):
                        total_found += 1
                        if total_found <= skip:
                            continue
                        if len(hits) >= max_hits:
                            hit_limit = True
                            break
                        hits.append(
                            SearchHit(
                                work_id=work.statute_id,
                                date=ar["date"],
                                address=ar["address"],
                                snippet=_snippet(matched[ar["content_hash"]], needle),
                            )
                        )
                        works_hit.add(work.statute_id)
            finally:
                conn.close()
            if hit_limit or len(hits) >= max_hits:
                hit_limit = True
                break
        scan_complete = not hit_limit
        has_more = not scan_complete or total_found > skip + len(hits)
        return tuple(hits), tuple(sorted(works_hit)), works_inspected, bytes_inspected, scan_complete, has_more

    def events(
        self, *, jurisdiction: str, since_date: str | None, index: int, limit: int
    ) -> tuple[tuple[Event, ...], int, bool]:
        events: list[Event] = []
        for work in self._served(jurisdiction=jurisdiction):
            conn = self._open(work.path)
            try:
                if since_date:
                    rows = conn.execute(
                        "SELECT transition_id, effective_date, action, target_address, source_id "
                        "FROM transitions WHERE effective_date >= ? ORDER BY effective_date",
                        (since_date,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT transition_id, effective_date, action, target_address, source_id "
                        "FROM transitions ORDER BY effective_date"
                    ).fetchall()
            finally:
                conn.close()
            for row in rows:
                events.append(
                    Event(
                        event_id=row["transition_id"],
                        work_id=work.statute_id,
                        date=row["effective_date"],
                        kind="transition",
                        action=row["action"],
                        target_address=row["target_address"],
                        transition_id=row["transition_id"],
                        source_id=row["source_id"],
                    )
                )
        events.sort(key=lambda e: (e.date, e.work_id, e.target_address))
        window = events[index : index + limit]
        next_index = index + len(window)
        return tuple(window), next_index, next_index < len(events)

    def upcoming_effects(self, as_of: str, *, jurisdiction: str) -> UpcomingEffectsResult:
        effects: list[Effect] = []
        for work in self._served(jurisdiction=jurisdiction):
            conn = self._open(work.path)
            try:
                rows = conn.execute(
                    "SELECT transition_id, effective_date, action, target_address, pre_hash, post_hash, "
                    "source_id, source_ref FROM transitions WHERE effective_date > ? ORDER BY effective_date",
                    (as_of,),
                ).fetchall()
            finally:
                conn.close()
            for row in rows:
                effects.append(
                    Effect(
                        work_id=work.statute_id,
                        transition_id=row["transition_id"],
                        effective_date=row["effective_date"],
                        action=row["action"],
                        target_address=row["target_address"],
                        pre_hash=row["pre_hash"],
                        post_hash=row["post_hash"],
                        source_id=row["source_id"],
                        source_ref=row["source_ref"],
                    )
                )
        effects.sort(key=lambda e: (e.effective_date, e.work_id, e.target_address))
        return UpcomingEffectsResult(as_of=as_of, effects=tuple(effects), derived=True)

    def exports(self) -> ExportsResult:
        artifacts: list[ExportArtifact] = []
        for work in self._served(jurisdiction="fi"):
            meta = self._file_meta(work.path)
            if meta is None:
                continue
            size, digest = meta[1], meta[2]
            artifacts.append(
                ExportArtifact(
                    export_id=work.export_id,
                    kind="transition_graph",
                    work_id=work.statute_id,
                    title=work.title,
                    schema=work.schema,
                    media_type="application/x-sqlite3",
                    size_bytes=size,
                    sha256=digest,
                    download_path=f"/v1/exports/{work.export_id}/download",
                )
            )
        return ExportsResult(artifacts=tuple(sorted(artifacts, key=lambda a: a.work_id)))

    def export_path(self, export_id: str) -> Path:
        artifact = self._artifacts_by_export_id.get(export_id)
        if artifact is None:
            raise WorkNotFoundError(export_id, "no catalogued transition export for this id")
        return artifact.path

    def _file_meta(self, path: Path) -> tuple[int, int, str] | None:
        """(mtime_ns, size, sha256) for a served artifact, streamed + cached."""
        try:
            st = path.stat()
        except OSError:
            return None
        key = f"{path}|{st.st_mtime_ns}|{st.st_size}"
        cached = self._export_meta_cache.get(key)
        if cached is not None:
            return cached
        size = 0
        digest = hashlib.sha256()
        try:
            with open(path, "rb") as fh:
                while True:
                    chunk = fh.read(1 << 20)
                    if not chunk:
                        break
                    digest.update(chunk)
                    size += len(chunk)
        except OSError:
            return None
        if len(self._export_meta_cache) >= 512:
            self._export_meta_cache.clear()
        self._export_meta_cache[key] = (st.st_mtime_ns, size, digest.hexdigest())
        return self._export_meta_cache[key]


def _extract_blob_text(raw: bytes) -> str:
    """Flatten the content-leaves' text from a content_blobs IR-subtree JSON."""
    import json as _json

    parts: list[str] = []
    try:
        root = _json.loads(raw)
    except ValueError, TypeError:
        return ""
    stack: list[Any] = [root] if isinstance(root, dict) else []
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        text = node.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text)
        children = node.get("children")
        if isinstance(children, list):
            stack.extend(children)
    return " ".join(parts)


def _snippet(text: str, needle: str, radius: int = 60) -> str:
    idx = text.lower().find(needle)
    if idx < 0:
        return text[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(text), idx + len(needle) + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end]}{suffix}"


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


# ---------------------------------------------------------------------------
# Opaque, release-bound events cursor (CONSULT_QUERIES.md Q7)
# ---------------------------------------------------------------------------


def _events_cursor(release_id: str, jurisdiction: str, since_date: str, index: int) -> str:
    import base64
    import json as _json

    payload = _json.dumps(
        {"r": release_id, "j": jurisdiction, "s": since_date, "i": index},
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode()


def _parse_events_cursor(token: str) -> dict[str, object] | None:
    import base64
    import json as _json

    try:
        raw = base64.urlsafe_b64decode(token.encode())
        value = _json.loads(raw)
    except ValueError, TypeError:
        return None
    if not isinstance(value, dict):
        return None
    for key in ("r", "j", "s", "i"):
        if key not in value:
            return None
    if not isinstance(value["i"], int):
        return None
    return value


def _search_cursor(release_id: str, jurisdiction: str, q: str, emitted: int) -> str:
    import base64
    import json as _json

    payload = _json.dumps(
        {"r": release_id, "j": jurisdiction, "q": q, "n": emitted},
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode()


def _parse_search_cursor(token: str) -> dict[str, object] | None:
    import base64
    import json as _json

    try:
        raw = base64.urlsafe_b64decode(token.encode())
        value = _json.loads(raw)
    except ValueError, TypeError:
        return None
    if not isinstance(value, dict) or not all(k in value for k in ("r", "j", "q", "n")):
        return None
    if not isinstance(value["n"], int) or value["n"] < 0:
        return None
    return value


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
    # CONSULT_QUERIES.md Q11: N is a maximum, not a reservation; tuned from
    # measured per-runtime RSS / cache-hit data.
    runtime_cache_size: int = 50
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
        # Bound simultaneous cold replay peaks across different statutes. Warm
        # lookups never touch this slot; systemd remains the hard RSS ceiling.
        self._cold_compile_slot = threading.Semaphore(1)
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
        checks.append(("runtime_cache", f"{self._runtime_cache.size}/{self._runtime_cache.capacity}"))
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
                ("structure", domain.MATURITY_PREVIEW),
                ("compare", domain.MATURITY_PREVIEW),
                ("documents", domain.MATURITY_PREVIEW),
                ("effects", domain.MATURITY_PREVIEW),
                ("effect_sets", domain.MATURITY_PREVIEW),
                ("search", domain.MATURITY_PREVIEW),
                ("events", domain.MATURITY_PREVIEW),
                ("upcoming_effects", domain.MATURITY_PREVIEW),
                ("exports", domain.MATURITY_PREVIEW),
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

    def structure(self, query: StructureQuery) -> StructureResult:
        if self._reader is None:
            raise WorkNotFoundError(query.statute_id, "transition_dir not configured")
        return self._reader.structure(query.statute_id, query.as_of)

    def compare(self, query: CompareQuery) -> CompareResult:
        if query.left.statute_id != query.right.statute_id:
            raise QueryValidationError("compare: left/right must reference the same statute")
        if query.left.provision != query.right.provision:
            raise QueryValidationError("compare: left/right must reference the same provision")
        left_payload = self._state_payload(query.left)
        right_payload = self._state_payload(query.right)
        left_text = _rendered_text(left_payload)
        right_text = _rendered_text(right_payload)
        diff = _unified_diff(left_text, right_text) if (left_text or right_text) else ""
        atoms: tuple[ChangeAtom, ...] = ()
        if self._reader is not None:
            from_date = min(query.left.as_of, query.right.as_of)
            to_date = max(query.left.as_of, query.right.as_of)
            atoms = self._reader.change_atoms_between(query.left.statute_id, query.left.provision, from_date, to_date)
        return CompareResult(
            statute_id=domain_statute_canonical(query.left.statute_id),
            provision=query.left.provision,
            left_status=_status_of(left_payload),
            right_status=_status_of(right_payload),
            diff=diff,
            change_atoms=atoms,
            derived=True,
        )

    def documents(self, reference: str | None = None) -> DocumentsResult:
        if self._reader is None:
            return DocumentsResult(documents=())
        return self._reader.documents(reference=reference)

    def document_effects(self, document_id: str) -> EffectsResult | None:
        if self._reader is None:
            return None
        return self._reader.document_effects(document_id)

    def document_provision_links(self, document_id: str) -> ProvisionLinksResult | None:
        if self._reader is None:
            return None
        return self._reader.document_provision_links(document_id)

    def effect_set(self, query: EffectSetQuery) -> EffectSetResult:
        if self._reader is None:
            return EffectSetResult(items=(), unresolved=query.documents, coverage="partial", derived=True)
        items: list[EffectSetResultItem] = []
        unresolved: list[str] = []
        for reference in query.documents:
            effects = self._reader.document_effects(reference)
            if effects is None:
                unresolved.append(reference)
                items.append(
                    EffectSetResultItem(document_id=reference, resolved=False, note="no source artifact matches")
                )
            else:
                items.append(
                    EffectSetResultItem(
                        document_id=effects.document_id,
                        resolved=True,
                        title=effects.title,
                        effects=effects.effects,
                    )
                )
        coverage = "complete" if not unresolved else "partial"
        return EffectSetResult(items=tuple(items), unresolved=tuple(unresolved), coverage=coverage, derived=True)

    def search(self, query: SearchQuery) -> SearchResult:
        if self._reader is None:
            return SearchResult(q=query.q, hits=())
        skip = 0
        if query.cursor:
            parsed = _parse_search_cursor(query.cursor)
            if (
                parsed is None
                or str(parsed.get("r")) != self._release.release_id
                or str(parsed.get("j")) != query.jurisdiction
                or str(parsed.get("q")) != query.q
            ):
                raise QueryValidationError("search: cursor does not match this release/query; start a new search")
            skip = int(cast(int, parsed["n"]))
        hits, works, works_inspected, bytes_inspected, scan_complete, has_more = self._reader.diachronic_search(
            query.q,
            jurisdiction=query.jurisdiction,
            max_hits=query.max_hits,
            skip=skip,
        )
        next_cursor = (
            _search_cursor(self._release.release_id, query.jurisdiction, query.q, skip + len(hits))
            if has_more
            else None
        )
        return SearchResult(
            q=query.q,
            hits=hits,
            works=works,
            works_inspected=works_inspected,
            bytes_inspected=bytes_inspected,
            scan_complete=scan_complete,
            has_more=has_more,
            next_cursor=next_cursor,
            derived=True,
        )

    def events(self, query: EventsQuery) -> EventsResult:
        if self._reader is None:
            return EventsResult(events=(), next_cursor=None, has_more=False, derived=True)
        since_date = query.since_date
        index = 0
        if query.cursor:
            parsed = _parse_events_cursor(query.cursor)
            if (
                parsed is None
                or str(parsed.get("r")) != self._release.release_id
                or str(parsed.get("j")) != query.jurisdiction
                or str(parsed.get("s") or "") != (since_date or "")
            ):
                raise QueryValidationError("events: cursor does not match this release/query; start a new page")
            index = int(cast(int, parsed["i"]))
            if index < 0:
                raise QueryValidationError("events: invalid cursor")
        events, next_index, has_more = self._reader.events(
            jurisdiction=query.jurisdiction,
            since_date=since_date,
            index=index,
            limit=query.limit,
        )
        next_cursor = (
            _events_cursor(self._release.release_id, query.jurisdiction, since_date or "", next_index)
            if has_more
            else None
        )
        return EventsResult(events=events, next_cursor=next_cursor, has_more=has_more, derived=True)

    def upcoming_effects(self, as_of: str, *, jurisdiction: str = "fi") -> UpcomingEffectsResult:
        if self._reader is None:
            return UpcomingEffectsResult(as_of=as_of, effects=(), derived=True)
        return self._reader.upcoming_effects(as_of, jurisdiction=jurisdiction)

    def exports(self) -> ExportsResult:
        if self._reader is None:
            return ExportsResult(artifacts=())
        return self._reader.exports()

    def stats(self) -> dict[str, object]:
        cache_stats = self._runtime_cache.stats_snapshot()
        return {
            "runtime_cache": {
                "hits": cache_stats["hits"],
                "misses": cache_stats["misses"],
                "compiles": cache_stats["compiles"],
                "size": self._runtime_cache.size,
                "capacity": self._runtime_cache.capacity,
            },
            "release": self._release.release_id,
        }

    def export_file(self, export_id: str) -> Path:
        """Resolve an export id exclusively through the validated artifact catalog."""
        if self._reader is None:
            raise WorkNotFoundError(export_id, "transition_dir not configured")
        return self._reader.export_path(export_id)

    def _state_payload(self, selector: StateSelector) -> Mapping[str, object]:
        engine_id = domain_statute_engine(selector.statute_id)
        if not self._corpus_has(engine_id):
            raise WorkNotFoundError(engine_id, "source/oracle not present in the local corpus")
        return self._state_resolver(
            engine_id,
            selector.provision,
            selector.as_of,
            selector.jurisdiction,
            selector.query_type,
            selector.territory,
        )

    def batch(self, items: tuple[BatchItem, ...]) -> BatchResult:
        if len(items) > MAX_BATCH_ITEMS:
            raise QueryValidationError(f"batch: at most {MAX_BATCH_ITEMS} items are allowed")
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
        from lawvm.finland.corpus import _get_corpus_store

        # Exact farchive locator lookup only. An oracle is not a compilable base,
        # and wildcard-like user text must never reach oracle glob resolution.
        return _get_corpus_store().read_source(engine_id) is not None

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
            # Single-flight: waiters reuse the runtime the first caller compiles.
            with self._runtime_cache.compile_flight(engine_id):
                runtime = self._runtime_cache.get(engine_id)
                if runtime is None:
                    with self._cold_compile_slot:
                        from lawvm.provision_state import compile_provision_state_runtime

                        runtime = compile_provision_state_runtime(statute_id=engine_id)
                        self._runtime_cache.put(engine_id, runtime)
                        self._runtime_cache.note_compile()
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


def _rendered_text(payload: Mapping[str, object]) -> str:
    text = payload.get("text")
    if not isinstance(text, Mapping):
        return ""
    m = cast(Mapping[str, object], text)
    rendered = m.get("rendered")
    if isinstance(rendered, str):
        return rendered
    return ""


def _status_of(payload: Mapping[str, object]) -> str:
    return str(payload.get("provision_status") or payload.get("status") or "")


def _unified_diff(left: str, right: str) -> str:
    import difflib

    if left == right:
        return ""
    return "\n".join(
        difflib.unified_diff(
            left.splitlines(),
            right.splitlines(),
            fromfile="before",
            tofile="after",
            lineterm="",
        )
    )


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
