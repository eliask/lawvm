"""LawVM Semantic API — service protocol and local implementation (layer B).

``LawVMService`` is the stable Python service protocol; ``LocalService`` is the
first implementation over real, precomputed seams:

- ``state`` → the ``lawvm.provision_state.v1`` seam (hash-pinned consumer
  contract) via a bounded, thread-safe ``ProvisionStateRuntime`` LRU.
- ``timeline`` / ``change_dates`` / ``work`` → a read-only reader over
  ``transition-graph.v1``/``transition-graph.v2`` SQLite exports (the same
  artifacts the viewer reads).
- ``resolve`` → deterministic statute-id canonicalization and provision-address
  validation; no silent best-guess resolution.
- ``release`` → an honest (non-immutable) dev identity until a real release
  registry exists.

No framework imports; zero extra deps beyond the base package. The HTTP
adapter (``app.py``) and the remote client (``sdk.py``) both sit on this
protocol, so the same semantics run locally and over HTTP (parity test).
"""

import hashlib
import datetime as dt
import json
import threading
from collections import OrderedDict
from collections.abc import Callable, Generator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, Protocol, cast, runtime_checkable

from lawvm.api import domain
from lawvm.api.projection import project_detail
from lawvm.api.document_projection import (
    DOCUMENT_NON_COORDINATE_KINDS,
    document_address,
    document_occurrence_ordinal,
)
from lawvm.api.domain import (
    BatchItem,
    BatchResult,
    BatchResultItem,
    CapabilitiesResult,
    ChangeAtom,
    check_state_payload_materialization_invariant,
    frozen_state_payload_snapshot,
    CompareQuery,
    CompareResult,
    Document,
    DocumentResult,
    DocumentsResult,
    DocumentNodeResult,
    Effect,
    EffectSetQuery,
    EffectSetResult,
    EffectSetResultItem,
    EffectsResult,
    Event,
    EventsQuery,
    EventsResult,
    ExportArtifact,
    ExportReadResidual,
    ExportsResult,
    FlatDocumentResult,
    FlatDocumentRow,
    HeCitation,
    HeEffectsResidual,
    HeEffectsResult,
    ProvisionHistoryResult,
    ProvisionHistoryVersion,
    ProvisionLinksResult,
    ProvisionTextResult,
    QueryValidationError,
    _is_iso_date,
    RegimeAtDateResult,
    RegimeBoundarySummary,
    RegimeComponentLineageResult,
    RegimeComponentLineageSummary,
    RegimeComparisonAccountSummary,
    RegimeCorrespondenceResult,
    RegimeCorrespondenceSummary,
    RegimeEffectSummary,
    RegimeEffectsResult,
    RegimeSubjectSummary,
    RegimeSummary,
    RegimeTransitionsResult,
    RegimeWorkSummary,
    RegimesResult,
    Readiness,
    ReleaseIdentity,
    ResolveQuery,
    ResolveResult,
    ResolvedRef,
    SearchHit,
    SearchQuery,
    SearchResult,
    SnapshotInfo,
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
    VersionInfo,
    WorkSummary,
    WorkVersionsResult,
    canonical_json,
    normalize_query_type,
    normalize_territory,
    normalize_language,
    to_jsonable,
)
from lawvm.api.regime_artifact import (
    REGIME_GRAPH_SCHEMA,
    ArtifactComponent,
    ArtifactSubject,
    RegimeArtifactGraph,
    read_regime_artifact,
)
from lawvm.api.profiles import (
    JurisdictionAdapter,
    UnsupportedJurisdictionError,
    adapter_for,
    supported_jurisdictions,
)
from lawvm.core.akn_projection import (
    AKN_CANONICAL_PROFILE,
    AKN_CANONICAL_PROFILE_URI,
    AKN_SOURCE_PROFILE,
    AKN_SOURCE_PROFILE_URI,
    AknDiagnosticMode,
    AknDocumentMetadata,
    AknProjectionResult,
)
from lawvm.api.selected_read import (
    akn_for_selected_read,
    empty_legal_tree,
    legal_source,
    resolve_selected_legal_read,
    state_payload_for_outcome,
)
from lawvm.core.address_closed_legal_state import LegalTitleText
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.ir_helpers import irnode_from_dict, structural_subtree_hash
from lawvm.core.selected_legal_state_cut import MaterializationCompleted, SelectedLegalStateOutcome
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.transition_graph_replay import (
    TransitionGraphProjectionError,
    check_cover_address_domain,
    check_structural_hash_field_domain,
)
from lawvm.core.regime_history import RegimeValidationError
from lawvm.core.statute_family import FamilyTransitionEffect

from lawvm.core.xml_parse import parse_corpus_xml
from lawvm.provision_state import ProvisionStateRuntime

class WorkNotFoundError(LookupError):
    """The referenced work cannot be served by this service. Maps to HTTP 404."""

    def __init__(self, statute_id: str, reason: str) -> None:
        self.statute_id = statute_id
        self.reason = reason
        super().__init__(f"work {statute_id!r} not served: {reason}")


class TransitionGraphCatalogError(RuntimeError):
    """A configured transition artifact cannot be catalogued safely."""


class EffectsUnavailableError(RuntimeError):
    """No served transition graph can answer an effects query. Maps to HTTP 503.

    This is deliberately distinct from a verified empty result: an unconfigured
    or empty served population establishes nothing about the requested subject.
    """

    rule_id = "lawvm_api_effects_unavailable"

    def __init__(self, jurisdiction: str, reason: str) -> None:
        self.jurisdiction = jurisdiction
        self.reason = reason
        super().__init__(f"effects are unavailable for jurisdiction {jurisdiction!r}: {reason}")


@dataclass(frozen=True, slots=True)
class SnapshotDiscoveryFailure:
    """Typed witness for a snapshot-listing boundary failure.

    A storage failure is not an empty snapshot population. Callers that publish
    work versions carry this witness on the result; the reader also retains it.
    """

    engine_id: str
    locator_prefix: str
    detail: str
    rule_id: str = "lawvm_snapshot_discovery_failed"

    def __post_init__(self) -> None:
        object.__setattr__(self, "engine_id", self.engine_id[:200])
        object.__setattr__(self, "locator_prefix", self.locator_prefix[:300])
        object.__setattr__(self, "detail", self.detail[:400])
        object.__setattr__(self, "rule_id", self.rule_id[:120])


class SnapshotDiscoveryError(RuntimeError):
    """Snapshot listing failed. The empty tuple is not a successful population."""

    def __init__(self, failure: SnapshotDiscoveryFailure) -> None:
        self.failure = failure
        super().__init__(failure.detail)


class ContentBlobUndecodable(ValueError):
    """A content_blobs JSON payload could not be decoded.

    This is not an empty document. Callers must not treat it as a finished
    negative scan or as ``content_available=False`` for a missing blob.
    """

    rule_id = "lawvm_content_blob_undecodable"

    def __init__(self, detail: str) -> None:
        self.detail = detail[:400]
        super().__init__(self.detail)


class ExportUnreadable(LookupError):
    """A catalogued export could not be read.

    This is not ``WorkNotFoundError``: the id was catalogued, and a missing
    digest must not be reported as an id that never existed.
    """

    rule_id = "lawvm_export_digest_failed"

    def __init__(self, export_id: str, detail: str) -> None:
        self.export_id = export_id
        self.detail = detail[:400]
        super().__init__(self.detail)


class StructureDateNotCheckpoint(LookupError):
    """Governing structure was asked for a date that is not a change date.

    ``display_nodes`` rows exist only on change dates. An empty node list would
    be indistinguishable from a statute that has no nodes, so the date is a
    typed residual instead of a successful empty structure.
    """

    rule_id = "lawvm_structure_date_not_change_date"

    def __init__(self, statute_id: str, as_of: str) -> None:
        self.statute_id = statute_id
        self.as_of = as_of
        super().__init__(
            f"structure date {as_of} is not a change date for {statute_id}"
        )


@dataclass(frozen=True, slots=True)
class WorkVersionsResultWithFailures(WorkVersionsResult):
    """Work-version inventory whose snapshot listing failed.

    ``snapshots`` is empty because listing did not finish, not because the
    archive has no consolidated snapshots. ``best_effort`` is false so it is
    not the only signal.
    """

    snapshot_failures: tuple[SnapshotDiscoveryFailure, ...] = ()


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
    def work(self, statute_id: str, jurisdiction: str) -> WorkSummary | None: ...
    def structure(self, query: StructureQuery) -> StructureResult: ...
    def compare(self, query: CompareQuery) -> CompareResult: ...
    def documents(self, reference: str | None = None) -> DocumentsResult: ...
    def document_effects(self, document_id: str) -> EffectsResult | None: ...
    def document_provision_links(self, document_id: str) -> ProvisionLinksResult | None: ...
    def effect_set(self, query: EffectSetQuery) -> EffectSetResult: ...
    def search(self, query: SearchQuery) -> SearchResult: ...
    def events(self, query: EventsQuery) -> EventsResult: ...
    def upcoming_effects(self, as_of: str, *, jurisdiction: str = "fi") -> UpcomingEffectsResult: ...
    def effects_by_proposal_citation(self, reference: str, *, jurisdiction: str = "fi") -> HeEffectsResult: ...
    def exports(self) -> ExportsResult: ...
    def regimes(self) -> RegimesResult: ...
    def regime(self, regime_id: str) -> RegimeSummary: ...
    def regime_transitions(self, regime_id: str) -> RegimeTransitionsResult: ...
    def regime_effects(self, regime_id: str) -> RegimeEffectsResult: ...
    def regime_correspondence(
        self, regime_id: str, *, boundary_id: str | None, limit: int
    ) -> RegimeCorrespondenceResult: ...
    def regime_at_date(self, regime_id: str, as_of: str) -> RegimeAtDateResult: ...
    def regime_component_lineage(
        self,
        regime_id: str,
        *,
        work_id: str | None,
        address: str | None,
        limit: int,
    ) -> RegimeComponentLineageResult: ...
    def export_file(self, export_id: str) -> Path: ...
    def stats(self) -> dict[str, object]: ...
    def document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> DocumentResult: ...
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
    ) -> DocumentNodeResult: ...
    def flat_document(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        as_of: str | None = None,
        query_type: str = "governing",
        territory: str | None = None,
    ) -> FlatDocumentResult: ...
    def provision_history(
        self, work_id: str, *, jurisdiction: str, language: str, address: str
    ) -> ProvisionHistoryResult: ...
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
        profile: str = AKN_CANONICAL_PROFILE,
        profile_uri: str = AKN_CANONICAL_PROFILE_URI,
        format: Literal["akn", "source"] = "akn",
    ) -> AknProjectionResult: ...
    def source_akn(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        diagnostic_mode: AknDiagnosticMode | None = None,
    ) -> AknProjectionResult: ...
    def source_xml(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
    ) -> bytes: ...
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
    ) -> ProvisionTextResult: ...
    def work_versions(self, work_id: str, *, jurisdiction: str) -> WorkVersionsResult: ...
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
    def compile_flight(self, key: str) -> Generator[None]:
        """Serialize one key's compile and retire its lock after the last waiter."""
        with self._flights_guard:
            flight = self._flights.get(key)
            if flight is None:
                flight = _CompileFlight(lock=threading.Lock())
                self._flights[key] = flight
            flight.users += 1

        acquired = False
        try:
            flight.lock.acquire()
            acquired = True
            yield
        finally:
            if acquired:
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
# Read-only transition-graph.v1/v2 SQLite reader
# ---------------------------------------------------------------------------


def _json_meta(raw: Any) -> Any:
    if raw is None:
        return None
    import json

    try:
        return json.loads(raw)
    except (ValueError, TypeError):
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




@dataclass(frozen=True, slots=True)
class _RegimeGraphArtifact:
    regime_id: str
    title: str
    jurisdiction: str
    language: str
    schema: str
    export_id: str
    path: Path
    kind: str
    media_type: str
    aliases: tuple[str, ...]
    segment_ids: tuple[str, ...]
    default_segment_id: str | None
    size_bytes: int
    sha256: str
    mtime_ns: int
    graph: RegimeArtifactGraph | None = None


def _transition_export_id(statute_id: str) -> str:
    """Return a URL-safe artifact id without treating it as a file locator."""
    parts = statute_id.split("/")
    if len(parts) == 2 and all(part.isdigit() for part in parts):
        return f"tg-{parts[0]}-{parts[1]}"

    import base64

    encoded = base64.urlsafe_b64encode(statute_id.encode("utf-8")).decode("ascii").rstrip("=")
    return f"tg-id-{encoded}"


def _regime_export_id(regime_id: str) -> str:
    import base64

    encoded = base64.urlsafe_b64encode(regime_id.encode("utf-8")).decode("ascii").rstrip("=")
    return f"rg-{encoded}"


_FAMILY_GRAPH_SCHEMA_V1 = "statute-family-graph.v1"
_FAMILY_GRAPH_SCHEMA_V2 = "statute-family-graph.v2"
_FAMILY_GRAPH_SCHEMAS = frozenset({_FAMILY_GRAPH_SCHEMA_V1, _FAMILY_GRAPH_SCHEMA_V2})
# Actions that open or close presence without a new active_at row of their own.
# A later identical hash is a new interval only when one of these, or a
# checkpoint with no row, sits between the two observations.
_PRESENCE_GAP_ACTIONS = frozenset({"delete_subtree", "tombstone", "restore", "move_subtree"})


@dataclass(frozen=True, slots=True)
class _ObservedInterval:
    """One temporally continuous content observation.

    ``expires`` is the next population date at which this signature is gone or
    replaced. Equal hashes do not extend it across a gap.
    """

    effective: str
    expires: str | None
    content_hash: str | None
    transition_id: str | None
    content: str
    content_available: bool
    missing: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _VersionSourceBoundary:
    """Source provenance; membership does not establish operation execution."""

    date: str
    kind: Literal["effective", "expiry"]
    source_id: str
    source_ref: str | None


HE_EFFECT_OPEN_RULE = "lawvm_api_he_effects_open_failed"
HE_EFFECT_CARRIER_MISSING_RULE = "lawvm_api_he_effects_citation_carrier_missing"
HE_EFFECT_UNREADABLE_RULE = "lawvm_api_he_effects_citation_unreadable"
HE_EFFECT_CONTRADICTION_RULE = "lawvm_api_he_effects_citation_contradictory"
HE_EFFECT_UNPARSED_RULE = "lawvm_api_he_effects_citation_unparsed"


@dataclass(frozen=True, slots=True)
class _HeCarrierReading:
    """One transition row's HE citation carrier read under the shared identity rule.

    ``spelling`` is the carrier text exactly as the export stored it, kept as
    evidence. ``rule_id`` is set when the row's carriers cannot be read into one
    identity, so the row is never silently treated as an absence.
    """

    identity: tuple[str, int] | None = None
    spelling: str | None = None
    rule_id: str | None = None
    detail: str = ""


def _carrier_text(value: object) -> str | None:
    """Return a stored carrier spelling, or ``None`` when the carrier is absent."""

    if not isinstance(value, str) or not value.strip():
        return None
    return value


def _read_he_carrier(source_ref: object, he_ref: object) -> _HeCarrierReading:
    """Read one row's citation from ``source_ref``, falling back to ``he_ref``.

    ``source_ref`` is the canonical carrier; ``he_ref`` answers only when the
    canonical carrier is absent. Two carriers that name different citations
    contradict each other, and an unparseable carrier names nothing this route
    can check, so both yield a residual instead of a match.
    """

    canonical = _carrier_text(source_ref)
    legacy = _carrier_text(he_ref)
    canonical_key = domain.canonical_he_citation_key(canonical) if canonical is not None else None
    legacy_key = domain.canonical_he_citation_key(legacy) if legacy is not None else None
    if canonical is not None and canonical_key is None:
        return _HeCarrierReading(
            rule_id=HE_EFFECT_UNPARSED_RULE,
            detail=f"source_ref={canonical!r} is not an HE citation",
        )
    if legacy is not None and legacy_key is None:
        return _HeCarrierReading(
            rule_id=HE_EFFECT_UNPARSED_RULE,
            detail=f"he_ref={legacy!r} is not an HE citation",
        )
    if canonical_key is not None and legacy_key is not None and canonical_key != legacy_key:
        return _HeCarrierReading(
            rule_id=HE_EFFECT_CONTRADICTION_RULE,
            detail=f"source_ref={canonical!r} disagrees with he_ref={legacy!r}",
        )
    if canonical_key is not None:
        return _HeCarrierReading(identity=canonical_key, spelling=canonical)
    if legacy_key is not None:
        return _HeCarrierReading(identity=legacy_key, spelling=legacy)
    return _HeCarrierReading()


def _bounded_carrier_details(details: list[str]) -> str:
    """Keep a work's carrier problems readable without echoing an unbounded list."""

    head = "; ".join(details[:3])
    if len(details) > 3:
        head = f"{head}; and {len(details) - 3} more"
    return head[:300]


class _TransitionGraphReader:
    """Read-only accessor for v1/v2 transition-graph SQLite exports."""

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
        # Mutations take ``_export_meta_lock``; the returned tuple is the value
        # just stored, never a re-read after another thread clears the dict.
        self._export_meta_lock = threading.Lock()
        self._export_meta_cache: dict[str, tuple[int, int, str]] = {}
        self._export_meta_cache_max = 512
        # One release-keyed sorted identity list. A later page slices it
        # instead of re-reading every transition row.
        self._events_lock = threading.Lock()
        self._events_identity: OrderedDict[tuple[str, str, str], tuple[Event, ...]] = OrderedDict()
        self._events_identity_max = 8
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

            schema_raw = meta.get("schema_version")
            schema_value = _json_meta(schema_raw) if schema_raw is not None else _json_meta(meta.get("schema"))
            schema = schema_value if isinstance(schema_value, str) else ""
            if schema in _FAMILY_GRAPH_SCHEMAS:
                # Family/regime artifacts are catalogued by the dedicated
                # reader below.  A mixed transition directory is valid; the
                # work reader must not try to interpret namespaced tables as a
                # transition-graph.v1/v2 work.
                continue
            if schema not in {"transition-graph.v1", "transition-graph.v2"}:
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
            if "chronology_profile" in meta or "source_boundary_profile" in meta:
                change_dates = self._change_dates(conn)
            else:
                # Preserve the explicit legacy metadata projection.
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
            versions = [
                self._timeline_version(conn, interval)
                for interval in self._observed_intervals(conn, address)
            ]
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
        profiled = conn.execute(
            "SELECT 1 FROM meta WHERE key IN ('chronology_profile', 'source_boundary_profile') LIMIT 1"
        ).fetchone() is not None
        if profiled:
            # Optional metadata is not the full date population: checkpoint and
            # source rows remain independently available. Every present member
            # must qualify before any coercion or union can erase its species.
            if value is None:
                return ()
            if type(value) is str:
                dates = (value,)
            elif type(value) is list:
                dates = tuple(value)
            else:
                raise TransitionGraphProjectionError("transition_graph.change_dates_invalid", "expected date string or array")
            if any(type(date) is not str or not _is_iso_date(date) for date in dates):
                raise TransitionGraphProjectionError("transition_graph.change_dates_invalid", "expected canonical calendar dates")
            return dates
        if isinstance(value, str):
            return (value,)
        return tuple(str(d) for d in value) if isinstance(value, (list, tuple)) else ()

    def _commencement_date(self, conn: Any, statute_id: str) -> str | None:
        values = {row["key"]: _json_meta(row["value"]) for row in conn.execute(
            "SELECT key, value FROM meta WHERE key IN ('chronology_profile', 'commencement_date')"
        )}
        if "chronology_profile" not in values:
            return None  # Legacy first checkpoint is not a commencement witness.
        if values["chronology_profile"] != "transition_graph.profile_commencement.v1":
            raise TransitionGraphProjectionError("transition_graph.chronology_profile_unsupported", statute_id)
        if "commencement_date" not in values:
            raise TransitionGraphProjectionError("transition_graph.commencement_invalid", statute_id)
        value = values["commencement_date"]
        if value is not None and (not isinstance(value, str) or not _is_iso_date(value)):
            raise TransitionGraphProjectionError("transition_graph.commencement_invalid", statute_id)
        return value

    def _source_boundaries(self, conn: Any, statute_id: str) -> tuple[_VersionSourceBoundary, ...]:
        profile_row = conn.execute("SELECT value FROM meta WHERE key = 'source_boundary_profile'").fetchone()
        if profile_row is None:
            # Explicit legacy approximation, never used for a declared new
            # profile. Scalar transitions did not retain no-net sources.
            rows = conn.execute(
                "SELECT DISTINCT effective_date AS boundary_date, 'effective' AS boundary_kind, "
                "source_id, source_ref FROM transitions WHERE source_id != '' "
                "ORDER BY effective_date, source_id"
            ).fetchall()
        else:
            if _json_meta(profile_row["value"]) != "transition_graph.source_boundaries.v1":
                raise TransitionGraphProjectionError("transition_graph.source_boundary_profile_unsupported", statute_id)
            try:
                rows = conn.execute(
                    "SELECT boundary_date, boundary_kind, source_id, source_ref FROM source_boundaries "
                    "ORDER BY boundary_date, boundary_kind, source_id"
                ).fetchall()
            except self._sqlite3.DatabaseError as exc:
                raise TransitionGraphProjectionError("transition_graph.source_boundaries_unavailable", statute_id) from exc
        result: list[_VersionSourceBoundary] = []
        seen: set[tuple[str, str, str]] = set()
        for row in rows:
            date, kind, source_id, source_ref = (row["boundary_date"], row["boundary_kind"], row["source_id"], row["source_ref"])
            if (not isinstance(date, str) or not _is_iso_date(date)
                or kind not in {"effective", "expiry"}
                or not isinstance(source_id, str) or not source_id
                or (source_ref is not None and not isinstance(source_ref, str))):
                raise TransitionGraphProjectionError("transition_graph.source_boundary_invalid", statute_id)
            key = (date, kind, source_id)
            if key in seen:
                raise TransitionGraphProjectionError("transition_graph.source_boundary_duplicate", str(key))
            seen.add(key)
            result.append(_VersionSourceBoundary(date, kind, source_id, source_ref))
        return tuple(result)

    def version_sources(self, statute_id: str) -> tuple[tuple[str, tuple[tuple[str, str | None], ...]], ...]:
        """Compatibility projection of source boundaries, including expiry."""
        conn = self._connect(statute_id)
        try:
            boundaries = self._source_boundaries(conn, statute_id)
        finally:
            conn.close()
        by_date: dict[str, list[tuple[str, str | None]]] = {}
        for boundary in boundaries:
            by_date.setdefault(boundary.date, []).append((boundary.source_id, boundary.source_ref))
        return tuple((date, tuple(rows)) for date, rows in sorted(by_date.items()))

    def work_version_projection(self, statute_id: str, title: str) -> tuple[str | None, tuple[VersionInfo, ...]]:
        """One graph observation, including profile, dates and source metadata.

        Atomic publication may replace the path during a query. Retain one
        immutable SQLite handle for the entire joined proposition; reopening
        per field could combine different generations of a valid artifact.
        """
        conn = self._connect(statute_id)
        try:
            commencement = self._commencement_date(conn, statute_id)
            boundaries = self._source_boundaries(conn, statute_id)
            by_date: dict[str, list[_VersionSourceBoundary]] = {}
            for boundary in boundaries:
                by_date.setdefault(boundary.date, []).append(boundary)
            # One presentation metadata index avoids a table scan for every
            # boundary. Preserve the existing first-row metadata lookup;
            # source/date identity comes only from the admitted boundaries.
            source_metadata: dict[str, Any] = {}
            for row in conn.execute("SELECT canonical_id, title, date FROM source_artifacts ORDER BY rowid"):
                source_metadata.setdefault(row["canonical_id"], row)
            dates = set(self._change_dates(conn)) | set(by_date)
            for checkpoint in conn.execute("SELECT date FROM checkpoints"):
                value = checkpoint["date"]
                if not isinstance(value, str) or not _is_iso_date(value):
                    raise TransitionGraphProjectionError("transition_graph.checkpoint_date_invalid", repr(value))
                dates.add(value)
            if commencement is not None and commencement not in dates:
                raise TransitionGraphProjectionError("transition_graph.commencement_checkpoint_missing", statute_id)
            versions: list[VersionInfo] = []
            if commencement is not None:
                versions.append(VersionInfo(effective=commencement, kind="original", title=title))
            for date in sorted(dates):
                sources = by_date.get(date, ())
                if not sources and date != commencement:
                    versions.append(VersionInfo(effective=date, kind="checkpoint"))
                for boundary in sources:
                    artifact = source_metadata.get(boundary.source_id)
                    versions.append(VersionInfo(
                        effective=date,
                        kind="expiry" if boundary.kind == "expiry" else "amendment",
                        source_id=boundary.source_id,
                        title=artifact["title"] if artifact is not None else None,
                        published_on=(artifact["date"] or None) if artifact is not None else None,
                        source_ref=boundary.source_ref,
                    ))
            return commencement, tuple(versions)
        finally:
            conn.close()

    def artifact_meta(self, canonical_id: str) -> tuple[str | None, str | None, str | None]:
        """(kind, title, date) for a source artifact from any served work, else (None, None, None)."""
        for artifact in self._served(jurisdiction="fi"):
            conn = self._open(artifact.path)
            try:
                row = conn.execute(
                    "SELECT kind, title, date FROM source_artifacts WHERE canonical_id = ?",
                    (canonical_id,),
                ).fetchone()
            finally:
                conn.close()
            if row is not None:
                return (row["kind"], row["title"], row["date"])
        return (None, None, None)

    def _address_rows(self, conn: Any, address: str) -> list[Any]:
        """One finite receiving population, before per-checkpoint selection.

        Include all ancestors and descendants; a lifetime-wide exact/descendant
        choice would forget representation changes at later checkpoints.
        """
        check_cover_address_domain(address)
        ancestors = tuple(address.rsplit("/", depth)[0] for depth in range(1, address.count("/") + 1))
        coordinates = (address, *ancestors)
        placeholders = ",".join("?" for _ in coordinates)
        rows = conn.execute(
            "SELECT date, address, content_hash, transition_id FROM active_at "
            f"WHERE address IN ({placeholders}) OR address LIKE ? ESCAPE '\\' "
            "ORDER BY date ASC, rowid ASC",
            (*coordinates, _like_subtree_pattern(address)),
        ).fetchall()
        for row in rows:
            check_cover_address_domain(row["address"])
        return list(rows)

    def _population_dates(self, conn: Any, observed: set[str], address: str) -> list[str]:
        dates = set(observed)
        dates.update(self._change_dates(conn))
        dates.update(row["date"] for row in conn.execute("SELECT date FROM checkpoints"))
        ancestors = tuple(address.rsplit("/", depth)[0] for depth in range(1, address.count("/") + 1))
        coordinates = (address, *ancestors)
        placeholders = ",".join("?" for _ in coordinates)
        actions = tuple(sorted(_PRESENCE_GAP_ACTIONS))
        action_placeholders = ",".join("?" for _ in actions)
        for row in conn.execute(
            "SELECT effective_date FROM transitions "
            f"WHERE action IN ({action_placeholders}) AND "
            f"(target_address IN ({placeholders}) OR target_address LIKE ? ESCAPE '\\')",
            (*actions, *coordinates, _like_subtree_pattern(address)),
        ):
            if row["effective_date"]:
                dates.add(row["effective_date"])
        return sorted(dates)

    def _decoded_blob(self, conn: Any, content_hash: str, cache: dict[str, IRNode | None]) -> IRNode | None:
        if content_hash not in cache:
            row = conn.execute(
                "SELECT content_json FROM content_blobs WHERE content_hash = ?", (content_hash,)
            ).fetchone()
            if row is None or row["content_json"] is None:
                cache[content_hash] = None
            else:
                cache[content_hash] = _decode_content_blob(content_hash, row["content_json"])
        return cache[content_hash]

    @staticmethod
    def _contained_node(root: IRNode, root_address: str, address: str) -> IRNode | None:
        """Resolve once at its retained root, preserving sparse root ordinals.

        One query asks for one address. Retaining a second full address map is
        unnecessary; wrapper counters still share the canonical address frame.
        """
        prefix = root_address.rsplit("/", 1)[0] if "/" in root_address else ""
        base = document_address(root, prefix)
        if root_address != base:
            # Receive only this owner's existing sparse ordinal rendering;
            # never restart a detached root's ordinal at one or infer labels
            # from num/eId. This does not parse another legal-address family.
            depth = prefix.count("/") + (1 if prefix else 0)
            marker = f"{base}[ordinals:{depth}=" if base is not None else ""
            ordinal = root_address[len(marker):-1] if marker and root_address.startswith(marker) and root_address.endswith("]") else ""
            if not ordinal or ordinal[0] == "0" or ordinal == "1" or any(c < "0" or c > "9" for c in ordinal):
                raise TransitionGraphProjectionError("transition_graph.containing_blob_address_mismatch", root_address)
        found: IRNode | None = None
        seen: dict[tuple[str, str, str], int] = {}

        def visit_children(node: IRNode, prefix: str) -> None:
            nonlocal found
            for child in node.children:
                ordinal = document_occurrence_ordinal(child, prefix, seen)
                coordinate = document_address(child, prefix, ordinal=ordinal)
                if coordinate is not None and coordinate == address:
                    if found is not None:
                        raise TransitionGraphProjectionError("transition_graph.covering_address_collision", coordinate)
                    found = child
                visit_children(child, coordinate or prefix)

        visit_children(root, root_address)
        return found

    def _observed_intervals(self, conn: Any, address: str) -> list[_ObservedInterval]:
        rows = self._address_rows(conn, address)
        by_date: dict[str, list[Any]] = {}
        for row in rows:
            by_date.setdefault(row["date"], []).append(row)
        decoded: dict[str, IRNode | None] = {}
        # Query-local derived values, never retained proof or stored blob keys.
        contained_values: dict[tuple[str, str], tuple[str, str] | None] = {}
        rendered: dict[str, str] = {}
        intervals: list[_ObservedInterval] = []
        open_interval: _ObservedInterval | None = None
        open_key: tuple[tuple[str, str | None], ...] | None = None
        for date in self._population_dates(conn, set(by_date), address):
            group = by_date.get(date, [])
            # A covering map is disjoint and injective BEFORE any reduction.
            coordinates = {row["address"] for row in group}
            if len(coordinates) != len(group):
                raise TransitionGraphProjectionError("transition_graph.covering_overlap", f"{date}: duplicate coordinate")
            for coordinate in coordinates:
                parent = coordinate
                while "/" in parent:
                    parent = parent.rsplit("/", 1)[0]
                    if parent in coordinates:
                        raise TransitionGraphProjectionError("transition_graph.covering_overlap", f"{date}: {coordinate}")
            content_hash: str | None = None
            transition_id: str | None = None
            parts: list[str] = []
            missing: list[str] = []
            signature: list[tuple[str, str | None]] = []
            for row in group:
                coordinate, stored_hash = row["address"], row["content_hash"]
                node = self._decoded_blob(conn, stored_hash, decoded) if stored_hash else None
                contained = address.startswith(coordinate + "/")
                if contained:
                    if node is None:
                        raise TransitionGraphProjectionError(
                            "transition_graph.containing_blob_unavailable", f"{date}: {coordinate}: {stored_hash}",
                        )
                    index_key = (stored_hash, coordinate)
                    if index_key not in contained_values:
                        child = self._contained_node(node, coordinate, address)
                        contained_values[index_key] = (
                            (structural_subtree_hash(child), _ir_blob_text(child)) if child is not None else None
                        )
                    child_value = contained_values[index_key]
                    if child_value is None:
                        continue
                    # The child hash is an interval comparison, never a stored
                    # blob key. Ancestor mutation/source is not a child event.
                    child_hash, child_text = child_value
                    signature.append((address, child_hash))
                    parts.append(child_text)
                    continue
                else:
                    signature.append((coordinate, stored_hash))
                    if coordinate == address:
                        content_hash = stored_hash
                        transition_id = row["transition_id"] or None
                if node is None:
                    missing.append(stored_hash or f"{coordinate} content_hash absent")
                else:
                    if stored_hash not in rendered:
                        rendered[stored_hash] = _ir_blob_text(node)
                    parts.append(rendered[stored_hash])
            key = tuple(signature)
            if not key:
                if open_interval is not None:
                    intervals.append(replace(open_interval, expires=date))
                    open_interval = None
                    open_key = None
                continue
            if (
                open_interval is not None and key == open_key
                and content_hash == open_interval.content_hash
                and tuple(missing) == open_interval.missing
                and (transition_id is None or transition_id == open_interval.transition_id)
            ):
                # Equal text/structure alone does not establish equal receiving
                # evidence. Keep stored-key status and availability distinct;
                # a later event starts its own interval, never backfills an
                # earlier observation. No-new-event checkpoints can extend the
                # existing event's unchanged, continuously present observation.
                continue
            if open_interval is not None:
                intervals.append(replace(open_interval, expires=date))
            open_key = key
            open_interval = _ObservedInterval(
                effective=date, expires=None, content_hash=content_hash,
                transition_id=transition_id, content=" ".join(parts),
                content_available=not missing, missing=tuple(missing),
            )
        if open_interval is not None:
            intervals.append(open_interval)
        return intervals

    def _timeline_version(self, conn: Any, interval: _ObservedInterval) -> TimelineVersion:
        content_hash = interval.content_hash
        action = source_id = source_ref = None
        if interval.transition_id:
            row = conn.execute(
                "SELECT action, source_id, source_ref FROM transitions WHERE transition_id = ?",
                (interval.transition_id,),
            ).fetchone()
            if row is not None:
                action = row["action"]
                source_id = row["source_id"]
                source_ref = row["source_ref"]
        return TimelineVersion(
            effective=interval.effective,
            expires=interval.expires,
            content_hash=content_hash,
            content_state="live",
            action=action,
            source_id=source_id,
            source_ref=source_ref,
            transition_id=interval.transition_id,
        )

    def provision_history(
        self, statute_id: str, address: str
    ) -> tuple[tuple[ProvisionHistoryVersion, ...], tuple[str, ...]]:
        """All PIT versions of one address (leaf or container) with rendered content.

        Intervals come from the same checkpoint/deletion population as
        ``provision_timeline``. Equal content coalesces only while that
        signature stays present on every intervening date. Container text is
        aggregated leaf text in ``active_at`` rowid order. The exporter inserts
        those rows in document order; sorting the unpadded ``kind:label``
        address would put section 10 before section 2. The second tuple names
        content hashes that were referenced and absent — those leaves are not
        dropped.
        """
        artifact = self._require_artifact(statute_id)
        conn = self._open(artifact.path)
        try:
            versions: list[ProvisionHistoryVersion] = []
            residuals: list[str] = []
            for interval in self._observed_intervals(conn, address):
                residuals.extend(interval.missing)
                versions.append(self._history_version(conn, interval))
            return tuple(versions), tuple(residuals)
        finally:
            conn.close()

    def _history_version(self, conn: Any, interval: _ObservedInterval) -> ProvisionHistoryVersion:
        transition_id = interval.transition_id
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
        source_title = published_on = None
        if source_id:
            artifact = conn.execute(
                "SELECT title, date FROM source_artifacts WHERE canonical_id = ?", (source_id,),
            ).fetchone()
            if artifact is not None:
                source_title = artifact["title"]
                published_on = artifact["date"] or None
        return ProvisionHistoryVersion(
            effective=interval.effective,
            expires=interval.expires,
            content=interval.content,
            content_available=interval.content_available,
            content_hash=interval.content_hash,
            action=action,
            source_id=source_id,
            source_title=source_title,
            published_on=published_on,
            source_ref=source_ref,
            transition_id=transition_id,
        )

    # -- slice 2/3: cross-work derived projections --------------------------

    def _served(self, *, jurisdiction: str = "fi") -> tuple[_TransitionGraphArtifact, ...]:
        """Return catalogued artifacts matching the requested jurisdiction."""
        return tuple(
            artifact for artifact in self._artifacts if not jurisdiction or artifact.jurisdiction == jurisdiction
        )

    def is_change_date(self, statute_id: str, as_of: str) -> bool:
        """True when ``as_of`` is one of the export's stored change dates."""
        conn = self._connect(statute_id)
        try:
            return as_of in self._change_dates(conn)
        finally:
            conn.close()

    def structure(self, statute_id: str, as_of: str) -> StructureResult:
        artifact = self._require_artifact(statute_id)
        conn = self._open(artifact.path)
        try:
            rows = conn.execute(
                "SELECT address, kind, label, num, heading FROM display_nodes WHERE date = ? ORDER BY rowid",
                (as_of,),
            ).fetchall()
            if not rows and as_of in self._change_dates(conn):
                # A flat statute can have active leaves and no display scaffold.
                # An empty node list would be a successful outline while
                # in-force still sees those leaves. Use the stored rows in
                # insertion order and do not invent num or heading text.
                active = conn.execute(
                    "SELECT address FROM active_at WHERE date = ? ORDER BY rowid",
                    (as_of,),
                ).fetchall()
                nodes = tuple(
                    _structure_node_from_active_address(str(row["address"] or ""))
                    for row in active
                )
                return StructureResult(statute_id=artifact.statute_id, as_of=as_of, nodes=nodes)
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
                "WHERE (target_address = ? OR target_address LIKE ? ESCAPE '\\') "
                "AND effective_date > ? AND effective_date <= ? "
                "ORDER BY effective_date",
                (address, _like_subtree_pattern(address), from_date, to_date),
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

    def document_effects(
        self, document_id: str, *, jurisdiction: str = "fi"
    ) -> EffectsResult | None:
        canonical = domain_statute_canonical(document_id)
        all_effects: list[Effect] = []
        works: list[str] = []
        kind = title = None
        for work in self._served(jurisdiction=jurisdiction):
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

    def he_effects_by_citation(
        self, citation: HeCitation, *, jurisdiction: str = "fi"
    ) -> HeEffectsResult | None:
        """Select enacted transitions whose amendment source names ``citation``.

        The citation carrier is the export's ``source_ref`` (``he_ref`` mirrors
        it in legacy FI exports). ``source_ref`` is authoritative and ``he_ref``
        answers only where ``source_ref`` is absent; carriers that name different
        citations make the row unreadable rather than selecting either.

        The answer is an accounted read over the served export population: a
        work that cannot be opened, whose carrier columns cannot be read, or
        whose carriers disagree becomes a residual, so an incomplete scan never
        reads as a verified empty answer.
        """

        works = self._served(jurisdiction=jurisdiction)
        if not works:
            return None
        year_text = f"{citation.year:04d}"
        effects: list[Effect] = []
        scanned: list[str] = []
        cited: list[str] = []
        residuals: list[HeEffectsResidual] = []
        for work in works:
            try:
                conn = self._open(work.path)
            except self._sqlite3.DatabaseError:
                # A catalogued artifact can stop being openable between startup
                # and this read; that is a residual for this work, not a 500.
                residuals.append(
                    HeEffectsResidual(
                        work_id=work.statute_id,
                        rule_id=HE_EFFECT_OPEN_RULE,
                        detail="transition export could not be opened",
                    )
                )
                continue
            try:
                columns = {row["name"] for row in conn.execute("PRAGMA table_info(transitions)")}
                carriers = tuple(name for name in ("source_ref", "he_ref") if name in columns)
                if not carriers:
                    residuals.append(
                        HeEffectsResidual(
                            work_id=work.statute_id,
                            rule_id=HE_EFFECT_CARRIER_MISSING_RULE,
                            detail="transition export has neither source_ref nor he_ref",
                        )
                    )
                    continue
                source_expr = "source_ref" if "source_ref" in columns else "NULL"
                he_expr = "he_ref" if "he_ref" in columns else "NULL"
                # The prefilter is deliberately weaker than the identity rule: it
                # keeps every spelling that can parse to the requested year, and
                # the row-level reading decides the citation.
                predicate = " OR ".join(f"({carrier} LIKE ? AND {carrier} LIKE ?)" for carrier in carriers)
                rows = conn.execute(
                    "SELECT transition_id, effective_date, action, target_address, pre_hash, post_hash, "
                    f"source_id, {source_expr} AS source_ref, {he_expr} AS he_ref FROM transitions "
                    f"WHERE {predicate} ORDER BY effective_date, target_address, transition_id",
                    [pattern for _ in carriers for pattern in ("%HE%", f"%{year_text}%")],
                ).fetchall()
            except self._sqlite3.DatabaseError:
                residuals.append(
                    HeEffectsResidual(
                        work_id=work.statute_id,
                        rule_id=HE_EFFECT_UNREADABLE_RULE,
                        detail="transition export HE citation columns are unreadable",
                    )
                )
                continue
            finally:
                conn.close()
            scanned.append(work.statute_id)
            matched: list[Effect] = []
            problems: dict[str, list[str]] = {}
            for row in rows:
                reading = _read_he_carrier(row["source_ref"], row["he_ref"])
                if reading.rule_id is not None:
                    problems.setdefault(reading.rule_id, []).append(reading.detail)
                    continue
                if reading.identity != citation.identity:
                    continue
                matched.append(
                    Effect(
                        work_id=work.statute_id,
                        transition_id=row["transition_id"],
                        effective_date=row["effective_date"],
                        action=row["action"],
                        target_address=row["target_address"],
                        pre_hash=row["pre_hash"],
                        post_hash=row["post_hash"],
                        source_id=row["source_id"],
                        source_ref=reading.spelling,
                    )
                )
            for rule_id, details in problems.items():
                residuals.append(
                    HeEffectsResidual(
                        work_id=work.statute_id,
                        rule_id=rule_id,
                        detail=_bounded_carrier_details(details),
                    )
                )
            if matched:
                cited.append(work.statute_id)
                effects.extend(matched)
        effects.sort(
            key=lambda effect: (
                effect.effective_date,
                effect.work_id,
                effect.target_address,
                effect.transition_id,
            )
        )
        coverage = domain.EFFECT_COVERAGE_COMPLETE if not residuals else domain.EFFECT_COVERAGE_PARTIAL
        return HeEffectsResult(
            proposal_reference=citation.reference,
            jurisdiction=jurisdiction,
            proposal_resolution=domain.HE_CITATION_SYNTACTIC,
            proposal_document_available=False,
            effect_basis=domain.HE_EFFECT_BASIS_ENACTED_AMENDMENT_CITATION,
            present=bool(effects),
            coverage=coverage,
            works_scanned=tuple(scanned),
            works_with_citation=tuple(cited),
            effects=tuple(effects),
            residuals=tuple(residuals),
            limits=domain.HE_EFFECT_LIMITS,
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

        Streams ``content_blobs`` in content-hash order and emits active rows
        until ``max_hits`` new hits are produced or the tables end. The blob
        scan is not capped separately from emitted hits: a cursor that skipped
        the first page continues into later matching blobs. ``scan_complete``
        is false whenever that scan stopped early, so a short page is not a
        finished corpus (CONSULT_QUERIES.md Q9). ``skip`` resumes past
        already-emitted hits. Undecodable ``content_json`` raises
        :class:`ContentBlobUndecodable` instead of scanning as empty text.
        """
        needle = q.strip().lower()
        hits: list[SearchHit] = []
        works_hit: set[str] = set()
        works_inspected = 0
        bytes_inspected = 0
        total_found = 0
        scan_stopped = False
        for work in self._served(jurisdiction=jurisdiction):
            works_inspected += 1
            conn = self._open(work.path)
            try:
                blob_rows = conn.execute(
                    "SELECT content_hash, content_json FROM content_blobs ORDER BY content_hash"
                )
                for row in blob_rows:
                    if len(hits) >= max_hits:
                        scan_stopped = True
                        break
                    blob = row["content_json"]
                    if blob is not None:
                        bytes_inspected += len(blob)
                    text = _extract_blob_text(_decode_content_blob(row["content_hash"], blob)) if blob is not None else ""
                    if needle not in text.lower():
                        continue
                    active_rows = conn.execute(
                        "SELECT date, address FROM active_at WHERE content_hash = ? "
                        "ORDER BY date, address",
                        (row["content_hash"],),
                    )
                    for ar in active_rows:
                        if len(hits) >= max_hits:
                            scan_stopped = True
                            break
                        total_found += 1
                        if total_found <= skip:
                            continue
                        hits.append(
                            SearchHit(
                                work_id=work.statute_id,
                                date=ar["date"],
                                address=ar["address"],
                                snippet=_snippet(text, needle),
                            )
                        )
                        works_hit.add(work.statute_id)
                    if scan_stopped:
                        break
            finally:
                conn.close()
            if scan_stopped:
                break
        scan_complete = not scan_stopped
        has_more = not scan_complete or total_found > skip + len(hits)
        return tuple(hits), tuple(sorted(works_hit)), works_inspected, bytes_inspected, scan_complete, has_more

    def events(
        self,
        *,
        jurisdiction: str,
        since_date: str | None,
        index: int,
        limit: int,
        release_id: str,
    ) -> tuple[tuple[Event, ...], int, bool]:
        identity = self._events_page(release_id, jurisdiction, since_date)
        window = identity[index : index + limit]
        next_index = index + len(window)
        return tuple(window), next_index, next_index < len(identity)

    def _events_page(self, release_id: str, jurisdiction: str, since_date: str | None) -> tuple[Event, ...]:
        key = (release_id, jurisdiction, since_date or "")
        with self._events_lock:
            cached = self._events_identity.get(key)
            if cached is not None:
                self._events_identity.move_to_end(key)
                return cached
        loaded = self._load_events(jurisdiction, since_date)
        with self._events_lock:
            cached = self._events_identity.get(key)
            if cached is not None:
                self._events_identity.move_to_end(key)
                return cached
            self._events_identity[key] = loaded
            while len(self._events_identity) > self._events_identity_max:
                self._events_identity.popitem(last=False)
            return loaded

    def _load_events(self, jurisdiction: str, since_date: str | None) -> tuple[Event, ...]:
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
        # Stable: date, then work, then address text. Equal keys keep load order.
        events.sort(key=lambda e: (e.date, e.work_id, e.target_address))
        return tuple(events)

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
        residuals: list[ExportReadResidual] = []
        for work in self._served(jurisdiction="fi"):
            meta = self._file_meta(work.path)
            if meta is None:
                residuals.append(
                    ExportReadResidual(
                        export_id=work.export_id,
                        rule_id=ExportUnreadable.rule_id,
                        detail=(
                            f"transition export {work.export_id} could not be stat'd or digested "
                            f"({work.path.name})"
                        ),
                        work_id=work.statute_id,
                    )
                )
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
        return ExportsResult(
            artifacts=tuple(sorted(artifacts, key=lambda a: a.work_id)),
            residuals=tuple(sorted(residuals, key=lambda item: item.export_id)),
        )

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
        with self._export_meta_lock:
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
        stored = (st.st_mtime_ns, size, digest.hexdigest())
        with self._export_meta_lock:
            cached = self._export_meta_cache.get(key)
            if cached is not None:
                return cached
            if len(self._export_meta_cache) >= self._export_meta_cache_max:
                self._export_meta_cache.clear()
            self._export_meta_cache[key] = stored
            return stored


def _derivation_residual_detail(raw: object) -> str:
    """Text of one SQLite derivation residual. Never a silent empty string."""
    if not isinstance(raw, str) or not raw:
        return f"undecodable residual_json ({type(raw).__name__})"
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return f"undecodable residual_json: {raw[:300]}"
    if isinstance(payload, dict):
        detail = payload.get("detail")
        if isinstance(detail, str) and detail:
            return detail
        if isinstance(detail, str):
            return "(no detail)"
    return raw[:300]


def _like_literal(value: str) -> str:
    """Escape ``\\``, ``%``, and ``_`` so a caller address is a LIKE literal."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _like_subtree_pattern(address: str) -> str:
    """Prefix pattern for descendant addresses. The address itself is literal."""
    return _like_literal(address) + "/%"


def _structure_node_from_active_address(address: str) -> StructureNode:
    """One outline row from a stored active address, with no invented title.

    ``num`` and ``heading`` stay empty: those strings live on the display
    scaffold, not on ``active_at``. Kind and label are the address's own
    last ``kind:label`` segment.
    """
    segment = address.rsplit("/", 1)[-1]
    kind, separator, label = segment.partition(":")
    if separator == "":
        kind, label = "", segment
    return StructureNode(address=address, kind=kind, label=label, num="", heading="")


def _ir_blob_text(root: IRNode) -> str:
    parts: list[str] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.text:
            parts.append(node.text)
        stack.extend(reversed(node.children))
    return " ".join(parts)


def _decode_content_blob(content_hash: str, raw: bytes | str) -> IRNode:
    """Admit one blob against the existing restricted structural-hash codec."""
    try:
        node = irnode_from_dict(json.loads(raw))
    except (ValueError, TypeError) as exc:
        raise ContentBlobUndecodable(f"{content_hash}: {exc}") from exc
    stack = [node]
    while stack:
        current = stack.pop()
        check_structural_hash_field_domain(current)
        stack.extend(current.children)
    if structural_subtree_hash(node) != content_hash:
        raise TransitionGraphProjectionError("transition_graph.content_blob_hash_mismatch", content_hash)
    return node


def _extract_blob_text(root: IRNode) -> str:
    """Search projection of an already admitted blob, in stored order."""
    parts: list[str] = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.text and node.text.strip():
            parts.append(node.text)
        stack.extend(reversed(node.children))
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


class _RegimeGraphReader:
    """Read-only catalog/query adapter for namespaced family graph exports."""

    _LEGACY_EFFECTS = frozenset(
        {
            "savings_rule",
            "legacy_effect_conversion",
            "delegated_instrument_continuation",
            "permit_continuation",
            "decision_continuation",
            "pending_proceeding_continuation",
            "application_to_old_facts",
        }
    )

    def __init__(self, directory: Path) -> None:
        import sqlite3

        self._sqlite3 = sqlite3
        try:
            self._directory = directory.resolve(strict=True)
        except OSError as exc:
            raise TransitionGraphCatalogError(f"transition artifact directory is unavailable: {directory}") from exc
        if not self._directory.is_dir():
            raise TransitionGraphCatalogError(f"transition artifact path is not a directory: {directory}")
        artifacts = self._load_catalog()
        self._artifacts = tuple(sorted(artifacts, key=lambda artifact: artifact.regime_id))
        self._by_id = {artifact.regime_id: artifact for artifact in artifacts}
        self._by_export_id = {artifact.export_id: artifact for artifact in artifacts}

    def _load_catalog(self) -> list[_RegimeGraphArtifact]:
        artifacts: list[_RegimeGraphArtifact] = []
        owners: dict[str, str] = {}
        export_owners: dict[str, str] = {}
        try:
            database_candidates = sorted(
                (entry for entry in self._directory.iterdir() if entry.suffix == ".db"),
                key=lambda entry: entry.name,
            )
            json_candidates = sorted(
                (entry for entry in self._directory.iterdir() if entry.suffix == ".json"),
                key=lambda entry: entry.name,
            )
        except OSError as exc:
            raise TransitionGraphCatalogError(
                f"cannot enumerate regime artifacts: {self._directory}"
            ) from exc
        for candidate in database_candidates:
            conn: Any | None = None
            try:
                path = candidate.resolve(strict=True)
                path.relative_to(self._directory)
                conn = self._connect_path(path)
                conn.row_factory = self._sqlite3.Row
                meta = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM meta")}
                schema = _json_meta(meta.get("schema_version") or meta.get("schema"))
            except ValueError as exc:
                raise TransitionGraphCatalogError(
                    f"regime artifact escapes configured directory: {candidate.name}"
                ) from exc
            except OSError as exc:
                if conn is not None:
                    conn.close()
                raise TransitionGraphCatalogError(
                    f"regime artifact path is unavailable: {candidate.name}"
                ) from exc
            except self._sqlite3.Error as exc:
                if conn is not None:
                    conn.close()
                raise TransitionGraphCatalogError(
                    f"regime artifact is not a readable SQLite database: {candidate.name}"
                ) from exc
            if schema not in _FAMILY_GRAPH_SCHEMAS:
                if conn is not None:
                    conn.close()
                continue
            try:
                regime_id = self._meta_required(meta, "family_id", candidate.name)
                title = self._meta_optional_text(meta, "title") or regime_id
                jurisdiction = self._meta_required(meta, "jurisdiction", candidate.name)
                language = self._meta_required(meta, "lang", candidate.name)
                aliases, segment_ids = self._validate_family_db(
                    conn, meta=meta, regime_id=regime_id, name=candidate.name
                )
            finally:
                if conn is not None:
                    conn.close()
            size_bytes, sha256, mtime_ns = self._artifact_file_meta(path, candidate.name)
            self._append_artifact(
                artifacts,
                owners,
                export_owners,
                _RegimeGraphArtifact(
                    regime_id=regime_id, title=title,
                    jurisdiction=jurisdiction, language=language,
                    schema=str(schema),
                    export_id=_regime_export_id(regime_id), path=path,
                    kind="statute_family_graph", media_type="application/x-sqlite3",
                    aliases=aliases, segment_ids=segment_ids,
                    default_segment_id=segment_ids[0],
                    size_bytes=size_bytes, sha256=sha256, mtime_ns=mtime_ns,
                ),
                candidate.name,
            )
        for candidate in json_candidates:
            try:
                path = candidate.resolve(strict=True)
                path.relative_to(self._directory)
            except ValueError as exc:
                raise TransitionGraphCatalogError(
                    f"regime artifact escapes configured directory: {candidate.name}"
                ) from exc
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                # JSON manifests and unrelated sidecars share this directory.
                # The exporter convention ``*.regime.json`` declares ownership
                # even when bytes are malformed; fail that case loudly.
                if candidate.name.endswith(".regime.json"):
                    raise TransitionGraphCatalogError(
                        f"declared regime JSON artifact is unreadable: {candidate.name}"
                    ) from exc
                continue
            if not isinstance(raw, Mapping) or raw.get("schema") != REGIME_GRAPH_SCHEMA:
                continue
            try:
                graph = read_regime_artifact(path)
            except RegimeValidationError as exc:
                raise TransitionGraphCatalogError(
                    f"invalid regime graph {candidate.name}: {exc}"
                ) from exc
            jurisdictions = {work.jurisdiction for work in graph.works}
            languages = {work.language for work in graph.works}
            if len(jurisdictions) != 1 or len(languages) != 1:
                raise TransitionGraphCatalogError(
                    f"regime graph {candidate.name} must use one jurisdiction and language"
                )
            aliases = tuple(sorted({alias for work in graph.works for alias in work.aliases}))
            segment_ids = tuple(work.work_id for work in graph.works)
            size_bytes, sha256, mtime_ns = self._artifact_file_meta(path, candidate.name)
            self._append_artifact(
                artifacts,
                owners,
                export_owners,
                _RegimeGraphArtifact(
                    regime_id=graph.regime_id, title=graph.title,
                    jurisdiction=next(iter(jurisdictions)), language=next(iter(languages)),
                    schema=REGIME_GRAPH_SCHEMA,
                    export_id=_regime_export_id(graph.regime_id), path=path,
                    kind="regime_graph", media_type="application/json",
                    aliases=aliases, segment_ids=segment_ids,
                    default_segment_id=segment_ids[0],
                    size_bytes=size_bytes, sha256=sha256, mtime_ns=mtime_ns,
                    graph=graph,
                ),
                candidate.name,
            )
        return artifacts

    @staticmethod
    def _append_artifact(
        artifacts: list[_RegimeGraphArtifact],
        owners: dict[str, str],
        export_owners: dict[str, str],
        artifact: _RegimeGraphArtifact,
        name: str,
    ) -> None:
        if artifact.regime_id in owners:
            raise TransitionGraphCatalogError(
                f"duplicate regime_id {artifact.regime_id!r} in {owners[artifact.regime_id]} and {name}"
            )
        if artifact.export_id in export_owners:
            raise TransitionGraphCatalogError(
                f"duplicate regime export id {artifact.export_id!r} in "
                f"{export_owners[artifact.export_id]} and {name}"
            )
        owners[artifact.regime_id] = name
        export_owners[artifact.export_id] = name
        artifacts.append(artifact)

    def _connect_path(self, path: Path) -> Any:
        return self._sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)

    @staticmethod
    def _artifact_file_meta(path: Path, name: str) -> tuple[int, str, int]:
        try:
            stat = path.stat()
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
        except OSError as exc:
            raise TransitionGraphCatalogError(
                f"regime artifact is unreadable: {name}"
            ) from exc
        return stat.st_size, digest.hexdigest(), stat.st_mtime_ns

    @staticmethod
    def _meta_optional_text(meta: Mapping[str, object], key: str) -> str | None:
        value = _json_meta(meta.get(key))
        return value.strip() if isinstance(value, str) and value.strip() else None

    def _meta_required(self, meta: Mapping[str, object], key: str, name: str) -> str:
        value = self._meta_optional_text(meta, key)
        if value is None:
            raise TransitionGraphCatalogError(f"regime artifact {name} missing meta.{key}")
        return value

    def _validate_family_db(
        self,
        conn: Any,
        *,
        meta: Mapping[str, object],
        regime_id: str,
        name: str,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        schema = _json_meta(meta.get("schema_version") or meta.get("schema"))
        if schema not in _FAMILY_GRAPH_SCHEMAS:
            raise TransitionGraphCatalogError(
                f"regime artifact {name} has unsupported family schema {schema!r}"
            )
        required_tables = {
            "family_segments",
            "family_boundaries",
            "family_boundary_effects",
            "family_matches",
        }
        if schema == _FAMILY_GRAPH_SCHEMA_V2:
            required_tables.update(
                {
                    "segment_derivation_edges",
                    "segment_derivation_assessments",
                    "segment_derivation_residuals",
                }
            )
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        missing = sorted(required_tables - tables)
        if missing:
            raise TransitionGraphCatalogError(
                f"regime artifact {name} missing required tables: {', '.join(missing)}"
            )
        statute_id = self._meta_optional_text(meta, "statute_id")
        if statute_id != regime_id:
            raise TransitionGraphCatalogError(
                f"regime artifact {name} meta.statute_id must equal meta.family_id"
            )
        aliases_raw = _json_meta(meta.get("family_aliases"))
        if not isinstance(aliases_raw, list) or any(
            not isinstance(alias, str) or not alias.strip() for alias in aliases_raw
        ):
            raise TransitionGraphCatalogError(
                f"regime artifact {name} meta.family_aliases must be a text array"
            )
        if len(set(aliases_raw)) != len(aliases_raw):
            raise TransitionGraphCatalogError(
                f"regime artifact {name} meta.family_aliases contains duplicates"
            )
        segment_rows = conn.execute(
            "SELECT segment_id, ordinal, work_id, effective_from, effective_to "
            "FROM family_segments ORDER BY ordinal, segment_id"
        ).fetchall()
        if not segment_rows:
            raise TransitionGraphCatalogError(f"regime artifact {name} family_segments is empty")
        segment_ids = tuple(row["segment_id"] for row in segment_rows)
        work_ids = tuple(row["work_id"] for row in segment_rows)
        if any(not isinstance(value, str) or not value.strip() for value in (*segment_ids, *work_ids)):
            raise TransitionGraphCatalogError(
                f"regime artifact {name} has an empty segment_id or work_id"
            )
        if len(set(segment_ids)) != len(segment_ids) or len(set(work_ids)) != len(work_ids):
            raise TransitionGraphCatalogError(
                f"regime artifact {name} segment and work ids must be unique"
            )
        if tuple(row["ordinal"] for row in segment_rows) != tuple(range(len(segment_rows))):
            raise TransitionGraphCatalogError(
                f"regime artifact {name} segment ordinals must be contiguous from zero"
            )
        declared_segments = _json_meta(meta.get("family_segments"))
        if not isinstance(declared_segments, list) or tuple(declared_segments) != segment_ids:
            raise TransitionGraphCatalogError(
                f"regime artifact {name} meta.family_segments does not match family_segments"
            )
        for row in segment_rows:
            self._validate_optional_iso_date(row["effective_from"], name, "segment effective_from")
            self._validate_optional_iso_date(row["effective_to"], name, "segment effective_to")

        boundary_rows = conn.execute(
            "SELECT boundary_id, predecessor_segment_id, successor_segment_id, effective_from, "
            "witness_id, rule_id, relation_status, effects_json FROM family_boundaries"
        ).fetchall()
        segment_set = set(segment_ids)
        boundary_ids: set[str] = set()
        boundary_by_id: dict[str, Any] = {}
        for row in boundary_rows:
            boundary_id = row["boundary_id"]
            if not isinstance(boundary_id, str) or not boundary_id.strip():
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} has an empty boundary_id"
                )
            if boundary_id in boundary_ids:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} has duplicate boundary {boundary_id!r}"
                )
            boundary_ids.add(boundary_id)
            boundary_by_id[boundary_id] = row
            if row["predecessor_segment_id"] not in segment_set or row["successor_segment_id"] not in segment_set:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} references an unknown segment"
                )
            self._validate_required_iso_date(row["effective_from"], name, "boundary effective_from")
            if row["relation_status"] != "accepted":
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} is not accepted"
                )
            if not row["witness_id"] or not row["rule_id"]:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} lacks witness/rule evidence"
                )
            declared = _json_meta(row["effects_json"])
            if not isinstance(declared, list) or any(
                not isinstance(effect, str) or effect not in {item.value for item in FamilyTransitionEffect}
                for effect in declared
            ):
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} has invalid effects_json"
                )
            if len(set(declared)) != len(declared):
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} declares duplicate effects"
                )

        effect_rows = conn.execute(
            "SELECT boundary_id, effect, witness_id, rule_id, scope, effective_until "
            "FROM family_boundary_effects"
        ).fetchall()
        observed: dict[str, set[str]] = {boundary_id: set() for boundary_id in boundary_ids}
        for row in effect_rows:
            boundary_id = row["boundary_id"]
            if boundary_id not in boundary_ids:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} effect references unknown boundary {boundary_id!r}"
                )
            effect = row["effect"]
            if not isinstance(effect, str) or effect not in {item.value for item in FamilyTransitionEffect}:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} has unknown effect {effect!r}"
                )
            if not row["witness_id"] or not row["rule_id"] or not isinstance(row["scope"], str):
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} effect lacks evidence or scope"
                )
            until = self._validate_optional_iso_date(
                row["effective_until"], name, "effect effective_until"
            )
            boundary_date = dt.date.fromisoformat(boundary_by_id[boundary_id]["effective_from"])
            if until is not None and until <= boundary_date:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} effect interval is not increasing"
                )
            observed[boundary_id].add(effect)
        for boundary_id, row in boundary_by_id.items():
            declared = set(cast(list[str], _json_meta(row["effects_json"])))
            if observed[boundary_id] != declared:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} boundary {boundary_id!r} effect evidence does not match effects_json"
                )

        for row in conn.execute(
            "SELECT boundary_id, evidence_json, candidates_json FROM family_matches"
        ):
            if row["boundary_id"] not in boundary_ids:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} correspondence references unknown boundary {row['boundary_id']!r}"
                )
            evidence = _json_meta(row["evidence_json"])
            candidates = _json_meta(row["candidates_json"])
            if not isinstance(evidence, Mapping) or not isinstance(candidates, list) or any(
                not isinstance(address, str) or not address.strip() for address in candidates
            ):
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} correspondence evidence/candidates JSON is invalid"
                )
        if "family_correspondence_candidates" in tables:
            for row in conn.execute(
                "SELECT boundary_id, score, text_similarity, token_overlap, evidence_json "
                "FROM family_correspondence_candidates"
            ):
                if row["boundary_id"] not in boundary_ids:
                    raise TransitionGraphCatalogError(
                        f"regime artifact {name} candidate references unknown boundary {row['boundary_id']!r}"
                    )
                scores = (row["score"], row["text_similarity"], row["token_overlap"])
                if any(not isinstance(score, (int, float)) or not 0.0 <= score <= 1.0 for score in scores):
                    raise TransitionGraphCatalogError(
                        f"regime artifact {name} candidate score is outside [0, 1]"
                    )
                if not isinstance(_json_meta(row["evidence_json"]), Mapping):
                    raise TransitionGraphCatalogError(
                        f"regime artifact {name} candidate evidence_json is invalid"
                    )
        for segment in segment_rows:
            end = segment["effective_to"]
            if not end:
                continue
            matching = [
                boundary
                for boundary in boundary_rows
                if boundary["predecessor_segment_id"] == segment["segment_id"]
                and boundary["effective_from"] == end
                and "work_repeal" in observed[boundary["boundary_id"]]
            ]
            if not matching:
                raise TransitionGraphCatalogError(
                    f"regime artifact {name} segment {segment['segment_id']!r} closes without witnessed work_repeal"
                )
        return tuple(aliases_raw), segment_ids

    @staticmethod
    def _validate_required_iso_date(value: object, name: str, label: str) -> dt.date:
        if not isinstance(value, str) or not value:
            raise TransitionGraphCatalogError(f"regime artifact {name} {label} must be an ISO date")
        try:
            return dt.date.fromisoformat(value)
        except ValueError as exc:
            raise TransitionGraphCatalogError(
                f"regime artifact {name} {label} must be an ISO date"
            ) from exc

    @classmethod
    def _validate_optional_iso_date(cls, value: object, name: str, label: str) -> dt.date | None:
        if value in (None, ""):
            return None
        return cls._validate_required_iso_date(value, name, label)

    def _artifact(self, regime_id: str) -> _RegimeGraphArtifact:
        artifact = self._by_id.get(regime_id) or self._by_export_id.get(regime_id)
        if artifact is None:
            raise WorkNotFoundError(regime_id, "no catalogued regime artifact")
        return artifact

    def _connect(self, regime_id: str) -> Any:
        artifact = self._artifact(regime_id)
        if artifact.graph is not None:
            raise TransitionGraphCatalogError("JSON regime artifacts do not expose a SQLite connection")
        try:
            stat = artifact.path.stat()
        except OSError as exc:
            raise TransitionGraphCatalogError(
                f"regime artifact disappeared after cataloging: {artifact.path.name}"
            ) from exc
        if stat.st_size != artifact.size_bytes or stat.st_mtime_ns != artifact.mtime_ns:
            raise TransitionGraphCatalogError(
                f"regime artifact changed after release cataloging: {artifact.path.name}"
            )
        conn = self._connect_path(artifact.path)
        conn.row_factory = self._sqlite3.Row
        return conn

    def summaries(self) -> tuple[RegimeSummary, ...]:
        return tuple(self.summary(artifact.regime_id) for artifact in self._artifacts)

    def summary(self, regime_id: str) -> RegimeSummary:
        artifact = self._artifact(regime_id)
        if artifact.graph is not None:
            graph = artifact.graph
            return RegimeSummary(
                regime_id=graph.regime_id,
                title=graph.title,
                jurisdiction=artifact.jurisdiction,
                language=artifact.language,
                schema=artifact.schema,
                export_id=artifact.export_id,
                works=tuple(
                    RegimeWorkSummary(
                        work_id=work.work_id,
                        title=work.title,
                        jurisdiction=work.jurisdiction,
                        language=work.language,
                        artifact=work.artifact,
                        effective_from=work.effective_from.isoformat() if work.effective_from else None,
                        effective_until=work.effective_until.isoformat() if work.effective_until else None,
                        segment_id=work.work_id,
                    )
                    for work in graph.works
                ),
                boundaries=tuple(
                    RegimeBoundarySummary(
                        transition_id=transition.transition_id,
                        predecessor_work_ids=transition.predecessor_work_ids,
                        successor_work_ids=transition.successor_work_ids,
                        effective_from=transition.effective_from.isoformat(),
                        disposition=transition.disposition.value,
                        witness_ids=transition.witness_ids,
                        rule_id=transition.rule_id,
                    )
                    for transition in graph.transitions
                ),
            )
        conn = self._connect(artifact.regime_id)
        try:
            rows = conn.execute(
                "SELECT segment_id, work_id, title, jurisdiction, lang, artifact, effective_from, effective_to "
                "FROM family_segments ORDER BY ordinal, segment_id"
            ).fetchall()
            boundaries = conn.execute(
                "SELECT boundary_id, predecessor_segment_id, successor_segment_id, effective_from, "
                "relation_status, witness_id, rule_id FROM family_boundaries "
                "ORDER BY effective_from, boundary_id"
            ).fetchall()
            segment_work = {
                row["segment_id"]: row["work_id"]
                for row in conn.execute("SELECT segment_id, work_id FROM family_segments")
            }
            works = tuple(
                RegimeWorkSummary(
                    work_id=row["work_id"], title=row["title"],
                    jurisdiction=row["jurisdiction"], language=row["lang"],
                    artifact=row["artifact"], effective_from=row["effective_from"] or None,
                    effective_until=row["effective_to"] or None,
                    segment_id=row["segment_id"],
                )
                for row in rows
            )
            boundary_summaries = tuple(
                RegimeBoundarySummary(
                    transition_id=row["boundary_id"],
                    predecessor_work_ids=(segment_work[row["predecessor_segment_id"]],),
                    successor_work_ids=(segment_work[row["successor_segment_id"]],),
                    effective_from=row["effective_from"],
                    disposition=row["relation_status"],
                    witness_ids=(row["witness_id"],),
                    rule_id=row["rule_id"],
                )
                for row in boundaries
            )
            return RegimeSummary(
                regime_id=artifact.regime_id,
                title=artifact.title,
                jurisdiction=artifact.jurisdiction,
                language=artifact.language,
                schema=artifact.schema,
                export_id=artifact.export_id,
                works=works,
                boundaries=boundary_summaries,
            )
        finally:
            conn.close()

    def transitions(self, regime_id: str) -> RegimeTransitionsResult:
        summary = self.summary(regime_id)
        return RegimeTransitionsResult(
            regime_id=summary.regime_id, transitions=summary.boundaries
        )

    def effects(self, regime_id: str) -> RegimeEffectsResult:
        artifact = self._artifact(regime_id)
        if artifact.graph is not None:
            return RegimeEffectsResult(
                regime_id=artifact.regime_id,
                effects=tuple(
                    RegimeEffectSummary(
                        regime_id=artifact.regime_id,
                        transition_id=transition.transition_id,
                        effect_id=effect.effect_id,
                        effect=effect.effect.value,
                        valid_from=effect.valid_from.isoformat(),
                        effective_until=(
                            effect.effective_until.isoformat() if effect.effective_until else None
                        ),
                        disposition=effect.disposition.value,
                        rule_id=effect.rule_id,
                        witness_ids=effect.witness_ids,
                        source_work_ids=tuple(
                            dict.fromkeys(subject.work_id for subject in effect.source_subjects)
                        ),
                        target_work_ids=tuple(
                            dict.fromkeys(subject.work_id for subject in effect.target_subjects)
                        ),
                        scope=effect.scope,
                        source_subjects=tuple(
                            self._subject_summary(subject) for subject in effect.source_subjects
                        ),
                        target_subjects=tuple(
                            self._subject_summary(subject) for subject in effect.target_subjects
                        ),
                        claim_maximum_axis=effect.claim.maximum_axis.value,
                        claim_excluded_axes=tuple(axis.value for axis in effect.claim.excluded_axes),
                        evidence_refs=effect.witness_ids,
                    )
                    for transition in artifact.graph.transitions
                    for effect in transition.effects
                ),
            )
        conn = self._connect(artifact.regime_id)
        try:
            segment_work = {
                row["segment_id"]: row["work_id"]
                for row in conn.execute("SELECT segment_id, work_id FROM family_segments")
            }
            boundary_endpoints = {
                row["boundary_id"]: (
                    segment_work[row["predecessor_segment_id"]],
                    segment_work[row["successor_segment_id"]],
                )
                for row in conn.execute(
                    "SELECT boundary_id, predecessor_segment_id, successor_segment_id FROM family_boundaries"
                )
            }
            rows = conn.execute(
                "SELECT boundary_id, effect_ordinal, effect, effective_until, rule_id, "
                "witness_id, witness_text, source_locator, scope FROM family_boundary_effects "
                "ORDER BY boundary_id, effect_ordinal"
            ).fetchall()
            effects = tuple(
                self._effect_summary(
                    artifact.regime_id,
                    row,
                    boundary_endpoints[row["boundary_id"]],
                    self._boundary_date(conn, row["boundary_id"]),
                )
                for row in rows
            )
            return RegimeEffectsResult(regime_id=artifact.regime_id, effects=effects)
        finally:
            conn.close()

    @staticmethod
    def _subject_summary(subject: ArtifactSubject) -> RegimeSubjectSummary:
        return RegimeSubjectSummary(
            work_id=subject.work_id, role=subject.role, address=subject.address
        )

    @staticmethod
    def _effect_summary(
        regime_id: str,
        row: Any,
        endpoints: tuple[str, str],
        valid_from: str,
    ) -> RegimeEffectSummary:
        predecessor, successor = endpoints
        source = (predecessor,) if row["scope"] == "predecessor_work" else ()
        target = (successor,) if row["scope"] == "successor_work" else ()
        effect = row["effect"]
        return RegimeEffectSummary(
            regime_id=regime_id,
            transition_id=row["boundary_id"],
            effect_id=f"{row['boundary_id']}:effect:{row['effect_ordinal']}",
            effect=effect,
            valid_from=valid_from,
            effective_until=row["effective_until"],
            disposition="accepted_projection",
            rule_id=row["rule_id"],
            witness_ids=(row["witness_id"],),
            # The compact family schema stores endpoint segments and a free
            # text scope, not typed effect subjects.  Do not infer subjects
            # from the effect name; the richer JSON schema exposes those.
            source_work_ids=source,
            target_work_ids=target,
            scope=row["scope"],
            witness_text=row["witness_text"],
            evidence_refs=(row["witness_id"], row["source_locator"]),
        )

    @staticmethod
    def _boundary_date(conn: Any, boundary_id: str) -> str:
        row = conn.execute(
            "SELECT effective_from FROM family_boundaries WHERE boundary_id = ?", (boundary_id,)
        ).fetchone()
        if row is None:
            raise TransitionGraphCatalogError(f"family effect references unknown boundary {boundary_id!r}")
        return row["effective_from"]

    def correspondence(
        self, regime_id: str, *, boundary_id: str | None, limit: int,
    ) -> RegimeCorrespondenceResult:
        if limit < 1 or limit > 1000:
            raise QueryValidationError("regime correspondence limit must be between 1 and 1000")
        artifact = self._artifact(regime_id)
        if artifact.graph is not None:
            if boundary_id and all(
                transition.transition_id != boundary_id for transition in artifact.graph.transitions
            ):
                raise WorkNotFoundError(boundary_id, "no such regime transition")
            rows: list[RegimeCorrespondenceSummary] = []
            accounts: list[RegimeComparisonAccountSummary] = []
            for transition in artifact.graph.transitions:
                if boundary_id is not None and transition.transition_id != boundary_id:
                    continue
                comparison = transition.comparison
                if comparison is None:
                    continue
                predecessor_accounted = (
                    comparison.predecessor_account.observed
                    + comparison.predecessor_account.accepted
                    + comparison.predecessor_account.candidate
                    + comparison.predecessor_account.ambiguous
                    + comparison.predecessor_account.unmapped
                    + comparison.predecessor_account.blocked
                    + comparison.predecessor_account.out_of_scope
                )
                successor_accounted = (
                    comparison.successor_account.observed
                    + comparison.successor_account.accepted
                    + comparison.successor_account.candidate
                    + comparison.successor_account.ambiguous
                    + comparison.successor_account.unmapped
                    + comparison.successor_account.blocked
                    + comparison.successor_account.out_of_scope
                )
                accounts.append(
                    RegimeComparisonAccountSummary(
                        transition_id=transition.transition_id,
                        comparison_profile=comparison.comparison_profile,
                        predecessor_snapshot_date=(
                            comparison.predecessor_snapshot_date.isoformat()
                            if comparison.predecessor_snapshot_date else None
                        ),
                        successor_snapshot_date=(
                            comparison.successor_snapshot_date.isoformat()
                            if comparison.successor_snapshot_date else None
                        ),
                        predecessor_total=comparison.predecessor_account.total,
                        predecessor_accounted=predecessor_accounted,
                        successor_total=comparison.successor_account.total,
                        successor_accounted=successor_accounted,
                    )
                )
                for assertion in comparison.assertions:
                    predecessors = tuple(
                        self._component_subject(component, "predecessor")
                        for component in assertion.predecessor_components
                    )
                    successors = tuple(
                        self._component_subject(component, "successor")
                        for component in assertion.successor_components
                    )
                    basis_scores = {
                        basis.kind: basis.score
                        for basis in assertion.basis_records
                        if basis.score is not None
                    }
                    claim = assertion.claim
                    rows.append(
                        RegimeCorrespondenceSummary(
                            regime_id=artifact.regime_id,
                            boundary_id=transition.transition_id,
                            predecessor_address=(
                                predecessors[0].address if len(predecessors) == 1 else None
                            ),
                            successor_address=(
                                successors[0].address if len(successors) == 1 else None
                            ),
                            status=assertion.disposition,
                            raw_status=assertion.relation_kind,
                            score=assertion.ranking_score,
                            text_similarity=basis_scores.get("text_similarity"),
                            token_overlap=basis_scores.get("token_overlap"),
                            rule_id="",
                            candidate_addresses=tuple(
                                component.address for component in successors
                                if component.address is not None
                            ),
                            predecessor_components=predecessors,
                            successor_components=successors,
                            claim_axis=assertion.claim_axis.value,
                            claim_maximum_axis=(
                                claim.maximum_axis.value if claim is not None else assertion.claim_axis.value
                            ),
                            claim_excluded_axes=(
                                tuple(axis.value for axis in claim.excluded_axes)
                                if claim is not None else ()
                            ),
                            evidence_ids=assertion.evidence_refs,
                        )
                    )
            rows.sort(key=lambda row: (row.boundary_id, row.predecessor_address or "", row.successor_address or ""))
            return RegimeCorrespondenceResult(
                regime_id=artifact.regime_id,
                boundary_id=boundary_id,
                rows=tuple(rows[:limit]),
                accounts=tuple(accounts),
            )
        conn = self._connect(artifact.regime_id)
        try:
            params: list[object] = []
            where = ""
            if boundary_id:
                where = " WHERE boundary_id = ?"
                params.append(boundary_id)
            rows = conn.execute(
                "SELECT boundary_id, predecessor_address, successor_address, status, raw_status, "
                "rule_id, candidates_json FROM family_matches" + where +
                " ORDER BY boundary_id, row_ordinal LIMIT ?",
                (*params, limit),
            ).fetchall()
            import json as _json

            result_rows_list = [
                RegimeCorrespondenceSummary(
                    regime_id=artifact.regime_id,
                    boundary_id=row["boundary_id"],
                    predecessor_address=row["predecessor_address"],
                    successor_address=row["successor_address"],
                    status=row["status"], raw_status=row["raw_status"],
                    score=None, text_similarity=None, token_overlap=None,
                    rule_id=row["rule_id"],
                    candidate_addresses=tuple(_json.loads(row["candidates_json"] or "[]")),
                )
                for row in rows
            ]
            # Ranked textual candidates are a separate observation table.  Do
            # not collapse them into an accepted family match: expose their
            # score components and keep the disposition explicitly candidate.
            candidate_table = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='family_correspondence_candidates'"
            ).fetchone()
            if candidate_table is not None:
                candidate_params: list[object] = []
                candidate_where = ""
                if boundary_id:
                    candidate_where = " WHERE boundary_id = ?"
                    candidate_params.append(boundary_id)
                candidate_rows = conn.execute(
                    "SELECT boundary_id, predecessor_address, successor_address, rank, score, "
                    "text_similarity, token_overlap, rule_id FROM family_correspondence_candidates"
                    + candidate_where + " ORDER BY boundary_id, rank, row_ordinal LIMIT ?",
                    (*candidate_params, limit),
                ).fetchall()
                result_rows_list.extend(
                    RegimeCorrespondenceSummary(
                        regime_id=artifact.regime_id,
                        boundary_id=row["boundary_id"],
                        predecessor_address=row["predecessor_address"],
                        successor_address=row["successor_address"],
                        status="candidate",
                        raw_status="text_correspondence_candidate",
                        score=float(row["score"]),
                        text_similarity=float(row["text_similarity"]),
                        token_overlap=float(row["token_overlap"]),
                        rule_id=row["rule_id"],
                        candidate_addresses=(row["successor_address"],),
                    )
                    for row in candidate_rows
                )
            result_rows_list.sort(
                key=lambda row: (
                    row.boundary_id,
                    0 if row.raw_status != "text_correspondence_candidate" else 1,
                    -(row.score if row.score is not None else -1.0),
                    row.predecessor_address or "",
                    row.successor_address or "",
                )
            )
            return RegimeCorrespondenceResult(
                regime_id=artifact.regime_id, boundary_id=boundary_id,
                rows=tuple(result_rows_list[:limit]),
            )
        finally:
            conn.close()

    def component_lineage(
        self,
        regime_id: str,
        *,
        work_id: str | None,
        address: str | None,
        limit: int,
    ) -> RegimeComponentLineageResult:
        if limit < 1 or limit > 1000:
            raise QueryValidationError("regime component lineage limit must be between 1 and 1000")
        if address is not None and not address.strip():
            raise QueryValidationError("regime component lineage address must be non-empty")
        if work_id is not None and not work_id.strip():
            raise QueryValidationError("regime component lineage work_id must be non-empty")
        artifact = self._artifact(regime_id)
        if artifact.graph is None:
            # Family matches remain available from /correspondence.  They do
            # not carry typed claim axes, so promoting them to lineage here
            # would overstate what the compact SQLite artifact proves.
            return RegimeComponentLineageResult(
                regime_id=artifact.regime_id, work_id=work_id, address=address, rows=()
            )
        rows: list[RegimeComponentLineageSummary] = []
        for transition in artifact.graph.transitions:
            comparison = transition.comparison
            if comparison is not None:
                for assertion in comparison.assertions:
                    predecessors = tuple(
                        self._component_subject(component, "predecessor")
                        for component in assertion.predecessor_components
                    )
                    successors = tuple(
                        self._component_subject(component, "successor")
                        for component in assertion.successor_components
                    )
                    subjects = (*predecessors, *successors)
                    if work_id is not None and all(subject.work_id != work_id for subject in subjects):
                        continue
                    if address is not None and all(subject.address != address for subject in subjects):
                        continue
                    claim = assertion.claim
                    rows.append(
                        RegimeComponentLineageSummary(
                            regime_id=artifact.regime_id,
                            transition_id=transition.transition_id,
                            lineage_id=assertion.assertion_id,
                            relation_kind=assertion.relation_kind,
                            disposition=assertion.disposition,
                            predecessor_components=predecessors,
                            successor_components=successors,
                            claim_maximum_axis=(
                                claim.maximum_axis.value if claim is not None else assertion.claim_axis.value
                            ),
                            claim_excluded_axes=(
                                tuple(axis.value for axis in claim.excluded_axes)
                                if claim is not None else ()
                            ),
                            evidence_ids=assertion.evidence_refs,
                            rule_id="",
                            replay_authorized=False,
                        )
                    )
            for effect in transition.effects:
                predecessors = tuple(
                    self._subject_summary(subject)
                    for subject in effect.source_subjects
                    if subject.address is not None
                )
                successors = tuple(
                    self._subject_summary(subject)
                    for subject in effect.target_subjects
                    if subject.address is not None
                )
                if not predecessors and not successors:
                    continue
                subjects = (*predecessors, *successors)
                if work_id is not None and all(subject.work_id != work_id for subject in subjects):
                    continue
                if address is not None and all(subject.address != address for subject in subjects):
                    continue
                rows.append(
                    RegimeComponentLineageSummary(
                        regime_id=artifact.regime_id,
                        transition_id=transition.transition_id,
                        lineage_id=effect.effect_id,
                        relation_kind=effect.effect.value,
                        disposition=effect.disposition.value,
                        predecessor_components=predecessors,
                        successor_components=successors,
                        claim_maximum_axis=effect.claim.maximum_axis.value,
                        claim_excluded_axes=tuple(
                            axis.value for axis in effect.claim.excluded_axes
                        ),
                        evidence_ids=effect.witness_ids,
                        rule_id=effect.rule_id,
                        replay_authorized=False,
                    )
                )
        rows.sort(key=lambda row: (row.transition_id, row.lineage_id))
        return RegimeComponentLineageResult(
            regime_id=artifact.regime_id,
            work_id=work_id,
            address=address,
            rows=tuple(rows[:limit]),
        )

    @staticmethod
    def _component_subject(
        component: ArtifactComponent, role: str
    ) -> RegimeSubjectSummary:
        return RegimeSubjectSummary(
            work_id=component.work_id, role=role, address=component.address
        )

    def at_date(self, regime_id: str, as_of: str) -> RegimeAtDateResult:
        try:
            date_value = dt.date.fromisoformat(as_of)
        except ValueError as exc:
            raise QueryValidationError("regime as_of must be an ISO date") from exc
        as_of = date_value.isoformat()
        artifact = self._artifact(regime_id)
        if artifact.graph is not None:
            return self._json_at_date(artifact, date_value)
        summary = self.summary(artifact.regime_id)
        primary = tuple(
            work.work_id for work in summary.works
            if (work.effective_from is None or work.effective_from <= as_of)
            and (work.effective_until is None or as_of < work.effective_until)
        )
        effects = self.effects(artifact.regime_id).effects
        active = tuple(
            effect for effect in effects
            if effect.valid_from <= as_of
            and (effect.effective_until is None or as_of < effect.effective_until)
        )
        legacy = sorted({
            work_id
            for effect in active if effect.effect in self._LEGACY_EFFECTS
            for work_id in (*effect.source_work_ids, *effect.target_work_ids)
            if work_id not in primary
        })
        residuals = self._sqlite_derivation_residuals(artifact)
        return RegimeAtDateResult(
            regime_id=artifact.regime_id,
            as_of=as_of,
            primary_work_ids=primary,
            legacy_relevant_work_ids=tuple(legacy),
            active_effect_ids=tuple(effect.effect_id for effect in active),
            residuals=residuals,
        )

    def _json_at_date(
        self, artifact: _RegimeGraphArtifact, as_of: dt.date
    ) -> RegimeAtDateResult:
        graph = artifact.graph
        if graph is None:
            raise TransitionGraphCatalogError("expected a JSON regime graph")
        primary: list[str] = []
        legacy: set[str] = set()
        active_effect_ids: list[str] = []
        residuals = [f"{row.code}: {row.detail}" for row in graph.residuals]
        for work in graph.works:
            all_incoming = tuple(
                transition
                for transition in graph.transitions
                if work.work_id in transition.successor_work_ids
            )
            incoming = tuple(
                transition
                for transition in all_incoming if transition.disposition.authoritative
            )
            start = work.effective_from
            if all_incoming and not incoming:
                residuals.append(
                    f"successor_not_admitted: work {work.work_id} has no authoritative incoming transition"
                )
                continue
            if incoming:
                # Exporters may carry a candidate-derived work effective_from.
                # The witnessed transition is the admissible source for a
                # successor's regime-axis start.
                start = min(transition.effective_from for transition in incoming)
            end = work.effective_until
            repeal_dates = tuple(
                transition.effective_from
                for transition in graph.transitions
                if work.work_id in transition.predecessor_work_ids
                and transition.disposition.authoritative
                and transition.effective_from > (start or dt.date.min)
                and any(
                    effect.effect is FamilyTransitionEffect.WORK_REPEAL
                    and effect.disposition.authoritative
                    and effect.scope.strip() in {
                        "", "predecessor_work", "whole_work", "whole_statute"
                    }
                    and any(
                        subject.work_id == work.work_id and subject.address is None
                        for subject in effect.source_subjects
                    )
                    for effect in transition.effects
                )
            )
            if repeal_dates:
                repeal_date = min(repeal_dates)
                end = repeal_date if end is None else min(end, repeal_date)
            if (start is None or start <= as_of) and (end is None or as_of < end):
                primary.append(work.work_id)
        for transition in graph.transitions:
            if not transition.disposition.authoritative:
                residuals.append(
                    f"transition_not_authoritative: transition {transition.transition_id} "
                    f"has disposition {transition.disposition.value}"
                )
                continue
            if transition.effective_from > as_of:
                continue
            for effect in transition.effects:
                if not effect.disposition.authoritative:
                    continue
                if effect.valid_from <= as_of and (
                    effect.effective_until is None or as_of < effect.effective_until
                ):
                    active_effect_ids.append(effect.effect_id)
                    if effect.effect.value in self._LEGACY_EFFECTS:
                        legacy.update(subject.work_id for subject in effect.source_subjects)
                        legacy.update(subject.work_id for subject in effect.target_subjects)
            if transition.disposition.value != "source_explicit":
                residuals.append(
                    f"transition_reviewed_projection: transition {transition.transition_id} "
                    "admitted as reviewed, not source-explicit"
                )
        legacy.difference_update(primary)
        return RegimeAtDateResult(
            regime_id=artifact.regime_id,
            as_of=as_of.isoformat(),
            primary_work_ids=tuple(primary),
            legacy_relevant_work_ids=tuple(sorted(legacy)),
            active_effect_ids=tuple(sorted(active_effect_ids)),
            residuals=tuple(residuals),
        )

    def _sqlite_derivation_residuals(self, artifact: _RegimeGraphArtifact) -> tuple[str, ...]:
        """Project ``segment_derivation_residuals`` when the catalogued table exists.

        v2 family databases require the table and then must not answer at-date
        with a hard-coded empty residual list. A missing table (v1) stays an
        empty projection. Undecodable ``residual_json`` is still a residual,
        not an empty string.
        """
        conn = self._connect_path(artifact.path)
        conn.row_factory = self._sqlite3.Row
        try:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'segment_derivation_residuals'"
            ).fetchone()
            if exists is None:
                return ()
            rows = conn.execute(
                "SELECT segment_id, residual_id, occurrence_index, kind, residual_json "
                "FROM segment_derivation_residuals "
                "ORDER BY segment_id, occurrence_index, residual_id"
            ).fetchall()
        finally:
            conn.close()
        projected: list[str] = []
        for row in rows:
            projected.append(
                f"{row['segment_id']}#{row['occurrence_index']} {row['kind']}: "
                f"{_derivation_residual_detail(row['residual_json'])}"
            )
        return tuple(projected)

    def exports(self) -> tuple[ExportArtifact, ...]:
        artifacts: list[ExportArtifact] = []
        for artifact in self._artifacts:
            artifacts.append(
                ExportArtifact(
                    export_id=artifact.export_id,
                    kind=artifact.kind,
                    work_id=artifact.regime_id,
                    title=artifact.title,
                    schema=artifact.schema,
                    media_type=artifact.media_type,
                    size_bytes=artifact.size_bytes,
                    sha256=artifact.sha256,
                    download_path=f"/v1/exports/{artifact.export_id}/download",
                    jurisdiction=artifact.jurisdiction,
                    language=artifact.language,
                    aliases=artifact.aliases,
                    segment_ids=artifact.segment_ids,
                    default_segment_id=artifact.default_segment_id,
                )
            )
        return tuple(artifacts)

    def export_path(self, export_id: str) -> Path:
        artifact = self._artifact(export_id)
        try:
            stat = artifact.path.stat()
        except OSError as exc:
            raise TransitionGraphCatalogError(
                f"regime artifact disappeared after cataloging: {artifact.path.name}"
            ) from exc
        if stat.st_size != artifact.size_bytes or stat.st_mtime_ns != artifact.mtime_ns:
            raise TransitionGraphCatalogError(
                f"regime artifact changed after release cataloging: {artifact.path.name}"
            )
        return artifact.path


# ---------------------------------------------------------------------------
# Statute-id / reference helpers (fi)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Bilingual source document reader (best-effort, presentation-only).
# Reads the official current fin/swe statute XML from the corpus archive and
# projects it through the owned IR parse into a hierarchical document tree.
# Never replay authority; address projection is the same class of label
# normalization the transition-graph exporter already uses.
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Jurisdiction-neutral source document reader (best-effort, presentation-only).
# Reads official statute XML from a jurisdiction's archive through the adapter
# (profiles.py) and projects it into a hierarchical document tree keyed by the
# canonical ``address`` plus an optional source-occurrence ``eId`` witness.
# An eId is local to the selected expression; it is not assumed to align
# Finnish and Swedish trees and never grants replay authority.
# ---------------------------------------------------------------------------

# Kinds that are not legal coordinates (no address) in the document tree.
_NO_ADDRESS_KINDS = DOCUMENT_NON_COORDINATE_KINDS


def _scalar_num_heading(node: Any) -> tuple[str, str]:
    """Lift the structural ``num``/``heading`` children into scalar fields."""
    num = ""
    heading = ""
    for child in node.children:
        kind = str(child.kind)
        if kind == "num" and not num:
            num = _flatten_text(child).strip()
        elif kind == "heading" and not heading:
            heading = _flatten_text(child).strip()
    return num, heading


@dataclass(frozen=True, slots=True)
class _DocumentOccurrence:
    """One node selected by the shared address-then-eId walk."""

    node: IRNode
    address: str | None
    annotated: dict[str, Any]


def _annotate_tree(node: IRNode, prefix: str = "") -> dict[str, Any]:
    """Project an IRNode to a jsonable dict with eId + canonical address attached.

    Structural ``num``/``heading`` children are lifted to scalar fields and
    dropped from ``children`` so consumers need no domain knowledge to read a
    node (API_UNIVERSAL_DOCUMENT_SURFACE_PLAN §2.1).
    """
    annotated, _selected = _walk_document(node, prefix, target=None)
    return annotated


def _select_document_occurrence(node: IRNode, target: str) -> _DocumentOccurrence | None:
    """Select one occurrence for node, history, and text reads.

    A canonical address outranks an eId that uses the same string. The last
    matching address wins. The first eId is kept only while no address has
    matched, so the three readers cannot land on different occurrences.
    """

    _annotated, selected = _walk_document(node, "", target=target)
    return selected


def _walk_document(
    node: IRNode,
    prefix: str,
    *,
    target: str | None,
) -> tuple[dict[str, Any], _DocumentOccurrence | None]:
    seen: dict[tuple[str, str, str], int] = {}
    chosen_node: IRNode | None = None
    chosen_address: str | None = None
    chosen_annotated: dict[str, Any] | None = None
    chosen_is_address = False

    def visit(current: IRNode, current_prefix: str) -> dict[str, Any]:
        nonlocal chosen_node, chosen_address, chosen_annotated, chosen_is_address
        kind = str(current.kind)
        label = current.label
        ordinal = document_occurrence_ordinal(current, current_prefix, seen)
        address = document_address(current, current_prefix, ordinal=ordinal)
        out: dict[str, Any] = {"kind": kind, "label": label, "text": current.text}
        eid = current.attrs.get("eId")
        if eid:
            out["eId"] = eid
        if address:
            out["address"] = address
        num, heading = _scalar_num_heading(current)
        if num:
            out["num"] = num
        if heading:
            out["heading"] = heading
        if target is not None:
            # Record before descending so a later address replaces this one.
            # ``out`` gains its children in place after the choice is stored.
            if address == target:
                chosen_node = current
                chosen_address = address
                chosen_annotated = out
                chosen_is_address = True
            elif not chosen_is_address and chosen_node is None:
                if eid is not None and str(eid) == target:
                    chosen_node = current
                    chosen_address = address
                    chosen_annotated = out
        child_prefix = address if address is not None else current_prefix
        children = [
            visit(child, child_prefix)
            for child in current.children
            if str(child.kind) not in ("num", "heading")
        ]
        if children:
            out["children"] = children
        return out

    annotated = visit(node, prefix)
    if chosen_node is None or chosen_annotated is None:
        return annotated, None
    return annotated, _DocumentOccurrence(
        node=chosen_node,
        address=chosen_address,
        annotated=chosen_annotated,
    )


def _is_addressed_document_node(node: Any) -> bool:
    kind = str(node.kind)
    return bool(node.label) and kind not in _NO_ADDRESS_KINDS and kind not in ("num", "heading")


def _append_own_prose(node: Any, parts: list[str]) -> None:
    """Flow prose through unaddressed wrappers and stop at addressed descendants."""

    if node.text and str(node.text).strip():
        parts.append(str(node.text))
    for child in node.children:
        kind = str(child.kind)
        if kind in ("num", "heading"):
            continue
        if _is_addressed_document_node(child):
            continue
        _append_own_prose(child, parts)


def _own_text(node: Any) -> str:
    """Flatten a node's OWN prose, excluding addressed children (separate rows)."""
    parts: list[str] = []
    _append_own_prose(node, parts)
    return " ".join(parts)


def _flat_rows(node: IRNode, prefix: str = "") -> list[FlatDocumentRow]:
    """Depth-first (document-order) rows of every addressed node."""
    rows: list[FlatDocumentRow] = []

    seen: dict[tuple[str, str, str], int] = {}

    def visit(current: IRNode, current_prefix: str) -> None:
        kind = str(current.kind)
        label = current.label
        ordinal = document_occurrence_ordinal(current, current_prefix, seen)
        address = document_address(current, current_prefix, ordinal=ordinal)
        if address:
            if label is None:
                raise AssertionError("invariant violated: label is not None")
            num, heading = _scalar_num_heading(current)
            eid = current.attrs.get("eId")
            rows.append(
                FlatDocumentRow(
                    address=address,
                    kind=kind,
                    label=label,
                    num=num,
                    heading=heading,
                    eId=str(eid) if eid else None,
                    content=_own_text(current),
                )
            )
        child_prefix = address if address is not None else current_prefix
        for child in current.children:
            visit(child, child_prefix)

    visit(node, prefix)
    return rows


def _collect_node_kinds(node: Any, acc: set[str] | None = None) -> set[str]:
    acc = set() if acc is None else acc
    kind = str(node.kind)
    if kind not in _NO_ADDRESS_KINDS and kind not in ("body", "act", "akomaNtoso"):
        acc.add(kind)
    for child in node.children:
        _collect_node_kinds(child, acc)
    return acc


def _flatten_text(node: Any) -> str:
    parts: list[str] = []
    if node.text and node.text.strip():
        parts.append(node.text)
    for child in node.children:
        child_text = _flatten_text(child)
        if child_text:
            parts.append(child_text)
    return " ".join(parts)


def _text_at_selector(node: IRNode, target: str) -> str | None:
    """Flatten the one node selected by the shared address-then-eId walk."""

    selected = _select_document_occurrence(node, target)
    if selected is None:
        return None
    return _flatten_text(selected.node)


def _creation_dates(xml: bytes) -> tuple[str | None, str | None]:
    root = parse_corpus_xml(xml)

    def date_for(name: str) -> str | None:
        el = root.find(f".//{{*}}FRBRdate[@name='{name}']")
        if el is None:
            return None
        value = el.get("date")
        return value if value else None

    return date_for("dateIssued"), date_for("datePublished")


class SourceDocumentReader:
    """Adapter-driven reader of official jurisdiction statute XML."""

    def __init__(
        self,
        adapter: Any,
        *,
        locator_reader: Callable[[str], bytes | None] | None = None,
        archive_locators: Callable[[str], list[str]] | None = None,
        cache_size: int = 16,
    ) -> None:
        self._adapter = adapter
        self._locator_reader = locator_reader or self._default_locator_reader
        self._archive_locators = archive_locators
        self._cache = _RuntimeCache(cache_size)
        self._snapshot_failures: list[SnapshotDiscoveryFailure] = []

    @property
    def snapshot_failures(self) -> tuple[SnapshotDiscoveryFailure, ...]:
        """Boundary failures recorded while discovering optional snapshots."""
        return tuple(self._snapshot_failures)

    def _default_locator_reader(self, locator: str) -> bytes | None:
        from lawvm.corpus_store import get_corpus_store

        return get_corpus_store().read_locator(locator)

    def source_xml(self, engine_id: str, language: str) -> bytes | None:
        locator = self._adapter.source_locator(engine_id, language)
        if locator is None:
            return None
        return self._locator_reader(locator)

    def source_metadata(self, engine_id: str, language: str) -> AknDocumentMetadata:
        """Return the small typed metadata subset needed by AKN projection."""
        xml = self.source_xml(engine_id, language)
        if not xml:
            return AknDocumentMetadata(language=language)
        issued, published = _creation_dates(xml)
        return AknDocumentMetadata(
            language=language,
            date_issued=issued,
            date_published=published,
            source_uri=self._adapter.source_locator(engine_id, language),
        )

    def languages(self, engine_id: str) -> tuple[str, ...]:
        return tuple(
            language
            for language in self._adapter.language_codes()
            if self.source_xml(engine_id, language) is not None
        )

    def tree(self, engine_id: str, language: str, *, release_id: str) -> Any | None:
        # Same release identity as provision_runtime_cache_key (release|engine,
        # plus an influence root only when that runtime carries one). This
        # tree is an expression, so the language stays in the key. A miss is
        # not stored: the next call must see a statute that has since appeared.
        key = f"{release_id}|{engine_id}|{language}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        xml = self.source_xml(engine_id, language)
        if not xml:
            return None
        tree = self._adapter.parse_document(xml, language)
        if tree is None:
            return None
        self._cache.put(key, tree)
        return tree

    def enactment_dates(self, engine_id: str) -> tuple[str | None, str | None]:
        xml = self.source_xml(engine_id, self._adapter.default_language)
        if not xml:
            return (None, None)
        return _creation_dates(xml)

    def snapshots(self, engine_id: str) -> tuple[SnapshotInfo, ...]:
        prefix = self._adapter.snapshot_locator_prefix(engine_id)
        if prefix is None:
            return ()
        if self._archive_locators is not None:
            locators = self._archive_locators(prefix)
        else:
            try:
                from lawvm.finland.corpus import list_cached_consolidated_locators
                from lawvm.corpus_store import get_corpus_store

                store = get_corpus_store()
                locators = list_cached_consolidated_locators(store, engine_id)
            except (NameError, TypeError, AttributeError):
                raise
            except Exception as exc:
                failure = SnapshotDiscoveryFailure(
                    engine_id=engine_id,
                    locator_prefix=prefix,
                    detail=f"{type(exc).__name__}: {exc}",
                )
                self._snapshot_failures.append(failure)
                raise SnapshotDiscoveryError(failure) from exc
        snapshots: list[SnapshotInfo] = []
        for locator in sorted(locators):
            parsed = self._adapter.parse_snapshot_locator(locator)
            if parsed is None:
                continue
            language, snapshot_id, date = parsed
            snapshots.append(SnapshotInfo(id=snapshot_id, language=language, date=date))
        return tuple(sorted(snapshots, key=lambda s: (s.language, s.id)))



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
    except (ValueError, TypeError):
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
    except (ValueError, TypeError):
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

StateResolver = Callable[[str, str, str, str, str, str | None, bool], Mapping[str, object]]
CorpusPresentCheck = Callable[[str], bool]


def provision_runtime_cache_key(
    release_id: str,
    engine_id: str,
    *,
    influence_account_root: str | None = None,
) -> str:
    """LRU key for a provision-state runtime.

    The public compile never supplies a checked history input, so the default
    key stays ``release|engine``. An influence root is appended only when a
    runtime actually carries compile-produced influence, so two accounts cannot
    share a clean default entry.
    """

    key = f"{release_id}|{engine_id}"
    if influence_account_root:
        return f"{key}|influence:{influence_account_root}"
    return key


# Omitted territory only. A real territory is prefixed so it cannot equal this
# token, including a caller that passes the token text or ``"*"`` or ``""``.
_PIT_TERRITORY_OMITTED = "\x1fomitted"


def _pit_territory_cache_token(territory: str | None) -> str:
    if territory is None:
        return _PIT_TERRITORY_OMITTED
    escaped = territory.replace("\\", "\\\\").replace("\x1f", "\\x1f")
    return "territory:" + escaped


def pit_materialization_cache_key(
    *,
    release_id: str,
    jurisdiction: str,
    language: str,
    engine: str,
    as_of: str,
    query_type: str,
    territory: str | None,
    influence_account_root: str | None = None,
) -> str:
    """LRU key for one PIT rematerialization.

    Absent influence keeps the historical selector key. Present influence is
    part of the key so equal timelines with different required-effect influence
    cannot collapse to the same clean cached result.
    """

    key = "|".join(
        (
            release_id,
            jurisdiction,
            language,
            engine,
            as_of,
            query_type,
            _pit_territory_cache_token(territory),
        )
    )
    if influence_account_root:
        return f"{key}|influence:{influence_account_root}"
    return key


@dataclass(frozen=True, slots=True)
class LocalServiceConfig:
    transition_dir: Path | None = None
    # CONSULT_QUERIES.md Q11: N is a maximum, not a reservation; tuned from
    # measured per-runtime RSS / cache-hit data.
    runtime_cache_size: int = 50
    # Replay materializations are also bounded.  They are keyed by statute,
    # PIT date, query type, and territory so concurrent requests for the same
    # expensive state single-flight instead of replaying it repeatedly.
    pit_cache_size: int = 50
    release: ReleaseIdentity | None = None


class LocalService:
    """In-process implementation over the real seams."""

    def __init__(
        self,
        config: LocalServiceConfig | None = None,
        *,
        state_resolver: StateResolver | None = None,
        corpus_present: CorpusPresentCheck | None = None,
        source_reader: SourceDocumentReader | None = None,
    ) -> None:
        self._config = config or LocalServiceConfig()
        self._release = self._config.release or default_release()
        self._runtime_cache = _RuntimeCache(self._config.runtime_cache_size)
        self._pit_cache = _RuntimeCache(self._config.pit_cache_size)
        self._reader = (
            _TransitionGraphReader(self._config.transition_dir) if self._config.transition_dir is not None else None
        )
        self._regime_reader = (
            _RegimeGraphReader(self._config.transition_dir)
            if self._config.transition_dir is not None
            else None
        )
        self._state_resolver = state_resolver or self._default_state_resolver
        self._corpus_present = corpus_present or self._default_corpus_present
        # Q11: a global slot serializes cold compiles across different statutes
        # so concurrent cold-replay memory peaks stay bounded.
        import threading

        self._cold_compile_slot = threading.Semaphore(1)
        self._uses_local_archive = source_reader is None and self._config.release is None
        self._source_default = source_reader or SourceDocumentReader(adapter_for("fi"))
        self._source_by_jurisdiction: dict[str, SourceDocumentReader] = {"fi": self._source_default}

    def _source_for(self, jurisdiction: str) -> SourceDocumentReader:
        adapter = adapter_for(jurisdiction)
        reader = self._source_by_jurisdiction.get(jurisdiction)
        if reader is None:
            reader = SourceDocumentReader(adapter)
            self._source_by_jurisdiction[jurisdiction] = reader
        return reader

    def _adapter(self, jurisdiction: str) -> JurisdictionAdapter:
        return adapter_for(jurisdiction)

    def _served_jurisdiction(self, jurisdiction: str) -> str | None:
        """Adapter jurisdiction that this process can serve, or None to withhold."""

        try:
            return self._adapter(jurisdiction).jurisdiction
        except UnsupportedJurisdictionError:
            return None

    def _graph_serves(self, statute_id: str, jurisdiction: str) -> bool:
        """True when the catalogued graph's jurisdiction is the one requested."""

        if self._reader is None:
            return False
        served = self._served_jurisdiction(jurisdiction)
        if served is None:
            return False
        artifact = self._reader._artifact(statute_id)
        return artifact is not None and artifact.jurisdiction == served

    def _require_served_graph(self, statute_id: str, jurisdiction: str) -> None:
        """Reject a request whose graph would be a different jurisdiction's."""

        if not self._graph_serves(statute_id, jurisdiction):
            raise WorkNotFoundError(
                statute_id,
                f"no transition graph is served for jurisdiction {jurisdiction.strip().lower()!r}",
            )

    def healthz(self) -> Readiness:
        return Readiness(ok=True, checks=(("process", "ok"),))

    def readyz(self) -> Readiness:
        checks: list[tuple[str, str]] = [("release", "ok" if self._release else "missing")]
        checks.append(("transition_dir", "configured" if self._reader is not None else "not_configured"))
        checks.append(("state_runtime", "available"))
        checks.append(("runtime_cache", f"{self._runtime_cache.size}/{self._runtime_cache.capacity}"))
        checks.append(("pit_cache", f"{self._pit_cache.size}/{self._pit_cache.capacity}"))
        return Readiness(ok=True, checks=tuple(checks))

    def capabilities(self) -> CapabilitiesResult:
        jurisdictions = supported_jurisdictions()
        languages = tuple(
            sorted({lang for j in jurisdictions for lang in adapter_for(j).language_codes()})
        )
        return CapabilitiesResult(
            api_version="v1",
            jurisdictions=jurisdictions,
            languages=languages,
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
                ("document_source", domain.MATURITY_PREVIEW),
                ("document_pit", domain.MATURITY_PREVIEW),
                ("document_flat", domain.MATURITY_PREVIEW),
                ("document_node", domain.MATURITY_PREVIEW),
                ("provision_text", domain.MATURITY_PREVIEW),
                ("provision_history", domain.MATURITY_PREVIEW),
                ("work_versions", domain.MATURITY_PREVIEW),
                ("akn_source", domain.MATURITY_PREVIEW),
                ("akn_pit", domain.MATURITY_PREVIEW),
                ("source", domain.MATURITY_PREVIEW),
                ("effects", domain.MATURITY_PREVIEW),
            ("effects_by_proposal_citation", domain.MATURITY_PREVIEW),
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
        if query.jurisdiction != "fi":
            from lawvm.provision_state_response import unsupported_jurisdiction_payload

            payload = unsupported_jurisdiction_payload(
                jurisdiction=query.jurisdiction,
                statute_id=engine_id,
                provision=query.provision,
                as_of=query.as_of,
                query_type=query.query_type,
            )
            return StateResult(query=query, release=self._release, payload=payload)
        if not self._corpus_has(engine_id):
            raise WorkNotFoundError(engine_id, "source/oracle not present in the local corpus")
        payload = self._legal_state_payload(
            statute_id=domain_statute_canonical(query.statute_id),
            provision=query.provision,
            as_of=query.as_of,
            jurisdiction=query.jurisdiction,
            query_type=query.query_type,
            territory=query.territory,
            include_ir=query.include_ir,
        )
        return StateResult(query=query, release=self._release, payload=payload)

    def timeline(self, query: TimelineQuery) -> TimelineResult | Any:
        if self._reader is None:
            raise WorkNotFoundError(query.statute_id, "transition_dir not configured")
        self._require_served_graph(query.statute_id, query.jurisdiction)
        result = self._reader.provision_timeline(query.statute_id, query.provision)
        if query.detail == domain.DETAIL_STANDARD:
            return result
        data, provided, note = project_detail("timeline", result, query.detail)
        return _projected_detail("timeline", data, provided, note)

    def work(self, statute_id: str, jurisdiction: str) -> WorkSummary | None:
        if self._reader is None:
            return None
        adapter = self._adapter(jurisdiction)
        canonical = adapter.canonical_work_id(statute_id)
        try:
            summary = self._reader.work_summary(canonical)
        except WorkNotFoundError:
            return None
        engine = adapter.engine_work_id(statute_id)
        languages = self._source_for(jurisdiction).languages(engine)
        return replace(summary, languages=languages)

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
        language = normalize_language(language)
        as_of, query_type, territory = self._normalize_pit_selector(as_of, query_type, territory)
        adapter = self._adapter(jurisdiction)
        if language not in adapter.language_codes():
            raise QueryValidationError(f"language {language!r} is not supported for jurisdiction {jurisdiction!r}")
        canonical = adapter.canonical_work_id(work_id)
        engine = adapter.engine_work_id(work_id)
        if not self._expression_present(engine, jurisdiction, language):
            raise WorkNotFoundError(canonical, f"no {language} source XML in the archive")
        self._require_dated_language(jurisdiction, language, as_of)
        admitted = self._admitted_statute(
            canonical, jurisdiction=jurisdiction, instant=as_of, query_type=query_type, territory=territory
        )
        if admitted is None:
            return DocumentResult(
                work_id=canonical,
                jurisdiction=jurisdiction,
                language=language,
                title="",
                node_kinds=(),
                tree=empty_legal_tree(),
                source=legal_source(False),
                best_effort=False,
                as_of=as_of,
                query_type=query_type,
                territory=territory,
                available=False,
            )
        return DocumentResult(
            work_id=canonical,
            jurisdiction=jurisdiction,
            language=language,
            title=admitted.title,
            node_kinds=tuple(sorted(_collect_node_kinds(admitted.body))),
            tree=self._document_tree(admitted),
            source=legal_source(True),
            best_effort=False,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            available=True,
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
    ) -> DocumentNodeResult:
        language = normalize_language(language)
        as_of, query_type, territory = self._normalize_pit_selector(as_of, query_type, territory)
        adapter = self._adapter(jurisdiction)
        if language not in adapter.language_codes():
            raise QueryValidationError(f"language {language!r} is not supported for jurisdiction {jurisdiction!r}")
        canonical = adapter.canonical_work_id(work_id)
        engine = adapter.engine_work_id(work_id)
        if not self._expression_present(engine, jurisdiction, language):
            raise WorkNotFoundError(canonical, f"no {language} source XML in the archive")
        self._require_dated_language(jurisdiction, language, as_of)
        admitted = self._admitted_statute(
            canonical, jurisdiction=jurisdiction, instant=as_of, query_type=query_type, territory=territory
        )
        if admitted is None:
            return DocumentNodeResult(
                work_id=canonical,
                jurisdiction=jurisdiction,
                language=language,
                address=address,
                found=False,
                node=None,
                source=legal_source(False),
                as_of=as_of,
                query_type=query_type,
                territory=territory,
                available=False,
            )
        selected = _select_document_occurrence(admitted.body, address)
        return DocumentNodeResult(
            work_id=canonical,
            jurisdiction=jurisdiction,
            language=language,
            address=address,
            found=selected is not None,
            node=dict(selected.annotated) if selected is not None else None,
            source=legal_source(True),
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            available=True,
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
    ) -> FlatDocumentResult:
        language = normalize_language(language)
        as_of, query_type, territory = self._normalize_pit_selector(as_of, query_type, territory)
        adapter = self._adapter(jurisdiction)
        if language not in adapter.language_codes():
            raise QueryValidationError(f"language {language!r} is not supported for jurisdiction {jurisdiction!r}")
        canonical = adapter.canonical_work_id(work_id)
        engine = adapter.engine_work_id(work_id)
        if not self._expression_present(engine, jurisdiction, language):
            raise WorkNotFoundError(canonical, f"no {language} source XML in the archive")
        self._require_dated_language(jurisdiction, language, as_of)
        admitted = self._admitted_statute(
            canonical, jurisdiction=jurisdiction, instant=as_of, query_type=query_type, territory=territory
        )
        if admitted is None:
            return FlatDocumentResult(
                work_id=canonical,
                jurisdiction=jurisdiction,
                language=language,
                title="",
                body=(),
                as_of=as_of,
                source=legal_source(False),
                best_effort=False,
                query_type=query_type,
                territory=territory,
                available=False,
            )
        return FlatDocumentResult(
            work_id=canonical,
            jurisdiction=jurisdiction,
            language=language,
            title=admitted.title,
            body=tuple(_flat_rows(admitted.body)),
            as_of=as_of,
            source=legal_source(True),
            best_effort=False,
            query_type=query_type,
            territory=territory,
            available=True,
        )

    def provision_history(
        self, work_id: str, *, jurisdiction: str, language: str, address: str
    ) -> ProvisionHistoryResult:
        language = normalize_language(language)
        adapter = self._adapter(jurisdiction)
        if language not in adapter.language_codes():
            raise QueryValidationError(f"language {language!r} is not supported for jurisdiction {jurisdiction!r}")
        canonical = adapter.canonical_work_id(work_id)
        requested_address = address.strip()
        if not requested_address:
            raise QueryValidationError("address: must be non-empty")
        # History has no single query instant. Content blobs are not the cut.
        return ProvisionHistoryResult(
            work_id=canonical,
            jurisdiction=jurisdiction,
            language=language,
            address=requested_address,
            available=False,
            versions=(),
            note="selected legal state is not completed for this query; history text withheld",
            resolved_address=None,
        )

    def _normalize_pit_selector(
        self, as_of: str | None, query_type: str, territory: str | None
    ) -> tuple[str | None, domain.QueryType, str | None]:
        normalized_type = normalize_query_type(query_type)
        normalized_territory = normalize_territory(territory)
        if as_of is None:
            if normalized_type != "governing" or normalized_territory is not None:
                raise QueryValidationError(
                    "query_type/territory require a PIT as_of date; source documents have no PIT selector"
                )
            return None, normalized_type, None
        if not isinstance(as_of, str) or not _is_iso_date(as_of.strip()):
            raise QueryValidationError("as_of: must be YYYY-MM-DD")
        return as_of.strip(), normalized_type, normalized_territory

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
        profile: str = AKN_CANONICAL_PROFILE,
        profile_uri: str = AKN_CANONICAL_PROFILE_URI,
        format: Literal["akn", "source"] = "akn",
    ) -> AknProjectionResult:
        """Project AKN only from an admitted selected-legal-state value.

        A refusal is a qualified envelope with no body. Official source IR and
        PIT materialization are not the answer.
        """
        if format not in {"akn", "source"}:
            raise QueryValidationError(f"unsupported AKN format: {format!r}")
        if format == "source" and as_of is not None:
            raise QueryValidationError("lawvm.source cannot select a PIT date")
        if profile == AKN_SOURCE_PROFILE and as_of is not None:
            raise QueryValidationError("lawvm.source profile cannot represent a PIT projection")
        if format == "source":
            profile = AKN_SOURCE_PROFILE
            profile_uri = AKN_SOURCE_PROFILE_URI
        language = normalize_language(language)
        as_of, query_type, territory = self._normalize_pit_selector(as_of, query_type, territory)
        adapter = self._adapter(jurisdiction)
        if language not in adapter.language_codes():
            raise QueryValidationError(f"language {language!r} is not supported for jurisdiction {jurisdiction!r}")
        canonical = adapter.canonical_work_id(work_id)
        engine = adapter.engine_work_id(work_id)
        if not self._expression_present(engine, jurisdiction, language):
            raise WorkNotFoundError(canonical, f"no {language} source XML in the archive")
        self._require_dated_language(jurisdiction, language, as_of)
        outcome = self._selected_outcome(
            canonical, jurisdiction=jurisdiction, instant=as_of, query_type=query_type, territory=territory
        )
        admitted = self._project_selected_statute(canonical, outcome)
        metadata = AknDocumentMetadata(jurisdiction=jurisdiction, language=language)
        return akn_for_selected_read(
            outcome,
            admitted,
            statute_id=canonical,
            metadata=metadata,
            kind="source" if as_of is None else "pit",
            as_of=as_of,
            release_id=self._release.release_id,
            profile=profile,
            profile_uri=profile_uri,
            query_type=query_type,
            territory=territory,
            diagnostic_mode=diagnostic_mode,
        )

    def source_akn(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
        diagnostic_mode: AknDiagnosticMode | None = None,
    ) -> AknProjectionResult:
        """Return the repaired source-document AKN projection.

        The adapter parses the retained manifestation, then the core emits
        standards-shaped AKN from the repaired IR. Source quirks that cannot
        be proven are retained as typed diagnostics; raw bytes remain an
        acquisition witness and are not this product.
        """

        return self.akn_document(
            work_id,
            jurisdiction=jurisdiction,
            language=language,
            diagnostic_mode=diagnostic_mode,
            profile=AKN_SOURCE_PROFILE,
            profile_uri=AKN_SOURCE_PROFILE_URI,
        )

    def source_xml(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
    ) -> bytes:
        """Return the repaired ``lawvm.source`` projection bytes.

        This convenience method mirrors :meth:`RemoteService.source_xml` and
        the HTTP ``format=source`` response.  Raw retained manifestation bytes
        are available only through the explicitly named source-reader seam
        (and :meth:`raw_source_xml` for local source-plane tooling).
        """

        return self.source_akn(
            work_id,
            jurisdiction=jurisdiction,
            language=language,
        ).xml

    def raw_source_xml(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        language: str,
    ) -> bytes:
        """Return raw retained manifestation bytes as source evidence.

        This is intentionally not part of the HTTP service protocol.  It is a
        local acquisition/source-plane escape hatch for provenance and
        comparison tools; it is never the repaired document product or a PIT
        materialization.
        """

        language = normalize_language(language)
        adapter = self._adapter(jurisdiction)
        if language not in adapter.language_codes():
            raise QueryValidationError(
                f"language {language!r} is not supported for jurisdiction {jurisdiction!r}"
            )
        canonical = adapter.canonical_work_id(work_id)
        engine = adapter.engine_work_id(work_id)
        xml = self._source_for(jurisdiction).source_xml(engine, language)
        if xml is None:
            raise WorkNotFoundError(canonical, f"no {language} source XML in the archive")
        return bytes(xml)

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
        language = normalize_language(language)
        as_of, query_type, territory = self._normalize_pit_selector(as_of, query_type, territory)
        adapter = self._adapter(jurisdiction)
        if language not in adapter.language_codes():
            raise QueryValidationError(f"language {language!r} is not supported for jurisdiction {jurisdiction!r}")
        canonical = adapter.canonical_work_id(work_id)
        engine = adapter.engine_work_id(work_id)
        address = address.strip()
        if not address:
            raise QueryValidationError("address: must be non-empty")
        if not self._expression_present(engine, jurisdiction, language):
            raise WorkNotFoundError(canonical, f"no {language} source XML in the archive")
        self._require_dated_language(jurisdiction, language, as_of)
        admitted = self._admitted_statute(
            canonical, jurisdiction=jurisdiction, instant=as_of, query_type=query_type, territory=territory
        )
        text = None if admitted is None else _text_at_selector(admitted.body, address)
        return ProvisionTextResult(
            work_id=canonical,
            jurisdiction=jurisdiction,
            language=language,
            address=address,
            available=text is not None,
            text=text or "",
            source=legal_source(admitted is not None),
            as_of=as_of,
            query_type=query_type,
            territory=territory,
        )

    def work_versions(self, work_id: str, *, jurisdiction: str) -> WorkVersionsResult:
        adapter = self._adapter(jurisdiction)
        canonical = adapter.canonical_work_id(work_id)
        engine = adapter.engine_work_id(work_id)
        title = self._work_title(canonical, jurisdiction)
        source = self._source_for(jurisdiction)
        enactment, published = source.enactment_dates(engine)
        languages = source.languages(engine)
        snapshot_failure: SnapshotDiscoveryFailure | None = None
        try:
            snapshots = source.snapshots(engine)
        except SnapshotDiscoveryError as exc:
            snapshots = ()
            snapshot_failure = exc.failure
        versions: list[VersionInfo] = []
        commencement: str | None = None
        graph_present = False
        if self._reader is not None:
            try:
                commencement, graph_versions = self._reader.work_version_projection(canonical, title)
            except WorkNotFoundError:
                # No graph is distinct from an unreadable/unsupported graph.
                graph_present = False
            else:
                graph_present = True
                versions.extend(graph_versions)
        source_known = bool(languages or snapshots or enactment or published or snapshot_failure is not None)
        if self._reader is not None and not graph_present and not source_known:
            raise WorkNotFoundError(canonical, "no transition-graph export or source inventory for this id")
        # Without a graph, commencement is unknown. A consolidation snapshot
        # date is not commencement evidence; it stays on the snapshot record.
        if snapshot_failure is not None:
            return WorkVersionsResultWithFailures(
                work_id=canonical,
                jurisdiction=jurisdiction,
                title=title,
                enactment_date=enactment,
                published=published,
                commencement=commencement,
                languages=languages,
                versions=tuple(versions),
                snapshots=(),
                best_effort=False,
                snapshot_failures=(snapshot_failure,),
            )
        return WorkVersionsResult(
            work_id=canonical,
            jurisdiction=jurisdiction,
            title=title,
            enactment_date=enactment,
            published=published,
            commencement=commencement,
            languages=languages,
            versions=tuple(versions),
            snapshots=snapshots,
            best_effort=True,
        )

    def _work_title(self, canonical: str, jurisdiction: str = "fi") -> str:
        adapter = self._adapter(jurisdiction)
        if self._reader is not None:
            try:
                return self._reader.work_summary(canonical).title
            except WorkNotFoundError:
                pass
        engine = adapter.engine_work_id(canonical)
        xml = self._source_for(jurisdiction).source_xml(engine, adapter.default_language)
        if xml:
            try:
                root = parse_corpus_xml(xml)
                title = root.find(".//{*}docTitle")
                if title is not None and title.text:
                    return title.text.strip()
            except ValueError:
                pass
        return canonical

    def structure(self, query: StructureQuery) -> StructureResult:
        if self._reader is None:
            raise WorkNotFoundError(query.statute_id, "transition_dir not configured")
        if query.query_type == "governing" and query.territory is None:
            self._require_served_graph(query.statute_id, query.jurisdiction)
        adapter = self._adapter(query.jurisdiction)
        canonical = adapter.canonical_work_id(query.statute_id)
        admitted = self._admitted_statute(
            canonical,
            jurisdiction=query.jurisdiction,
            instant=query.as_of,
            query_type=query.query_type,
            territory=query.territory,
        )
        if admitted is None:
            return StructureResult(
                statute_id=canonical,
                as_of=query.as_of,
                nodes=(),
                query_type=query.query_type,
                territory=query.territory,
                available=False,
            )
        rows = _flat_rows(admitted.body)
        return StructureResult(
            statute_id=canonical,
            as_of=query.as_of,
            nodes=tuple(
                StructureNode(
                    address=row.address,
                    kind=row.kind,
                    label=row.label,
                    num=row.num,
                    heading=row.heading,
                )
                for row in rows
            ),
            query_type=query.query_type,
            territory=query.territory,
            available=True,
        )

    def compare(self, query: CompareQuery) -> CompareResult | Any:
        if query.left.statute_id != query.right.statute_id:
            raise QueryValidationError("compare: left/right must reference the same statute")
        if query.left.provision != query.right.provision:
            raise QueryValidationError("compare: left/right must reference the same provision")
        # Each side is the selected-legal-state read for that selector. A
        # resolver payload is not a legal body.
        left_payload = frozen_state_payload_snapshot(self._legal_state_payload_for_selector(query.left))
        right_payload = frozen_state_payload_snapshot(self._legal_state_payload_for_selector(query.right))
        # Each side runs through the SAME §7.5 invariant as StateResult
        # construction: a forged account or a blocking account under selected
        # fails loud here instead of laundering into a clean-looking diff.
        left_account = check_state_payload_materialization_invariant(left_payload)
        right_account = check_state_payload_materialization_invariant(right_payload)
        left_status = _status_of(left_payload)
        right_status = _status_of(right_payload)
        # A comparison is asserted only over two ASSERTED text-states: any
        # non-selected side (timeline/materialization unverified, absence,
        # ambiguity, invalid query, ...) makes the comparison unavailable —
        # never a clean-looking empty diff over unasserted text.
        blocking_sides = tuple(
            side
            for side, status in (("left", left_status), ("right", right_status))
            if status != "selected"
        )
        diff: str | None
        if blocking_sides:
            comparison_status = "unavailable_state"
            diff = None
        else:
            comparison_status = "compared"
            left_text = _rendered_text(left_payload)
            right_text = _rendered_text(right_payload)
            diff = _unified_diff(left_text, right_text) if (left_text or right_text) else ""
        atoms: tuple[ChangeAtom, ...] = ()
        if self._reader is not None and self._graph_serves(
            query.left.statute_id, query.left.jurisdiction
        ) and self._graph_serves(query.right.statute_id, query.right.jurisdiction):
            from_date = min(query.left.as_of, query.right.as_of)
            to_date = max(query.left.as_of, query.right.as_of)
            atoms = self._reader.change_atoms_between(
                query.left.statute_id, query.left.provision, from_date, to_date
            )
        result = CompareResult(
            statute_id=domain_statute_canonical(query.left.statute_id),
            provision=query.left.provision,
            left_status=left_status,
            right_status=right_status,
            comparison_status=comparison_status,
            diff=diff,
            change_atoms=atoms,
            blocking_sides=blocking_sides,
            left_materialization_integrity=left_account,
            right_materialization_integrity=right_account,
            derived=True,
        )
        if query.detail == domain.DETAIL_STANDARD:
            return result
        data, provided, note = project_detail("compare", result, query.detail)
        return _projected_detail("compare", data, provided, note)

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
        served = self._served_jurisdiction(query.jurisdiction)
        if served is None:
            return EffectSetResult(
                items=tuple(
                    EffectSetResultItem(
                        document_id=reference,
                        resolved=False,
                        note="no served graph for this jurisdiction",
                    )
                    for reference in query.documents
                ),
                unresolved=query.documents,
                coverage="partial",
                derived=True,
            )
        items: list[EffectSetResultItem] = []
        unresolved: list[str] = []
        for reference in query.documents:
            effects = self._reader.document_effects(reference, jurisdiction=served)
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
        if query.cursor:
            parsed = _parse_search_cursor(query.cursor)
            if (
                parsed is None
                or str(parsed.get("r")) != self._release.release_id
                or str(parsed.get("j")) != query.jurisdiction
                or str(parsed.get("q")) != query.q
            ):
                raise QueryValidationError("search: cursor does not match this release/query; start a new search")
        # Diachronic snippets are content blobs, not a selected legal state.
        return SearchResult(
            q=query.q,
            hits=(),
            works=(),
            works_inspected=0,
            bytes_inspected=0,
            scan_complete=True,
            has_more=False,
            next_cursor=None,
            derived=True,
            available=False,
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
            release_id=self._release.release_id,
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

    def effects_by_proposal_citation(self, reference: str, *, jurisdiction: str = "fi") -> HeEffectsResult:
        citation = domain.normalize_he_citation(reference)
        served = self._adapter(jurisdiction).jurisdiction
        if self._reader is None:
            raise EffectsUnavailableError(served, "no transition graph is configured")
        result = self._reader.he_effects_by_citation(citation, jurisdiction=served)
        if result is None:
            raise EffectsUnavailableError(served, "no transition graph is served for this jurisdiction")
        if not result.works_scanned:
            # No work could be read, so no empty or partial answer is established.
            raise EffectsUnavailableError(served, "no served transition graph is readable for its HE citation carrier")
        return result

    def exports(self) -> ExportsResult:
        if self._reader is None and self._regime_reader is None:
            return ExportsResult(artifacts=())
        transition_artifacts = self._reader.exports() if self._reader is not None else ExportsResult(artifacts=())
        regime_artifacts = self._regime_reader.exports() if self._regime_reader is not None else ()
        return ExportsResult(
            artifacts=(*transition_artifacts.artifacts, *regime_artifacts),
            residuals=transition_artifacts.residuals,
        )

    def regimes(self) -> RegimesResult:
        if self._regime_reader is None:
            return RegimesResult(regimes=())
        return RegimesResult(regimes=self._regime_reader.summaries())

    def regime(self, regime_id: str) -> RegimeSummary:
        if self._regime_reader is None:
            raise WorkNotFoundError(regime_id, "transition_dir not configured")
        return self._regime_reader.summary(regime_id)

    def regime_transitions(self, regime_id: str) -> RegimeTransitionsResult:
        if self._regime_reader is None:
            raise WorkNotFoundError(regime_id, "transition_dir not configured")
        return self._regime_reader.transitions(regime_id)

    def regime_effects(self, regime_id: str) -> RegimeEffectsResult:
        if self._regime_reader is None:
            raise WorkNotFoundError(regime_id, "transition_dir not configured")
        return self._regime_reader.effects(regime_id)

    def regime_correspondence(
        self, regime_id: str, *, boundary_id: str | None, limit: int,
    ) -> RegimeCorrespondenceResult:
        if self._regime_reader is None:
            raise WorkNotFoundError(regime_id, "transition_dir not configured")
        return self._regime_reader.correspondence(
            regime_id, boundary_id=boundary_id, limit=limit
        )

    def regime_at_date(self, regime_id: str, as_of: str) -> RegimeAtDateResult:
        if self._regime_reader is None:
            raise WorkNotFoundError(regime_id, "transition_dir not configured")
        return self._regime_reader.at_date(regime_id, as_of)

    def regime_component_lineage(
        self,
        regime_id: str,
        *,
        work_id: str | None,
        address: str | None,
        limit: int,
    ) -> RegimeComponentLineageResult:
        if self._regime_reader is None:
            raise WorkNotFoundError(regime_id, "transition_dir not configured")
        return self._regime_reader.component_lineage(
            regime_id, work_id=work_id, address=address, limit=limit
        )

    def stats(self) -> dict[str, object]:
        cache_stats = self._runtime_cache.stats_snapshot()
        pit_stats = self._pit_cache.stats_snapshot()
        return {
            "runtime_cache": {
                "hits": cache_stats["hits"],
                "misses": cache_stats["misses"],
                "compiles": cache_stats["compiles"],
                "size": self._runtime_cache.size,
                "capacity": self._runtime_cache.capacity,
            },
            "pit_cache": {
                "hits": pit_stats["hits"],
                "misses": pit_stats["misses"],
                "materializations": pit_stats["compiles"],
                "size": self._pit_cache.size,
                "capacity": self._pit_cache.capacity,
            },
            "release": self._release.release_id,
        }

    def export_file(self, export_id: str) -> Path:
        """Resolve an export id exclusively through the validated artifact catalog."""
        if self._reader is None and self._regime_reader is None:
            raise WorkNotFoundError(export_id, "transition_dir not configured")
        if self._reader is not None:
            try:
                return self._reader.export_path(export_id)
            except WorkNotFoundError:
                pass
        if self._regime_reader is not None:
            return self._regime_reader.export_path(export_id)
        raise WorkNotFoundError(export_id, "no such export")

    def _state_payload(self, selector: StateSelector) -> Mapping[str, object]:
        return self._legal_state_payload_for_selector(selector)

    def _legal_state_payload_for_selector(self, selector: StateSelector) -> Mapping[str, object]:
        engine_id = domain_statute_engine(selector.statute_id)
        if selector.jurisdiction != "fi":
            from lawvm.provision_state_response import unsupported_jurisdiction_payload

            return unsupported_jurisdiction_payload(
                jurisdiction=selector.jurisdiction,
                statute_id=engine_id,
                provision=selector.provision,
                as_of=selector.as_of,
                query_type=selector.query_type,
            )
        if not self._corpus_has(engine_id):
            raise WorkNotFoundError(engine_id, "source/oracle not present in the local corpus")
        return self._legal_state_payload(
            statute_id=domain_statute_canonical(selector.statute_id),
            provision=selector.provision,
            as_of=selector.as_of,
            jurisdiction=selector.jurisdiction,
            query_type=selector.query_type,
            territory=selector.territory,
            include_ir=False,
        )

    def _selected_outcome(
        self,
        work_id: str,
        *,
        jurisdiction: str,
        instant: str | None,
        query_type: str,
        territory: str | None,
    ) -> SelectedLegalStateOutcome:
        if (
            jurisdiction == "fi"
            and self._uses_local_archive
            and instant is not None
            and _is_iso_date(instant)
            and query_type == "governing"
            and territory is None
        ):
            from lawvm.finland.replay_entrypoint import compile_checked_dated_whole_work

            with self._cold_compile_slot:
                checked = compile_checked_dated_whole_work(
                    work_id=domain_statute_engine(work_id), as_of=instant,
                )
            if checked is not None:
                return checked
        return resolve_selected_legal_read(
            work_id=work_id,
            instant=instant,
            query_type=query_type,
            territory=territory,
        )

    def _expression_present(self, engine: str, jurisdiction: str, language: str) -> bool:
        """Whether an expression exists. Presence is not the legal answer."""

        source = self._source_for(jurisdiction)
        return source.tree(engine, language, release_id=self._release.release_id) is not None

    def _require_dated_language(self, jurisdiction: str, language: str, as_of: str | None) -> None:
        if as_of is None:
            return
        adapter = self._adapter(jurisdiction)
        if language != adapter.default_language:
            raise QueryValidationError(
                "consolidated PIT document surface currently supports only "
                f"language {adapter.default_language!r}"
            )

    def _admitted_statute(
        self,
        canonical: str,
        *,
        jurisdiction: str,
        instant: str | None,
        query_type: str,
        territory: str | None,
    ) -> IRStatute | None:
        outcome = self._selected_outcome(
            canonical, jurisdiction=jurisdiction, instant=instant, query_type=query_type, territory=territory
        )
        return self._project_selected_statute(canonical, outcome)

    @staticmethod
    def _project_selected_statute(canonical: str, outcome: SelectedLegalStateOutcome) -> IRStatute | None:
        if type(outcome) is not MaterializationCompleted:
            return None
        value = outcome.value
        title = value.title.text if type(value.title) is LegalTitleText else ""
        return IRStatute(
            statute_id=canonical,
            title=title,
            body=value.body,
            supplements=value.attachments,
        )

    def _document_tree(self, statute: IRStatute) -> dict[str, Any]:
        tree = _annotate_tree(statute.body)
        if statute.supplements:
            tree["attachments"] = [_annotate_tree(node) for node in statute.supplements]
        return tree

    def _legal_state_payload(
        self,
        *,
        statute_id: str,
        provision: str,
        as_of: str,
        jurisdiction: str,
        query_type: str,
        territory: str | None,
        include_ir: bool,
    ) -> dict[str, object]:
        outcome = self._selected_outcome(
            statute_id, jurisdiction=jurisdiction, instant=as_of, query_type=query_type, territory=territory
        )
        rendered = ""
        admitted_ir: Mapping[str, object] | None = None
        provision_found = False
        if type(outcome) is MaterializationCompleted:
            selected = _select_document_occurrence(outcome.value.body, provision)
            if selected is not None:
                provision_found = True
                rendered = _flatten_text(selected.node)
                if include_ir:
                    admitted_ir = selected.node.to_jsonable_dict()
        return state_payload_for_outcome(
            outcome,
            statute_id=statute_id,
            jurisdiction=jurisdiction,
            provision=provision,
            as_of=as_of,
            query_type=query_type,
            territory=territory,
            rendered=rendered,
            provision_found=provision_found,
            admitted_ir=admitted_ir,
            include_ir=include_ir,
        )

    def batch(self, items: tuple[BatchItem, ...]) -> BatchResult:
        if len(items) > MAX_BATCH_ITEMS:
            raise QueryValidationError(f"batch: at most {MAX_BATCH_ITEMS} items are allowed")
        result_items: list[BatchResultItem] = []
        for item in items:
            try:
                if item.op == "resolve":
                    if not isinstance(item.query, ResolveQuery):
                        raise AssertionError("invariant violated: isinstance(item.query, ResolveQuery)")
                    data, provided, note = to_jsonable(self.resolve(item.query)), domain.DETAIL_STANDARD, ""
                elif item.op == "state":
                    if not isinstance(item.query, StateQuery):
                        raise AssertionError("invariant violated: isinstance(item.query, StateQuery)")
                    result = self.state(item.query)
                    data, provided, note = project_detail("state", dict(result.payload), item.query.detail)
                elif item.op == "timeline":
                    if not isinstance(item.query, TimelineQuery):
                        raise AssertionError("invariant violated: isinstance(item.query, TimelineQuery)")
                    result = self.timeline(item.query)
                    data, provided, note = _projection_parts("timeline", result, item.query.detail)
                elif item.op == "compare":
                    if not isinstance(item.query, CompareQuery):
                        raise AssertionError("invariant violated: isinstance(item.query, CompareQuery)")
                    result = self.compare(item.query)
                    data, provided, note = _projection_parts("compare", result, item.query.detail)
                else:
                    raise QueryValidationError(f"batch: unknown op {item.op!r}")
            except (WorkNotFoundError, QueryValidationError) as exc:
                result_items.append(BatchResultItem(key=item.key, op=item.op, ok=False, error=str(exc)))
            else:
                result_items.append(
                    BatchResultItem(
                        key=item.key,
                        op=item.op,
                        ok=True,
                        data=to_jsonable(data),
                        detail=_batch_detail(getattr(item.query, "detail", domain.DETAIL_STANDARD), provided, note),
                    )
                )
        return BatchResult(release=self._release, items=tuple(result_items))

    def _corpus_has(self, engine_id: str) -> bool:
        # Misses are not cached. A process-lifetime negative entry stays a 404
        # after the statute appears in the archive.
        return self._corpus_present(engine_id)

    def _default_corpus_present(self, engine_id: str) -> bool:
        from lawvm.corpus_store import get_corpus_store

        # Exact farchive locator lookup only. An oracle is not a compilable base,
        # and wildcard-like user text must never reach oracle glob resolution.
        with closing(get_corpus_store(readonly=True)) as corpus:
            return corpus.read_source(engine_id) is not None

    def _default_state_resolver(
        self,
        engine_id: str,
        provision: str,
        as_of: str,
        jurisdiction: str,
        query_type: str,
        territory: str | None,
        include_ir: bool = False,
    ) -> Mapping[str, object]:
        runtime = self._runtime_for(engine_id)
        return runtime.resolve(
            provision=provision,
            as_of=as_of,
            jurisdiction=jurisdiction,
            query_type=query_type,
            territory=territory,
            include_ir=include_ir,
        )

    def _runtime_for(self, engine_id: str) -> ProvisionStateRuntime:
        # Release identity is part of the cache/flight key: a mutable dev
        # service may rotate its data snapshot without allowing an old runtime
        # to answer a new release's query.
        cache_key = provision_runtime_cache_key(self._release.release_id, engine_id)
        runtime = self._runtime_cache.get(cache_key)
        if runtime is None:
            # Single-flight: waiters reuse the runtime the first caller compiles.
            with self._runtime_cache.compile_flight(cache_key):
                runtime = self._runtime_cache.get(cache_key)
                if runtime is None:
                    with self._cold_compile_slot:
                        from lawvm.provision_state import compile_provision_state_runtime

                        runtime = compile_provision_state_runtime(statute_id=engine_id)
                        self._runtime_cache.put(cache_key, runtime)
                        self._runtime_cache.note_compile()
        return cast(ProvisionStateRuntime, runtime)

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
        from lawvm.provision_state import provision_selector_diagnostic

        return provision_selector_diagnostic(jurisdiction=jurisdiction, provision=provision)


# ---------------------------------------------------------------------------
# Shared wire helpers (used by the HTTP adapter)
# ---------------------------------------------------------------------------


def _projected_detail(kind: str, data: Any, provided: str, note: str) -> Any:
    from lawvm.api.sdk import ProjectedDetail

    body = data if isinstance(data, Mapping) else {}
    return ProjectedDetail(kind=kind, provided=provided, data=body, note=note)


def _projection_parts(kind: str, result: Any, requested: object) -> tuple[Any, str, str]:
    """Return the client-visible body, provided level, and note.

    A result that is already a detail projection is not projected again.
    """
    from lawvm.api.sdk import ProjectedDetail

    if isinstance(result, ProjectedDetail):
        return result.data, result.provided, result.note
    return project_detail(kind, result, requested)


def _batch_detail(requested: str, provided: str, note: str) -> dict[str, JsonValue]:
    detail: dict[str, JsonValue] = {"requested": str(requested), "provided": provided}
    if note:
        detail["note"] = note
    return detail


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


_ETAG_EXCLUDED = frozenset({"generated_at", "request_id"})


def envelope_etag(body: dict[str, Any]) -> str:
    """Hash the response carrier. ``generated_at`` and ``request_id`` are not part of it."""

    hashed = {key: value for key, value in body.items() if key not in _ETAG_EXCLUDED}
    return '"' + domain.sha256_hex(canonical_json(hashed)) + '"'
