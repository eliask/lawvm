"""Resumable, acquisition-only Fedlex corpus lanes.

The runner deliberately stops at source/evidence.  It archives every raw
SPARQL response and exact file byte, emits typed witnesses and diagnostics,
and never parses XML or emits a replay operation.  A conservative single
request gate is used because Fedlex publishes no general request quota; an
operator may resume the same frontier after a budget or transport stop.
"""

import hashlib
import json
import time
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import ClassVar, cast
from collections.abc import Mapping, Sequence

from lawvm.corpus_store import resolve_data_path
from lawvm.substrate.canonical_json import JsonValue
from lawvm.switzerland.acquisition import (
    CHAcquisitionDiagnostic,
    CHArtifactAcquisitionRequest,
    CHArtifactAcquisitionResult,
    CHArtifactRole,
    CHAcquisitionStatus,
    CHArchiveWriter,
    CHHttpResponse,
    CHManifestationRelation,
    CHTransport,
    acquire_artifact,
    archive_sparql_snapshot,
    fetch_sparql_snapshot,
    open_ch_farchive,
)
from lawvm.switzerland.inventory import CHImpactInventoryRow, classify_impact
from lawvm.switzerland.sources import (
    CHArtifactWitness,
    CHConsolidationVersion,
    CHFinding,
    CHImpactWitness,
    CHImpactDisposition,
    CHLanguage,
    CHLanguageArtifactSet,
    CHSourceContractError,
    CHSourceRole,
    CHSourceSnapshot,
    CHRenderedFormat,
    CH_SUPPORTED_LANGUAGES,
    CHTransitionKey,
    CHVocabularyConcept,
    CHVocabularyConceptKind,
    FEDLEX_CC_PREFIX,
    FEDLEX_LEGICONSO_INFORMATION_SOURCE,
    FEDLEX_OC_PREFIX,
)
from lawvm.switzerland.transitions import assemble_transition_bundle

class CHAcquisitionLane(StrEnum):
    ONTOLOGY = "ontology"
    VOCABULARIES = "vocabularies"
    IMPACTS = "impacts"
    VERSIONS = "versions"
    MANIFESTATIONS = "manifestations"
    ALL = "all"


CH_SMOKE_OC_WORK = "https://fedlex.data.admin.ch/eli/oc/2025/178"
CH_ONTOLOGY_NAMESPACE = "http://data.legilux.public.lu/resource/ontology/jolux#"
# The request budget is a resumable safety valve, not a Fedlex quota.  A
# million requests gives the default all-lane crawl room to reach the
# manifestation frontier while checkpointing still makes interruption safe.
CH_DEFAULT_REQUEST_BUDGET = 1_000_000
# Version rows are independent by target abstract.  Keep the batch small
# enough that a long historical abstract does not make one SPARQL response
# unbounded, while avoiding one request per abstract in the broad lane.  The
# exact resulting-version closure remains separately bounded by 50 URIs.
CH_VERSION_QUERY_BATCH_SIZE = 25
CH_LANGUAGE_URIS: Mapping[str, CHLanguage] = {
    "de": CHLanguage.DE,
    "deu": CHLanguage.DE,
    "fr": CHLanguage.FR,
    "fra": CHLanguage.FR,
    "it": CHLanguage.IT,
    "ita": CHLanguage.IT,
}
CH_AUXILIARY_LANGUAGE_CODES = frozenset({"eng", "en", "roh", "rm"})


class CHAcquisitionParseError(ValueError):
    """A raw graph row cannot be admitted to a typed source carrier."""


class CHRequestBudgetExhausted(RuntimeError):
    """The explicit request budget stopped the frontier without completion."""


@dataclass(frozen=True, slots=True)
class CHAcquisitionOptions:
    db_path: Path | None
    manifest_dir: Path
    lane: CHAcquisitionLane = CHAcquisitionLane.ALL
    limit: int | None = None
    # Fedlex currently serves the vocabulary lane in large stable pages;
    # matching that observed page size keeps the resumable default practical
    # while the persisted keyset cursor still bounds every request.
    batch_size: int = 2000
    delay_seconds: float = 1.0
    workers: int = 1
    request_budget: int | None = CH_DEFAULT_REQUEST_BUDGET
    max_retries: int = 2
    timeout_seconds: float = 60.0
    smoke_work: str = CH_SMOKE_OC_WORK
    impact_source_work: str | None = None
    rendered_format: CHRenderedFormat | None = None
    manifestation_work: str | None = None
    manifestation_relation: CHManifestationRelation | None = None

    def __post_init__(self) -> None:
        if self.limit is not None and (type(self.limit) is not int or self.limit < 1):
            raise ValueError("Swiss acquisition --limit must be a positive integer")
        if type(self.batch_size) is not int or self.batch_size < 1:
            raise ValueError("Swiss acquisition --batch-size must be positive")
        if type(self.workers) is not int or self.workers != 1:
            raise ValueError(
                "Swiss acquisition currently permits only --workers 1; "
                "Fedlex quota is undocumented and farchive writes stay serialized"
            )
        if self.delay_seconds < 0:
            raise ValueError("Swiss acquisition --delay must be non-negative")
        if self.request_budget is not None and self.request_budget < 1:
            raise ValueError("Swiss acquisition --request-budget must be positive")
        if self.max_retries < 0 or self.max_retries > 8:
            raise ValueError("Swiss acquisition --max-retries must be in [0, 8]")
        if self.timeout_seconds <= 0:
            raise ValueError("Swiss acquisition --timeout must be positive")
        if not self.smoke_work.startswith(FEDLEX_OC_PREFIX):
            raise ValueError("Swiss acquisition smoke work must be an Official Compilation URI")
        if self.impact_source_work is not None and not self.impact_source_work.startswith(
            FEDLEX_OC_PREFIX
        ):
            raise ValueError(
                "Swiss acquisition --source-work must be an Official Compilation URI"
            )
        if self.manifestation_work is not None and not self.manifestation_work.startswith(
            (FEDLEX_OC_PREFIX, FEDLEX_CC_PREFIX)
        ):
            raise ValueError("Swiss acquisition manifestation work must be a Fedlex OC or CC URI")
        if self.manifestation_relation is not None and not isinstance(
            self.manifestation_relation, CHManifestationRelation
        ):
            raise ValueError("Swiss acquisition manifestation relation must be current or previous")
        if self.rendered_format is not None and not isinstance(
            self.rendered_format, CHRenderedFormat
        ):
            raise ValueError("Swiss acquisition rendered format must be html, pdf-a, or pdf")


@dataclass(frozen=True, slots=True)
class CHAcquisitionFrontierState:
    """The restart waist written after every bounded request."""

    schema: str = "lawvm.ch.acquisition_frontier_state.v0"
    epoch: str = ""
    completed_lanes: tuple[str, ...] = ()
    last_impact_uri: str = ""
    last_ontology_key: str = ""
    last_vocabulary_key: str = ""
    queued_work_uris: tuple[str, ...] = ()
    queued_consolidation_uris: tuple[str, ...] = ()
    queued_manifestation_uris: tuple[str, ...] = ()
    completed_manifestation_work_uris: tuple[str, ...] = ()
    completed_snapshot_ids: tuple[str, ...] = ()
    completed_artifact_hashes: tuple[str, ...] = ()
    failed_locators: tuple[str, ...] = ()
    unresolved_version_uris: tuple[str, ...] = ()
    requests_consumed: int = 0
    stopped_reason: str = ""
    hydration_blocked: bool | None = None

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "epoch": self.epoch,
            "completed_lanes": list(self.completed_lanes),
            "last_impact_uri": self.last_impact_uri,
            "last_ontology_key": self.last_ontology_key,
            "last_vocabulary_key": self.last_vocabulary_key,
            "queued_work_uris": list(self.queued_work_uris),
            "queued_consolidation_uris": list(self.queued_consolidation_uris),
            "queued_manifestation_uris": list(self.queued_manifestation_uris),
            "completed_manifestation_work_uris": list(self.completed_manifestation_work_uris),
            "completed_snapshot_ids": list(self.completed_snapshot_ids),
            "completed_artifact_hashes": list(self.completed_artifact_hashes),
            "failed_locators": list(self.failed_locators),
            "unresolved_version_uris": list(self.unresolved_version_uris),
            "requests_consumed": self.requests_consumed,
            "stopped_reason": self.stopped_reason,
            "hydration_blocked": self.hydration_blocked,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class CHAcquisitionSummary:
    epoch: str
    requests: int
    snapshots: int
    artifacts_stored: int
    artifacts_cached: int
    impacts: int
    inventory_rows: int
    vocabulary_concepts: int
    versions: int
    transition_bundles: int
    diagnostics: int
    completed_lanes: tuple[str, ...]
    stopped_reason: str
    manifest_dir: str
    db_path: str

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.ch.acquisition_summary.v0",
            "epoch": self.epoch,
            "requests": self.requests,
            "snapshots": self.snapshots,
            "artifacts_stored": self.artifacts_stored,
            "artifacts_cached": self.artifacts_cached,
            "impacts": self.impacts,
            "inventory_rows": self.inventory_rows,
            "vocabulary_concepts": self.vocabulary_concepts,
            "versions": self.versions,
            "transition_bundles": self.transition_bundles,
            "diagnostics": self.diagnostics,
            "completed_lanes": list(self.completed_lanes),
            "stopped_reason": self.stopped_reason,
            "manifest_dir": self.manifest_dir,
            "db_path": self.db_path,
            "replay_claim": False,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class _GraphRow:
    values: Mapping[str, str]
    kinds: Mapping[str, str]
    languages: Mapping[str, str]
    raw_excerpt: str


@dataclass(frozen=True, slots=True)
class _ManifestationCandidate:
    work_uri: str
    expression_uri: str
    language: CHLanguage
    manifestation_uri: str
    format_name: str
    exemplar_uri: str
    relation: CHManifestationRelation


@dataclass(frozen=True, slots=True)
class _QueryResult:
    response: CHHttpResponse
    snapshot: CHSourceSnapshot


@dataclass(slots=True)
class _RunCounters:
    requests: int = 0
    snapshots: int = 0
    artifacts_stored: int = 0
    artifacts_cached: int = 0
    impacts: int = 0
    inventory_rows: int = 0
    vocabulary_concepts: int = 0
    versions: int = 0
    transition_bundles: int = 0
    diagnostics: int = 0


@dataclass(frozen=True, slots=True, order=True)
class _TransitionSubject:
    """Stable key for one derived transition ledger row.

    Manifestation resumes used to rebuild every persisted transition after
    each bounded request.  The key keeps bundle assembly incremental without
    changing the legal/source identity of a transition.
    """

    target_work_uri: str
    resulting_consolidation_uri: str
    applicability_date: date


def _sha256(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


def _query_hash(query: str) -> str:
    return hashlib.sha256(query.encode("utf-8")).hexdigest()[:24]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _uri_locator(prefix: str, uri: str) -> str:
    return f"farchive://ch/{prefix}/{hashlib.sha256(uri.encode('utf-8')).hexdigest()}"


def _atomic_write_json(path: Path, payload: Mapping[str, JsonValue]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _append_jsonl(path: Path, payload: Mapping[str, JsonValue]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        handle.flush()


def _binding_value(row: _GraphRow, name: str, *, required: bool = True) -> str | None:
    value = row.values.get(name)
    if value is None and required:
        raise CHAcquisitionParseError(f"missing binding {name}: {row.raw_excerpt}")
    return value


def _required_binding(row: _GraphRow, name: str) -> str:
    value = _binding_value(row, name)
    if value is None:
        raise CHAcquisitionParseError(f"missing binding {name}: {row.raw_excerpt}")
    return value


def _vocabulary_row_key(row: _GraphRow) -> str:
    """Return the total keyset key for one multilingual SKOS row.

    A concept commonly has one ``skos:prefLabel`` binding per language.  A
    scheme/concept-only cursor therefore splits or repeats a concept at page
    boundaries and cannot account for all language labels.  Include every
    ordered binding in the opaque key; the endpoint uses the same expression
    in ``_vocabulary_query``.
    """

    scheme = _required_binding(row, "scheme")
    concept = _required_binding(row, "concept")
    notation = _binding_value(row, "notation", required=False) or ""
    language = row.languages.get("label", "")
    label = _binding_value(row, "label", required=False) or ""
    return "|".join((scheme, concept, notation, language, label))


def _vocabulary_sort_key(row: _GraphRow) -> str:
    """Sort a page by the exact serialized key used by the cursor.

    Missing required bindings sort first and are still rejected by the typed
    row parser below; sorting them does not turn a malformed row into data.
    The separator is part of the persisted key, so sorting a tuple of fields
    is not equivalent (for example, ``/10`` sorts before ``/1|`` as strings).
    """

    return "|".join(
        (
            row.values.get("scheme", ""),
            row.values.get("concept", ""),
            row.values.get("notation", ""),
            row.languages.get("label", ""),
            row.values.get("label", ""),
        )
    )


def _parse_rows(body: bytes) -> tuple[_GraphRow, ...]:
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        excerpt = body[:400].decode("utf-8", "replace")
        raise CHAcquisitionParseError(f"SPARQL JSON is not decodable: {excerpt}") from exc
    if not isinstance(document, dict):
        raise CHAcquisitionParseError("SPARQL JSON root is not an object")
    results = document.get("results")
    if not isinstance(results, dict):
        raise CHAcquisitionParseError("SPARQL JSON has no results object")
    bindings = results.get("bindings")
    if not isinstance(bindings, list):
        raise CHAcquisitionParseError("SPARQL JSON results.bindings is not a list")
    parsed: list[_GraphRow] = []
    for raw_row in bindings:
        if not isinstance(raw_row, dict):
            raise CHAcquisitionParseError("SPARQL binding row is not an object")
        values: dict[str, str] = {}
        kinds: dict[str, str] = {}
        languages: dict[str, str] = {}
        for key, raw_binding in raw_row.items():
            if not isinstance(key, str) or not isinstance(raw_binding, dict):
                raise CHAcquisitionParseError("SPARQL binding has dynamic/non-object shape")
            value = raw_binding.get("value")
            kind = raw_binding.get("type")
            if not isinstance(value, str) or not isinstance(kind, str):
                raise CHAcquisitionParseError(f"SPARQL binding {key} lacks typed value")
            values[key] = value
            kinds[key] = kind
            language = raw_binding.get("xml:lang")
            if isinstance(language, str):
                languages[key] = language
        raw_text = json.dumps(raw_row, ensure_ascii=False, sort_keys=True)[:400]
        parsed.append(_GraphRow(values, kinds, languages, raw_text))
    return tuple(parsed)


def _language_from_uri(value: str) -> CHLanguage | None:
    lowered = value.rstrip("/").rsplit("/", 1)[-1].lower()
    return CH_LANGUAGE_URIS.get(lowered)


def _bool_literal(value: str | None) -> bool | None:
    if value is None:
        return None
    lowered = value.strip().lower()
    if lowered in {"0", "false"}:
        return False
    if lowered in {"1", "true"}:
        return True
    return None


def _date_literal(value: str, field_name: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise CHAcquisitionParseError(f"invalid {field_name} date {value!r}") from exc
    return parsed


def _uri_is_private(uri: str) -> bool:
    return "intranet.fedlex.admin.ch" in uri.lower()


def _media_for_format(format_name: str) -> tuple[str, str] | None:
    normalized = format_name.rstrip("/").rsplit("/", 1)[-1].lower()
    if normalized == "xml":
        return "application/xml", "application/xml, text/xml"
    if normalized in {"pdf-a", "pdf"}:
        return "application/pdf", "application/pdf"
    if normalized == "html":
        return "text/html", "text/html"
    return None


def _stable_unique(values: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted(set(values)))


def _sparql_revision_locator(locator: str, response_body: bytes) -> str:
    """Return a deterministic immutable locator for a changed query response."""

    digest = hashlib.sha256(response_body).hexdigest()
    suffix = ".json" if locator.endswith(".json") else ""
    stem = locator[: -len(suffix)] if suffix else locator
    return f"{stem}-revision-{digest}{suffix}"


class CHCorpusAcquisition:
    """One deterministic source acquisition run."""

    def __init__(
        self,
        options: CHAcquisitionOptions,
        *,
        transport: CHTransport | None = None,
        archive: CHArchiveWriter | None = None,
    ) -> None:
        self.options = options
        self.transport = transport
        self.archive = archive
        self.manifest_dir = options.manifest_dir
        self._state_path = self.manifest_dir / "acquisition_frontier_state.json"
        self._counters = _RunCounters()
        self._diagnostics: list[CHAcquisitionDiagnostic] = []
        self._findings: list[CHFinding] = []
        # Checkpoint loading may itself emit a typed diagnostic (for example,
        # when a newly introduced optional field is malformed), so the
        # diagnostic dedup index must exist before `_load_state` runs.
        self._persisted_diagnostic_keys: set[tuple[str, str, str, str, str, str, int, bool, str]] = set()
        self._state = self._load_state()
        # Frontier evidence is append-only.  Keep the two potentially large
        # checkpoint sets mutable while a manifest is hydrated so adding one
        # row does not sort/deduplicate the complete tuple on every row.
        self._completed_artifact_hashes: set[str] = set(
            self._state.completed_artifact_hashes
        )
        self._impacts: list[CHImpactWitness] = []
        self._inventory: list[CHImpactInventoryRow] = []
        self._inventory_by_impact_id: dict[str, CHImpactInventoryRow] = {}
        self._vocab: list[CHVocabularyConcept] = []
        self._versions: dict[str, CHConsolidationVersion] = {}
        self._versions_by_abstract: dict[str, dict[str, CHConsolidationVersion]] = {}
        self._source_artifacts: dict[str, list[CHArtifactWitness]] = {}
        self._version_artifacts: dict[str, list[CHArtifactWitness]] = {}
        self._persisted_snapshot_ids: set[str] = set()
        self._persisted_artifact_ids: set[str] = set()
        self._persisted_impact_ids: set[str] = set()
        self._persisted_inventory_ids: set[str] = set()
        self._persisted_vocabulary_ids: set[str] = set()
        self._persisted_version_ids: set[str] = set()
        self._persisted_bundle_ids: set[str] = set()
        self._persisted_incomplete_bundle_subjects: set[_TransitionSubject] = set()
        self._persisted_finding_keys: set[tuple[str, str, str, str, str, str]] = set()
        self._manifest_hydration_blocked = False
        self._dirty_transition_subjects: set[_TransitionSubject] = set()
        self._impact_work_uris: set[str] = set(self._state.queued_work_uris)
        self._target_abstract_uris: set[str] = set(self._state.queued_consolidation_uris)
        self._resulting_consolidation_uris: set[str] = set()
        self._resulting_consolidation_abstracts: dict[str, set[str]] = {}
        self._ambiguous_version_uris: set[str] = set()
        self._request_count = self._state.requests_consumed
        # ``request_budget`` is a cap for this invocation.  The checkpoint's
        # cumulative request count remains evidence, but must not make a
        # resumed invocation stop before it issues its first new request.
        self._budget_request_count = 0
        self._last_request_at = 0.0
        self._hydrate_manifests()
        # A persisted stop is a resumable receipt, not a permanent terminal
        # state.  Completed lanes remain in ``completed_lanes``; a subsequent
        # invocation may continue a budget/rate-limit frontier.
        self._stop_reason = ""
        self._limit_reached = False

    def run(self) -> CHAcquisitionSummary:
        self.manifest_dir.mkdir(parents=True, exist_ok=True)
        opened_here = self.archive is None
        archive = self.archive or open_ch_farchive(
            self.options.db_path,
            readonly=False,
            allow_create=True,
        )
        self.archive = archive
        try:
            self._write_static_manifests()
            # A prior ``complete``/``limit_reached`` value is a receipt for
            # the previous invocation, not a claim about this live one.  Clear
            # it before the first lane so observers never mistake an active
            # resumable run for a stopped process; the final receipt is
            # written below after all lanes and bundle assembly settle.
            self._state = replace(self._state, stopped_reason="")
            self._checkpoint()
            try:
                if self._manifest_hydration_blocked:
                    self._set_stop("manifest_hydration_blocked")
                for lane in self._lanes():
                    if lane.value in self._state.completed_lanes and not self._targeted_lane_resume(lane):
                        continue
                    if self._stop_reason:
                        break
                    self._run_lane(lane)
                    if not self._stop_reason:
                        self._mark_lane_complete(lane)
                if not self._stop_reason:
                    self._assemble_bundles()
                    self._stop_reason = "limit_reached" if self._limit_reached else "complete"
            except KeyboardInterrupt:
                # An operator stop is a typed, resumable frontier event.  Do
                # not let a traceback erase the checkpoint or imply coverage.
                self._emit_diagnostic(
                    rule_id="ch_acquisition_operator_stop",
                    reason="operator interrupted the live acquisition; the persisted frontier is incomplete and resumable",
                    locator=f"farchive://ch/acquisition/{self._state.epoch}/control",
                    url="https://fedlex.data.admin.ch/sparqlendpoint",
                    blocking=False,
                )
                self._set_stop("operator_stopped")
            # A resumable stop can happen after a lane has already persisted
            # useful impact/version/artifact rows.  Assemble the derived
            # transition ledger from that partial state before returning so a
            # checkpoint never makes the latest evidence invisible.  Invalid
            # persisted rows remain a hard hydration boundary: assembling over
            # them would turn malformed state into a derived claim.
            if self._stop_reason and not self._manifest_hydration_blocked:
                self._assemble_bundles()
                self._emit_diagnostic(
                    rule_id="ch_partial_bundle_checkpoint",
                    reason=(
                        "derived transition bundles were assembled from the partial "
                        f"frontier after resumable stop {self._stop_reason!r}; "
                        "source completeness and replay authorization remain unchanged"
                    ),
                    locator=f"farchive://ch/acquisition/{self._state.epoch}/partial-bundles",
                    url="https://fedlex.data.admin.ch/sparqlendpoint",
                    blocking=False,
                )
            self._state = replace(self._state, stopped_reason=self._stop_reason)
            self._checkpoint()
            self._write_derived_manifests()
            summary = self._summary()
            _atomic_write_json(self.manifest_dir / "evidence_pack_summary.json", summary.to_jsonable())
            return summary
        finally:
            if opened_here:
                archive.close()

    def _lanes(self) -> tuple[CHAcquisitionLane, ...]:
        if self.options.lane is CHAcquisitionLane.ALL:
            return (
                CHAcquisitionLane.ONTOLOGY,
                CHAcquisitionLane.VOCABULARIES,
                CHAcquisitionLane.IMPACTS,
                CHAcquisitionLane.VERSIONS,
                CHAcquisitionLane.MANIFESTATIONS,
            )
        return (self.options.lane,)

    def _targeted_lane_resume(self, lane: CHAcquisitionLane) -> bool:
        """Allow an explicit cohort selector to extend a completed lane.

        A completed broad lane is normally skipped on resume.  Targeted
        source-completeness work is different: an operator may deliberately
        add one more impact work or manifestation work to the same manifest
        after the first cohort member was archived.  The typed IDs and
        content-addressed archive still make a repeated request deduplicable;
        silently refusing the explicit selector would leave the cohort
        incomplete while reporting a misleading completed lane.
        """

        return (
            lane is CHAcquisitionLane.IMPACTS
            and self.options.impact_source_work is not None
        ) or (
            lane is CHAcquisitionLane.MANIFESTATIONS
            and self.options.manifestation_work is not None
        )

    def _load_state(self) -> CHAcquisitionFrontierState:
        if not self._state_path.exists():
            epoch = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            return CHAcquisitionFrontierState(epoch=epoch)
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._emit_diagnostic(
                rule_id="ch_frontier_checkpoint_unreadable",
                reason=f"frontier checkpoint could not be loaded: {exc}",
                locator=str(self._state_path),
                url=str(self._state_path),
                blocking=True,
            )
            epoch = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            return CHAcquisitionFrontierState(epoch=epoch)
        if not isinstance(raw, dict) or raw.get("schema") != "lawvm.ch.acquisition_frontier_state.v0":
            self._emit_diagnostic(
                rule_id="ch_frontier_checkpoint_schema_mismatch",
                reason="checkpoint schema is not the Swiss frontier schema",
                locator=str(self._state_path),
                url=str(self._state_path),
                blocking=True,
            )
            epoch = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            return CHAcquisitionFrontierState(epoch=epoch)

        def strings(name: str) -> tuple[str, ...]:
            value = raw.get(name, [])
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise CHAcquisitionParseError(f"checkpoint field {name} is not string[]")
            return tuple(value)

        epoch = raw.get("epoch")
        requests = raw.get("requests_consumed", 0)
        hydration_blocked = raw.get("hydration_blocked")
        try:
            if hydration_blocked is not None and type(hydration_blocked) is not bool:
                raise CHAcquisitionParseError("checkpoint hydration_blocked is not bool or null")
            if not isinstance(epoch, str) or not epoch or not isinstance(requests, int) or requests < 0:
                raise CHAcquisitionParseError("checkpoint epoch/request count is invalid")
            return CHAcquisitionFrontierState(
                epoch=epoch,
                completed_lanes=strings("completed_lanes"),
                last_impact_uri=raw.get("last_impact_uri", "") if isinstance(raw.get("last_impact_uri", ""), str) else "",
                last_ontology_key=raw.get("last_ontology_key", "") if isinstance(raw.get("last_ontology_key", ""), str) else "",
                last_vocabulary_key=raw.get("last_vocabulary_key", "") if isinstance(raw.get("last_vocabulary_key", ""), str) else "",
                queued_work_uris=strings("queued_work_uris"),
                queued_consolidation_uris=strings("queued_consolidation_uris"),
                queued_manifestation_uris=strings("queued_manifestation_uris"),
                completed_manifestation_work_uris=strings("completed_manifestation_work_uris"),
                completed_snapshot_ids=strings("completed_snapshot_ids"),
                completed_artifact_hashes=strings("completed_artifact_hashes"),
                failed_locators=strings("failed_locators"),
                unresolved_version_uris=strings("unresolved_version_uris"),
                requests_consumed=requests,
                stopped_reason=raw.get("stopped_reason", "") if isinstance(raw.get("stopped_reason", ""), str) else "",
                hydration_blocked=hydration_blocked,
            )
        except CHAcquisitionParseError as exc:
            self._emit_diagnostic(
                rule_id="ch_frontier_checkpoint_invalid",
                reason=str(exc),
                locator=str(self._state_path),
                url=str(self._state_path),
                blocking=True,
            )
            epoch = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            return CHAcquisitionFrontierState(epoch=epoch)

    def _checkpoint(self) -> None:
        # Keep serialized evidence deterministic while avoiding an O(N²)
        # ``sorted(set(existing + one))`` rebuild on every artifact.  The
        # monotone set is only an orchestration index; the checkpoint remains
        # the typed, sorted tuple consumed on resume.
        self._completed_artifact_hashes.update(self._state.completed_artifact_hashes)
        self._state = replace(
            self._state,
            requests_consumed=self._request_count,
            hydration_blocked=self._manifest_hydration_blocked,
            completed_artifact_hashes=tuple(sorted(self._completed_artifact_hashes)),
        )
        _atomic_write_json(self._state_path, self._state.to_jsonable())

    def _archive_writer(self) -> CHArchiveWriter:
        if self.archive is None:
            raise CHSourceContractError("ch_acquisition.archive_not_open")
        return cast(CHArchiveWriter, self.archive)

    def _store_version(self, version: CHConsolidationVersion) -> None:
        """Store one version and maintain the abstract-scoped lookup index."""

        self._versions[version.version_uri] = version
        self._versions_by_abstract.setdefault(version.abstract_uri, {})[version.version_uri] = version

    def _mark_lane_complete(self, lane: CHAcquisitionLane) -> None:
        completed = _stable_unique((*self._state.completed_lanes, lane.value))
        self._state = replace(self._state, completed_lanes=completed, stopped_reason="")
        self._checkpoint()

    def _invalidate_lane_completion(self, lane: CHAcquisitionLane) -> None:
        """Reopen a dependent lane when a later source page adds work.

        A targeted manifestation cohort may legitimately mark its lane
        complete before the broad impact/version frontier is known.  Once a
        new impact or version queues another source work, retaining that
        completion bit would make a later ``--lane all`` resume skip the new
        work.  The reopen is an orchestration receipt only; it grants no
        semantic or replay authority.
        """

        if lane.value not in self._state.completed_lanes:
            return
        self._state = replace(
            self._state,
            completed_lanes=tuple(
                item for item in self._state.completed_lanes if item != lane.value
            ),
        )
        self._checkpoint()
        self._emit_diagnostic(
            rule_id="ch_lane_reopened_for_new_work",
            reason=f"completed {lane.value} lane reopened because a later source frontier added work",
            locator=f"farchive://ch/acquisition/{self._state.epoch}/frontier",
            url="https://fedlex.data.admin.ch/sparqlendpoint",
            blocking=False,
            family="orchestration",
        )

    def _reopen_manifestation_work(self, work_uri: str) -> None:
        """Requeue a work when a later graph row adds evidence for it.

        The manifestation cursor records a successfully parsed graph query,
        not permanent source identity. If a later impact/version page adds a
        new witness for the same work URI, clear that cursor entry and retain
        an orchestration receipt so the next manifestation pass refreshes the
        exact source snapshot.
        """

        if work_uri not in self._state.completed_manifestation_work_uris:
            return
        self._state = replace(
            self._state,
            completed_manifestation_work_uris=tuple(
                item
                for item in self._state.completed_manifestation_work_uris
                if item != work_uri
            ),
            queued_manifestation_uris=_stable_unique(
                (*self._state.queued_manifestation_uris, work_uri)
            ),
        )
        self._checkpoint()
        self._emit_diagnostic(
            rule_id="ch_manifestation_work_reopened_for_new_evidence",
            reason=(
                f"manifestation work {work_uri} was requeued after a later "
                "impact/version witness arrived"
            ),
            locator=f"farchive://ch/acquisition/{self._state.epoch}/frontier",
            url=work_uri,
            blocking=False,
            family="orchestration",
        )

    @staticmethod
    def _transition_subject(impact: CHImpactWitness) -> _TransitionSubject | None:
        resulting = impact.resolved_consolidation_uri or impact.consolidated_by_uri
        if resulting is None:
            return None
        return _TransitionSubject(
            target_work_uri=impact.target_work_uri,
            resulting_consolidation_uri=resulting,
            applicability_date=impact.impact_date,
        )

    def _mark_impact_dirty(self, impact: CHImpactWitness) -> None:
        """Mark only the transition whose evidence changed for reassembly."""

        subject = self._transition_subject(impact)
        if subject is not None:
            self._dirty_transition_subjects.add(subject)

    def _mark_target_dirty(self, target_work_uri: str) -> None:
        for impact in self._impacts:
            if impact.target_work_uri == target_work_uri:
                self._mark_impact_dirty(impact)

    def _mark_artifact_dirty(self, artifact: CHArtifactWitness) -> None:
        """Connect a newly attached source/version artifact to its transitions."""

        if artifact.artifact_role is CHArtifactRole.CLASSIFIED_XML:
            for version in self._versions.values():
                if version.version_uri == artifact.work_uri:
                    self._mark_target_dirty(version.abstract_uri)
            return
        for impact in self._impacts:
            if impact.source_work_uri == artifact.work_uri:
                self._mark_impact_dirty(impact)

    @staticmethod
    def _has_language_xml_triplet(
        artifacts: Sequence[CHArtifactWitness],
        *,
        artifact_role: CHArtifactRole,
    ) -> bool:
        """Whether persisted evidence covers the required DE/FR/IT XML set."""

        return {
            artifact.language
            for artifact in artifacts
            if artifact.artifact_role is artifact_role
            and artifact.media_type.split(";", 1)[0].strip().lower()
            in {"application/xml", "text/xml"}
        } == set(CH_SUPPORTED_LANGUAGES)

    def _mark_stale_incomplete_bundles_dirty(self) -> None:
        """Reopen incomplete receipts when later persisted evidence closes them.

        A process may stop after artifact hydration but before the derived
        transition assembly pass.  On the next invocation the bundle receipt
        is still present, so the normal ``persisted_bundle_ids`` fast path
        would otherwise leave a source-complete transition invisible forever.
        This is an orchestration repair only: source completeness is still
        recomputed by ``assemble_transition_bundle`` from typed witnesses.
        """

        source_triplets = {
            work_uri
            for work_uri, artifacts in self._source_artifacts.items()
            if self._has_language_xml_triplet(
                artifacts,
                artifact_role=CHArtifactRole.OFFICIAL_XML,
            )
        }
        version_triplets = {
            version_uri
            for version_uri, artifacts in self._version_artifacts.items()
            if self._has_language_xml_triplet(
                artifacts,
                artifact_role=CHArtifactRole.CLASSIFIED_XML,
            )
        }
        if not source_triplets or not version_triplets:
            return
        for impact in self._impacts:
            if impact.source_work_uri not in source_triplets:
                continue
            subject = self._transition_subject(impact)
            if subject is None or subject not in self._persisted_incomplete_bundle_subjects:
                continue
            before_versions = self._versions_by_abstract.get(subject.target_work_uri, {})
            before = tuple(
                version
                for version in before_versions.values()
                if version.applies_at(subject.applicability_date - timedelta(days=1))
            )
            after = self._versions.get(subject.resulting_consolidation_uri)
            if len(before) == 1 and before[0].version_uri in version_triplets and (
                after is not None and after.version_uri in version_triplets
            ):
                self._dirty_transition_subjects.add(subject)

    def _version_binding_is_ambiguous(self, version_uri: str) -> bool:
        """Return whether the evidence ledger already owns this URI's ambiguity.

        Version rows are validated before bundle assembly.  A later assembly
        pass must not relabel the same missing admitted version as a generic
        unresolved subdivision path when the archived diagnostic already
        proves a conflicting applicability/publication binding.  This helper
        consults typed diagnostics only to suppress a duplicate residual; it
        never admits a version or changes the transition's nonclaim state.
        """

        return any(
            diagnostic.blocking
            and diagnostic.url == version_uri
            and diagnostic.rule_id
            in {"ch_version_binding_ambiguous", "ch_source_version_binding_ambiguous"}
            for diagnostic in self._diagnostics
        )

    def _pending_resulting_version_uris(self) -> tuple[str, ...]:
        """Return exact resulting versions still requiring a graph query.

        A persisted ambiguity is already an owned blocking residual.  It must
        not be reclassified as an unfinished lane on every resumable restart;
        querying the same conflicting publication rows again cannot strengthen
        the evidence ledger.
        """

        return tuple(
            sorted(
                uri
                for uri in self._resulting_consolidation_uris
                if uri not in self._versions
                and not self._version_binding_is_ambiguous(uri)
            )
        )

    def _set_stop(self, reason: str) -> None:
        if not self._stop_reason:
            self._stop_reason = reason
            self._state = replace(self._state, stopped_reason=reason)
            self._checkpoint()

    def _emit_diagnostic(
        self,
        *,
        rule_id: str,
        reason: str,
        locator: str,
        url: str,
        status_code: int = 0,
        blocking: bool = False,
        family: str = "source_pathology",
        phase: str = "acquisition",
    ) -> CHAcquisitionDiagnostic:
        # Source excerpts are deliberately carried in diagnostics, but a
        # SPARQL literal may end in whitespace.  Normalize only the carrier
        # boundary (not the excerpt's interior) so the typed diagnostic
        # contract can own the record without dropping the witness.
        bounded_reason = reason[:2000].strip()
        if not bounded_reason:
            raise CHSourceContractError("ch_acquisition.diagnostic_reason_empty")
        diagnostic = CHAcquisitionDiagnostic(
            rule_id=rule_id,
            phase=phase,
            family=family,
            reason=bounded_reason,
            locator=locator,
            url=url,
            status_code=status_code,
            blocking=blocking,
            strict_disposition="block" if blocking else "record",
        )
        diagnostic_key = self._diagnostic_key(diagnostic)
        if diagnostic_key in self._persisted_diagnostic_keys:
            return diagnostic
        self._persisted_diagnostic_keys.add(diagnostic_key)
        self._diagnostics.append(diagnostic)
        self._counters.diagnostics += 1
        _append_jsonl(self.manifest_dir / "acquisition_diagnostics.jsonl", diagnostic.to_jsonable())
        return diagnostic

    @staticmethod
    def _diagnostic_key(
        diagnostic: CHAcquisitionDiagnostic,
    ) -> tuple[str, str, str, str, str, str, int, bool, str]:
        return (
            diagnostic.rule_id,
            diagnostic.phase,
            diagnostic.family,
            diagnostic.reason,
            diagnostic.locator,
            diagnostic.url,
            diagnostic.status_code,
            diagnostic.blocking,
            diagnostic.strict_disposition,
        )

    def _write_static_manifests(self) -> None:
        for name in (
            "acquisition_diagnostics.jsonl",
            "artifact_manifest.jsonl",
            "impact_witnesses.jsonl",
            "inventory_rows.jsonl",
            "consolidation_versions.jsonl",
            "vocabulary_concepts.jsonl",
            "ontology_rows.jsonl",
            "transition_candidates.jsonl",
            "transition_bundles.jsonl",
            "findings.jsonl",
        ):
            path = self.manifest_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch(exist_ok=True)
        _atomic_write_json(
            self.manifest_dir / "source_registry.json",
            {
                "schema": "lawvm.ch.source_registry.v0",
                "jurisdiction": "ch",
                "scope": "Switzerland — Federal law",
                "publication_boundary": "2022-05-30",
                "languages": ["de", "fr", "it"],
                "fedlex_sparql_endpoint": "https://fedlex.data.admin.ch/sparqlendpoint",
                "ontology_namespace": CH_ONTOLOGY_NAMESPACE,
                "replay_claim": False,
            },
        )

    @staticmethod
    def _json_text(row: Mapping[str, object], name: str, *, allow_empty: bool = False) -> str:
        value = row.get(name)
        if not isinstance(value, str) or (not allow_empty and not value.strip()):
            raise CHAcquisitionParseError(f"manifest field {name} is not a non-empty string")
        return value

    @staticmethod
    def _json_bool(row: Mapping[str, object], name: str) -> bool:
        value = row.get(name)
        if type(value) is not bool:
            raise CHAcquisitionParseError(f"manifest field {name} is not bool")
        return value

    @staticmethod
    def _json_int(row: Mapping[str, object], name: str) -> int:
        value = row.get(name)
        if type(value) is not int:
            raise CHAcquisitionParseError(f"manifest field {name} is not int")
        return value

    @classmethod
    def _snapshot_from_manifest(cls, row: Mapping[str, object]) -> CHSourceSnapshot:
        return CHSourceSnapshot(
            source_uri=cls._json_text(row, "source_uri"),
            source_role=CHSourceRole(cls._json_text(row, "source_role")),
            archive_locator=cls._json_text(row, "archive_locator"),
            retrieved_at=cls._json_text(row, "retrieved_at"),
            sha256=cls._json_text(row, "sha256"),
            byte_length=cls._json_int(row, "byte_length"),
        )

    @classmethod
    def _artifact_from_manifest(cls, row: Mapping[str, object]) -> CHArtifactWitness:
        return CHArtifactWitness(
            work_uri=cls._json_text(row, "work_uri"),
            expression_uri=cls._json_text(row, "expression_uri"),
            manifestation_uri=cls._json_text(row, "manifestation_uri"),
            exemplar_uri=cls._json_text(row, "exemplar_uri"),
            exemplar_relation=CHManifestationRelation(cls._json_text(row, "exemplar_relation")),
            language=CHLanguage(cls._json_text(row, "language")),
            media_type=cls._json_text(row, "media_type"),
            source_role=CHSourceRole(cls._json_text(row, "source_role")),
            artifact_role=CHArtifactRole(cls._json_text(row, "artifact_role")),
            retrieved_at=cls._json_text(row, "retrieved_at"),
            archive_locator=cls._json_text(row, "archive_locator"),
            sha256=cls._json_text(row, "sha256"),
            byte_length=cls._json_int(row, "byte_length"),
        )

    @classmethod
    def _impact_from_manifest(cls, row: Mapping[str, object]) -> CHImpactWitness:
        labels_raw = row.get("impact_type_labels", [])
        if not isinstance(labels_raw, list):
            raise CHAcquisitionParseError("manifest field impact_type_labels is not a list")
        labels: list[tuple[str, str]] = []
        for item in labels_raw:
            if not isinstance(item, dict):
                raise CHAcquisitionParseError("impact_type_labels row is not an object")
            item_mapping = cast(Mapping[str, object], item)
            language = item_mapping.get("language")
            label = item_mapping.get("label")
            if not isinstance(language, str) or not isinstance(label, str):
                raise CHAcquisitionParseError("impact_type_labels row lacks language/label")
            labels.append((language, label))
        impact_type_label = row.get("impact_type_label")
        historical = row.get("historical_impact")
        if historical is not None and type(historical) is not bool:
            raise CHAcquisitionParseError("manifest historical_impact is not bool|null")
        optional_text_fields = (
            "impact_type_uri",
            "information_source_uri",
            "consolidated_by_uri",
            "resolved_consolidation_uri",
            "target_subdivision_type",
            "target_subdivision_label",
        )
        values: dict[str, str | None] = {}
        for field_name in optional_text_fields:
            value = row.get(field_name)
            if value is not None and not isinstance(value, str):
                raise CHAcquisitionParseError(f"manifest field {field_name} is not string|null")
            values[field_name] = value
        return CHImpactWitness(
            impact_uri=cls._json_text(row, "impact_uri"),
            source_node_uri=cls._json_text(row, "source_node_uri"),
            source_work_uri=cls._json_text(row, "source_work_uri"),
            target_node_uri=cls._json_text(row, "target_node_uri"),
            target_work_uri=cls._json_text(row, "target_work_uri"),
            impact_date=_date_literal(cls._json_text(row, "impact_date"), "manifest impact_date"),
            impact_type_uri=values["impact_type_uri"],
            impact_type_label=impact_type_label if isinstance(impact_type_label, str) else None,
            information_source_uri=values["information_source_uri"],
            consolidated_by_uri=values["consolidated_by_uri"],
            historical_impact=historical,
            target_subdivision_type=values["target_subdivision_type"],
            target_subdivision_label=values["target_subdivision_label"],
            raw_response_locator=cls._json_text(row, "raw_response_locator"),
            resolved_consolidation_uri=values["resolved_consolidation_uri"],
            impact_type_labels=tuple(sorted(labels)),
        )

    def _accept_persisted_impact_id(
        self,
        row: Mapping[str, object],
        witness: CHImpactWitness,
        *,
        locator: str,
    ) -> None:
        """Validate a persisted impact ID and retain an explicit v0 crosswalk.

        The current ID is intrinsic graph identity.  A bounded earlier
        tranche included enrichment fields in that hash; accepting that ID is
        a migration seam only, with the old/new pair retained as a diagnostic
        and never silently re-keyed as legal state.
        """

        stored = row.get("impact_id")
        if stored == witness.impact_id:
            return
        if stored == witness.legacy_impact_id:
            self._emit_diagnostic(
                rule_id="ch_manifest_impact_identity_crosswalk",
                reason=f"legacy impact identity {stored} crosswalked to stable {witness.impact_id}",
                locator=locator,
                url=witness.impact_uri,
                blocking=False,
                family="identity_migration",
            )
            return
        raise CHAcquisitionParseError("impact_id does not match current or legacy derived identity")

    @classmethod
    def _finding_from_manifest(cls, row: Mapping[str, object]) -> CHFinding:
        return CHFinding(
            rule_id=cls._json_text(row, "rule_id"),
            phase=cls._json_text(row, "phase"),
            family=cls._json_text(row, "family"),
            reason=cls._json_text(row, "reason"),
            blocking=cls._json_bool(row, "blocking"),
            strict_disposition=cls._json_text(row, "strict_disposition"),
            source_locator=cls._json_text(row, "source_locator"),
            source_excerpt=cls._json_text(row, "source_excerpt", allow_empty=True),
        )

    @staticmethod
    def _finding_key(finding: CHFinding) -> tuple[str, str, str, str, str, str]:
        return (
            finding.rule_id,
            finding.phase,
            finding.family,
            finding.reason,
            finding.source_locator,
            finding.source_excerpt,
        )

    @classmethod
    def _inventory_from_manifest(cls, row: Mapping[str, object]) -> CHImpactInventoryRow:
        raw_witness = row.get("impact")
        raw_findings = row.get("findings")
        if not isinstance(raw_witness, dict) or not isinstance(raw_findings, list):
            raise CHAcquisitionParseError("inventory row lacks typed impact/findings")
        witness_mapping = cast(Mapping[str, object], raw_witness)
        finding_mappings = tuple(
            cast(Mapping[str, object], item)
            for item in raw_findings
            if isinstance(item, dict)
        )
        findings = tuple(
            cls._finding_from_manifest(item)
            for item in finding_mappings
        )
        if len(findings) != len(raw_findings):
            raise CHAcquisitionParseError("inventory findings contain a non-object row")
        return CHImpactInventoryRow(
            cls._impact_from_manifest(witness_mapping),
            CHImpactDisposition(cls._json_text(row, "disposition")),
            findings,
        )

    @classmethod
    def _vocabulary_from_manifest(cls, row: Mapping[str, object]) -> CHVocabularyConcept:
        optional = row.get("notation")
        if optional is not None and not isinstance(optional, str):
            raise CHAcquisitionParseError("vocabulary notation is not string|null")
        label = row.get("label")
        if label is not None and not isinstance(label, str):
            raise CHAcquisitionParseError("vocabulary label is not string|null")
        label_language = row.get("label_language")
        if label_language is not None and not isinstance(label_language, str):
            raise CHAcquisitionParseError("vocabulary label_language is not string|null")
        return CHVocabularyConcept(
            scheme_uri=cls._json_text(row, "scheme_uri"),
            concept_uri=cls._json_text(row, "concept_uri"),
            notation=optional,
            label=label,
            label_language=label_language,
            snapshot_id=cls._json_text(row, "snapshot_id"),
            concept_kind=CHVocabularyConceptKind(cls._json_text(row, "concept_kind")),
        )

    @classmethod
    def _version_from_manifest(cls, row: Mapping[str, object]) -> CHConsolidationVersion:
        expression_ids = row.get("expression_artifact_ids")
        if not isinstance(expression_ids, list) or not all(isinstance(item, str) for item in expression_ids):
            raise CHAcquisitionParseError("version expression_artifact_ids is not string[]")
        applicable_through = row.get("applicable_through")
        published = row.get("published")
        if applicable_through is not None and not isinstance(applicable_through, str):
            raise CHAcquisitionParseError("version applicable_through is not string|null")
        if published is not None and not isinstance(published, str):
            raise CHAcquisitionParseError("version published is not string|null")
        expression_id_values = tuple(cast(str, item) for item in expression_ids)
        return CHConsolidationVersion(
            version_uri=cls._json_text(row, "version_uri"),
            abstract_uri=cls._json_text(row, "abstract_uri"),
            applicable_from=_date_literal(cls._json_text(row, "applicable_from"), "manifest applicable_from"),
            applicable_through=_date_literal(applicable_through, "manifest applicable_through") if applicable_through else None,
            published=_date_literal(published, "manifest published") if published else None,
            expression_artifact_ids=expression_id_values,
        )

    def _manifest_rows(self, name: str) -> tuple[Mapping[str, object], ...]:
        path = self.manifest_dir / name
        if not path.exists():
            return ()
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            self._manifest_hydration_blocked = True
            self._emit_diagnostic(
                rule_id="ch_manifest_file_unreadable",
                reason=f"{name}: persisted manifest cannot be read: {exc}",
                locator=str(path),
                url=str(path),
                blocking=True,
            )
            return ()
        rows: list[Mapping[str, object]] = []
        for line_number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_row_unreadable",
                    reason=f"{name}:{line_number}: JSON is unreadable: {exc}",
                    locator=str(path),
                    url=str(path),
                    blocking=True,
                )
                continue
            if not isinstance(value, dict):
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_row_not_object",
                    reason=f"{name}:{line_number}: manifest row is not an object",
                    locator=str(path),
                    url=str(path),
                    blocking=True,
                )
                continue
            rows.append(value)
        return tuple(rows)

    def _hydrate_manifests(self) -> None:
        """Hydrate and validate persisted typed rows before resuming a lane.

        A frontier checkpoint alone is not semantic state: a completed lane
        must reload the exact rows it produced, validate their derived IDs,
        and rebuild the in-memory joins before another lane or bundle assembly
        runs.  Any malformed/conflicting row remains a blocking diagnostic and
        prevents the runner from claiming completion.
        """

        for row in self._manifest_rows("acquisition_diagnostics.jsonl"):
            try:
                diagnostic = CHAcquisitionDiagnostic(
                    rule_id=self._json_text(row, "rule_id"),
                    phase=self._json_text(row, "phase"),
                    family=self._json_text(row, "family"),
                    reason=self._json_text(row, "reason"),
                    locator=self._json_text(row, "locator"),
                    url=self._json_text(row, "url"),
                    status_code=self._json_int(row, "status_code"),
                    blocking=self._json_bool(row, "blocking"),
                    strict_disposition=self._json_text(row, "strict_disposition"),
                )
            except (CHAcquisitionParseError, CHSourceContractError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_diagnostic_unreadable",
                    reason=f"persisted diagnostic is invalid: {exc}",
                    locator=str(self.manifest_dir / "acquisition_diagnostics.jsonl"),
                    url=str(self.manifest_dir / "acquisition_diagnostics.jsonl"),
                    blocking=True,
                )
                continue
            self._diagnostics.append(diagnostic)
            self._persisted_diagnostic_keys.add(self._diagnostic_key(diagnostic))

        for row in self._manifest_rows("artifact_manifest.jsonl"):
            schema = row.get("schema")
            try:
                if schema == "lawvm.ch.source_snapshot.v0":
                    snapshot = self._snapshot_from_manifest(row)
                    if snapshot.snapshot_id in self._persisted_snapshot_ids:
                        continue
                    persisted = row.get("snapshot_id")
                    if persisted != snapshot.snapshot_id:
                        raise CHAcquisitionParseError("snapshot_id does not match derived identity")
                    self._persisted_snapshot_ids.add(snapshot.snapshot_id)
                    self._counters.snapshots += 1
                    continue
                if schema != "lawvm.ch.artifact_witness.v0":
                    raise CHAcquisitionParseError(f"unsupported artifact manifest schema {schema!r}")
                artifact = self._artifact_from_manifest(row)
                if row.get("artifact_id") != artifact.artifact_id:
                    raise CHAcquisitionParseError("artifact_id does not match derived identity")
                if artifact.artifact_id in self._persisted_artifact_ids:
                    continue
                self._persisted_artifact_ids.add(artifact.artifact_id)
                self._counters.artifacts_cached += 1
                target = self._version_artifacts if artifact.artifact_role is CHArtifactRole.CLASSIFIED_XML else self._source_artifacts
                target.setdefault(artifact.work_uri, []).append(artifact)
                self._completed_artifact_hashes.add(artifact.sha256)
            except (CHAcquisitionParseError, CHSourceContractError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_artifact_unreadable",
                    reason=f"persisted artifact row is invalid: {exc}",
                    locator=str(self.manifest_dir / "artifact_manifest.jsonl"),
                    url=str(self.manifest_dir / "artifact_manifest.jsonl"),
                    blocking=True,
                )

        # ``completed_artifact_hashes`` is an append-only frontier receipt.
        # Serialize it once after the manifest pass rather than sorting the
        # growing tuple for every hydrated artifact.
        self._state = replace(
            self._state,
            completed_artifact_hashes=tuple(sorted(self._completed_artifact_hashes)),
        )

        for row in self._manifest_rows("impact_witnesses.jsonl"):
            try:
                witness = self._impact_from_manifest(row)
                self._accept_persisted_impact_id(
                    row,
                    witness,
                    locator=str(self.manifest_dir / "impact_witnesses.jsonl"),
                )
                if witness.impact_id in self._persisted_impact_ids:
                    continue
                self._persisted_impact_ids.add(witness.impact_id)
                self._impacts.append(witness)
                self._impact_work_uris.add(witness.source_work_uri)
                self._target_abstract_uris.add(witness.target_work_uri)
                if witness.resolved_consolidation_uri is not None:
                    self._resulting_consolidation_uris.add(witness.resolved_consolidation_uri)
                    self._resulting_consolidation_abstracts.setdefault(
                        witness.resolved_consolidation_uri, set()
                    ).add(witness.target_work_uri)
                self._counters.impacts += 1
            except (CHAcquisitionParseError, CHSourceContractError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_impact_unreadable",
                    reason=f"persisted impact row is invalid: {exc}",
                    locator=str(self.manifest_dir / "impact_witnesses.jsonl"),
                    url=str(self.manifest_dir / "impact_witnesses.jsonl"),
                    blocking=True,
                )

        for row in self._manifest_rows("inventory_rows.jsonl"):
            try:
                inventory = self._inventory_from_manifest(row)
                raw_witness = row.get("impact")
                if not isinstance(raw_witness, dict):
                    raise CHAcquisitionParseError("inventory row lacks typed impact/findings")
                self._accept_persisted_impact_id(
                    cast(Mapping[str, object], raw_witness),
                    inventory.witness,
                    locator=str(self.manifest_dir / "inventory_rows.jsonl"),
                )
                if row.get("impact_id") != inventory.witness.impact_id:
                    if row.get("impact_id") == inventory.witness.legacy_impact_id:
                        self._emit_diagnostic(
                            rule_id="ch_manifest_inventory_identity_crosswalk",
                            reason=(
                                f"legacy inventory identity {row.get('impact_id')} "
                                f"crosswalked to stable {inventory.witness.impact_id}"
                            ),
                            locator=str(self.manifest_dir / "inventory_rows.jsonl"),
                            url=inventory.witness.impact_uri,
                            blocking=False,
                            family="identity_migration",
                        )
                    else:
                        raise CHAcquisitionParseError(
                            "inventory impact_id does not match current or legacy derived identity"
                        )
                prior_inventory = self._inventory_by_impact_id.get(inventory.witness.impact_id)
                if prior_inventory is not None and prior_inventory != inventory:
                    raise CHAcquisitionParseError(
                        "two persisted inventory rows disagree for one impact ID"
                    )
                if prior_inventory is not None:
                    continue
                self._persisted_inventory_ids.add(inventory.witness.impact_id)
                self._inventory.append(inventory)
                self._inventory_by_impact_id[inventory.witness.impact_id] = inventory
                self._counters.inventory_rows += 1
            except (CHAcquisitionParseError, CHSourceContractError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_inventory_unreadable",
                    reason=f"persisted inventory row is invalid: {exc}",
                    locator=str(self.manifest_dir / "inventory_rows.jsonl"),
                    url=str(self.manifest_dir / "inventory_rows.jsonl"),
                    blocking=True,
                )

        for row in self._manifest_rows("vocabulary_concepts.jsonl"):
            try:
                concept = self._vocabulary_from_manifest(row)
                if row.get("concept_id") != concept.concept_id:
                    raise CHAcquisitionParseError("concept_id does not match derived identity")
                if concept.concept_id in self._persisted_vocabulary_ids:
                    continue
                self._persisted_vocabulary_ids.add(concept.concept_id)
                self._vocab.append(concept)
                self._counters.vocabulary_concepts += 1
            except (CHAcquisitionParseError, CHSourceContractError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_vocabulary_unreadable",
                    reason=f"persisted vocabulary row is invalid: {exc}",
                    locator=str(self.manifest_dir / "vocabulary_concepts.jsonl"),
                    url=str(self.manifest_dir / "vocabulary_concepts.jsonl"),
                    blocking=True,
                )

        queued_manifestation_uris = set(self._state.queued_manifestation_uris)
        for row in self._manifest_rows("consolidation_versions.jsonl"):
            try:
                version = self._version_from_manifest(row)
                stored_version_id = row.get("version_id")
                if stored_version_id != version.version_id:
                    if stored_version_id != version.legacy_version_id:
                        raise CHAcquisitionParseError("version_id does not match current or legacy derived identity")
                    self._emit_diagnostic(
                        rule_id="ch_manifest_version_identity_crosswalk",
                        reason=(
                            f"legacy version identity {stored_version_id} crosswalked to "
                            f"stable {version.version_id}; expression artifacts are enrichment"
                        ),
                        locator=version.version_uri,
                        url=version.version_uri,
                        blocking=False,
                        family="identity_migration",
                    )
                prior = self._versions.get(version.version_uri)
                if prior is not None and prior != version:
                    if prior._identity_dict() == version._identity_dict():
                        merged = CHConsolidationVersion(
                            version_uri=version.version_uri,
                            abstract_uri=version.abstract_uri,
                            applicable_from=version.applicable_from,
                            applicable_through=version.applicable_through,
                            published=version.published,
                            expression_artifact_ids=_stable_unique(
                                (*prior.expression_artifact_ids, *version.expression_artifact_ids)
                            ),
                        )
                        self._store_version(merged)
                        self._emit_diagnostic(
                            rule_id="ch_manifest_version_enrichment_merge",
                            reason=(
                                "duplicate persisted version rows share one intrinsic graph/time "
                                "identity; expression artifact evidence was merged without re-keying"
                            ),
                            locator=version.version_uri,
                            url=version.version_uri,
                            blocking=False,
                            family="identity_migration",
                        )
                        self._persisted_version_ids.add(merged.version_id)
                        continue
                    self._manifest_hydration_blocked = True
                    self._emit_diagnostic(
                        rule_id="ch_manifest_version_conflict",
                        reason="two persisted version rows disagree for one version URI",
                        locator=version.version_uri,
                        url=version.version_uri,
                        blocking=True,
                    )
                    continue
                if prior is None:
                    self._store_version(version)
                    self._persisted_version_ids.add(version.version_id)
                    self._counters.versions += 1
                    self._target_abstract_uris.add(version.abstract_uri)
                    queued_manifestation_uris.add(version.version_uri)
                else:
                    self._persisted_version_ids.add(version.version_id)
            except (CHAcquisitionParseError, CHSourceContractError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_version_unreadable",
                    reason=f"persisted version row is invalid: {exc}",
                    locator=str(self.manifest_dir / "consolidation_versions.jsonl"),
                    url=str(self.manifest_dir / "consolidation_versions.jsonl"),
                    blocking=True,
                )

        # Version hydration also appends to an append-only frontier.  Sorting
        # once preserves the canonical checkpoint order without an O(N²)
        # rebuild across thousands of version rows.
        self._state = replace(
            self._state,
            queued_manifestation_uris=tuple(sorted(queued_manifestation_uris)),
        )

        for row in self._manifest_rows("findings.jsonl"):
            try:
                finding = self._finding_from_manifest(row)
                key = self._finding_key(finding)
                if key in self._persisted_finding_keys:
                    continue
                self._persisted_finding_keys.add(key)
                self._findings.append(finding)
            except (CHAcquisitionParseError, CHSourceContractError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_finding_unreadable",
                    reason=f"persisted finding row is invalid: {exc}",
                    locator=str(self.manifest_dir / "findings.jsonl"),
                    url=str(self.manifest_dir / "findings.jsonl"),
                    blocking=True,
                )

        candidate_subjects: dict[str, _TransitionSubject] = {}
        for row in self._manifest_rows("transition_candidates.jsonl"):
            try:
                bundle_id = self._json_text(row, "bundle_id")
                raw_key = row.get("key")
                if not isinstance(raw_key, Mapping):
                    raise CHAcquisitionParseError("candidate key is not an object")
                key = cast(Mapping[str, object], raw_key)
                candidate_subjects[bundle_id] = _TransitionSubject(
                    target_work_uri=self._json_text(key, "target_consolidation_abstract_uri"),
                    resulting_consolidation_uri=self._json_text(key, "resulting_consolidation_uri"),
                    applicability_date=_date_literal(
                        self._json_text(key, "applicability_date"),
                        "candidate applicability_date",
                    ),
                )
            except (CHAcquisitionParseError, ValueError) as exc:
                self._manifest_hydration_blocked = True
                self._emit_diagnostic(
                    rule_id="ch_manifest_transition_candidate_unreadable",
                    reason=f"persisted transition candidate is invalid: {exc}",
                    locator=str(self.manifest_dir / "transition_candidates.jsonl"),
                    url=str(self.manifest_dir / "transition_candidates.jsonl"),
                    blocking=True,
                )

        for row in self._manifest_rows("transition_bundles.jsonl"):
            bundle_id = row.get("bundle_id")
            if isinstance(bundle_id, str) and bundle_id.strip():
                if bundle_id not in self._persisted_bundle_ids:
                    self._persisted_bundle_ids.add(bundle_id)
                    self._counters.transition_bundles += 1
                if row.get("source_complete") is False:
                    raw_key = row.get("key")
                    if isinstance(raw_key, Mapping):
                        try:
                            key = cast(Mapping[str, object], raw_key)
                            self._persisted_incomplete_bundle_subjects.add(
                                _TransitionSubject(
                                    target_work_uri=self._json_text(
                                        key, "target_consolidation_abstract_uri"
                                    ),
                                    resulting_consolidation_uri=self._json_text(
                                        key, "resulting_consolidation_uri"
                                    ),
                                    applicability_date=_date_literal(
                                        self._json_text(key, "applicability_date"),
                                        "bundle applicability_date",
                                    ),
                                )
                            )
                        except (CHAcquisitionParseError, ValueError):
                            # The existing bundle receipt remains an opaque
                            # historical account; the typed candidate/bundle
                            # hydration paths own malformed-row diagnostics.
                            pass

        for bundle_id, subject in candidate_subjects.items():
            if bundle_id in self._persisted_bundle_ids:
                continue
            # Candidate and bundle are written as two conserved receipts.  A
            # process interruption between those writes is repairable from the
            # candidate's typed key; retain the interruption as evidence while
            # scheduling only this subject for the next assembly pass.
            self._dirty_transition_subjects.add(subject)
            self._emit_diagnostic(
                rule_id="ch_transition_bundle_receipt_missing",
                reason=(
                    "transition candidate receipt has no matching bundle receipt; "
                    "the typed candidate key is queued for deterministic repair"
                ),
                locator=f"farchive://ch/transition/{bundle_id}/bundle-receipt",
                url=subject.target_work_uri,
                blocking=False,
                family="source_pathology",
            )

        self._mark_stale_incomplete_bundles_dirty()

        pending_resulting_versions = self._pending_resulting_version_uris()
        if (
            pending_resulting_versions
            and CHAcquisitionLane.VERSIONS.value in self._state.completed_lanes
        ):
            # A legacy checkpoint may have completed the abstract-scoped
            # version lane before exact resulting-version closure existed.
            # Reopen that lane explicitly so the next all-lane invocation
            # executes the typed VALUES closure; do not silently treat the
            # historical completion bit as proof that those exact resources
            # were queried.
            self._state = replace(
                self._state,
                completed_lanes=tuple(
                    item
                    for item in self._state.completed_lanes
                    if item != CHAcquisitionLane.VERSIONS.value
                ),
            )
            self._emit_diagnostic(
                rule_id="ch_resulting_version_closure_reopened",
                reason=(
                    "legacy versions completion reopened because exact resulting "
                    f"version closure has {len(pending_resulting_versions)} unresolved "
                    "graph-proven URI(s)"
                ),
                locator=f"farchive://ch/acquisition/{self._state.epoch}/version-closure",
                url=pending_resulting_versions[0],
                blocking=False,
                family="orchestration",
            )

        self._state = replace(
            self._state,
            completed_snapshot_ids=_stable_unique(
                (*self._state.completed_snapshot_ids, *self._persisted_snapshot_ids)
            ),
            queued_work_uris=_stable_unique((*self._state.queued_work_uris, *self._impact_work_uris)),
            queued_consolidation_uris=_stable_unique((*self._state.queued_consolidation_uris, *self._target_abstract_uris)),
        )
        self._counters.diagnostics = len(self._diagnostics)
        self._counters.requests = self._state.requests_consumed

    def _write_derived_manifests(self) -> None:
        _atomic_write_json(
            self.manifest_dir / "inventory_manifest.json",
            {
                "schema": "lawvm.ch.inventory_manifest.v0",
                "rows": self._counters.inventory_rows,
                "accepted_candidates": sum(
                    1 for row in self._inventory if row.disposition.value == "accepted_candidate"
                ),
                "rejected_or_unresolved": sum(
                    1 for row in self._inventory if row.disposition.value != "accepted_candidate"
                ),
                "replay_claim": False,
            },
        )
        _atomic_write_json(
            self.manifest_dir / "vocabulary_manifest.json",
            {
                "schema": "lawvm.ch.vocabulary_manifest.v0",
                "concepts": self._counters.vocabulary_concepts,
                "unknown_concepts_are_unresolved": True,
                "replay_claim": False,
            },
        )
        _atomic_write_json(
            self.manifest_dir / "artifact_manifest.json",
            {
                "schema": "lawvm.ch.artifact_manifest.v0",
                "artifacts": sum(len(rows) for rows in self._source_artifacts.values())
                + sum(len(rows) for rows in self._version_artifacts.values()),
                "snapshots": self._counters.snapshots,
                "replay_claim": False,
            },
        )

    def _summary(self) -> CHAcquisitionSummary:
        from lawvm.switzerland.acquisition import resolve_ch_farchive_path

        db_path = str(self.options.db_path or resolve_ch_farchive_path()[0])
        return CHAcquisitionSummary(
            epoch=self._state.epoch,
            requests=self._counters.requests,
            snapshots=self._counters.snapshots,
            artifacts_stored=self._counters.artifacts_stored,
            artifacts_cached=self._counters.artifacts_cached,
            impacts=self._counters.impacts,
            inventory_rows=self._counters.inventory_rows,
            vocabulary_concepts=self._counters.vocabulary_concepts,
            versions=self._counters.versions,
            transition_bundles=self._counters.transition_bundles,
            diagnostics=self._counters.diagnostics,
            completed_lanes=self._state.completed_lanes,
            stopped_reason=self._stop_reason,
            manifest_dir=str(self.manifest_dir),
            db_path=db_path,
        )

    def _run_lane(self, lane: CHAcquisitionLane) -> None:
        if lane is CHAcquisitionLane.ONTOLOGY:
            self._run_ontology()
        elif lane is CHAcquisitionLane.VOCABULARIES:
            self._run_vocabularies()
        elif lane is CHAcquisitionLane.IMPACTS:
            self._run_impacts()
        elif lane is CHAcquisitionLane.VERSIONS:
            self._run_versions()
        elif lane is CHAcquisitionLane.MANIFESTATIONS:
            self._run_manifestations()
        else:
            raise ValueError(f"unsupported Swiss lane {lane}")

    def _request_query(
        self,
        *,
        lane: CHAcquisitionLane,
        query: str,
        source_role: CHSourceRole,
        page: int,
    ) -> _QueryResult | None:
        if self._last_request_at:
            elapsed = time.monotonic() - self._last_request_at
            if elapsed < self.options.delay_seconds:
                time.sleep(self.options.delay_seconds - elapsed)
        for attempt in range(self.options.max_retries + 1):
            if (
                self.options.request_budget is not None
                and self._budget_request_count >= self.options.request_budget
            ):
                self._set_stop("request_budget_exhausted")
                return None
            self._last_request_at = time.monotonic()
            self._budget_request_count += 1
            self._request_count += 1
            self._counters.requests += 1
            response = fetch_sparql_snapshot(
                query,
                transport=self.transport,
                timeout_s=self.options.timeout_seconds,
            )
            locator = (
                f"farchive://ch/sparql/{self._state.epoch}/{lane.value}/"
                f"{_query_hash(query)}/attempt-{attempt}.json"
            )
            try:
                digest = archive_sparql_snapshot(
                    self._archive_writer(),
                    locator=locator,
                    query=query,
                    response=response,
                )
            except CHSourceContractError as exc:
                if str(exc) != "ch_acquisition.sparql_locator_byte_conflict":
                    self._emit_diagnostic(
                        rule_id="ch_sparql_snapshot_conflict",
                        reason=str(exc),
                        locator=locator,
                        url="https://fedlex.data.admin.ch/sparqlendpoint",
                        status_code=response.status_code,
                        blocking=True,
                    )
                    self._set_stop("sparql_snapshot_conflict")
                    return None
                # A resumable run may revisit a query after the endpoint's
                # graph or page ordering changed. Preserve both exact
                # responses: the canonical locator remains immutable, and the
                # new bytes receive a content-addressed revision locator. The
                # revision is a blocking source finding for future completeness
                # claims, but it must not erase the acquisition frontier.
                revision_locator = _sparql_revision_locator(locator, response.body)
                try:
                    digest = archive_sparql_snapshot(
                        self._archive_writer(),
                        locator=revision_locator,
                        query=query,
                        response=response,
                    )
                except CHSourceContractError as revision_exc:
                    self._emit_diagnostic(
                        rule_id="ch_sparql_snapshot_revision_failed",
                        reason=(
                            f"canonical locator {locator} had different bytes and the "
                            f"revision locator {revision_locator} could not be archived: "
                            f"{revision_exc}"
                        ),
                        locator=revision_locator,
                        url="https://fedlex.data.admin.ch/sparqlendpoint",
                        status_code=response.status_code,
                        blocking=True,
                    )
                    self._set_stop("sparql_snapshot_revision_failed")
                    return None
                self._emit_diagnostic(
                    rule_id="ch_sparql_snapshot_revision",
                    reason=(
                        f"canonical locator {locator} already contained different bytes; "
                        f"the new exact response was archived at {revision_locator}; "
                        "source completeness remains blocked until the revisions are adjudicated"
                    ),
                    locator=revision_locator,
                    url="https://fedlex.data.admin.ch/sparqlendpoint",
                    status_code=response.status_code,
                    blocking=True,
                )
                locator = revision_locator
            snapshot = CHSourceSnapshot(
                source_uri="https://fedlex.data.admin.ch/sparqlendpoint",
                source_role=source_role,
                archive_locator=locator,
                retrieved_at=_now(),
                sha256=digest,
                byte_length=len(response.body),
            )
            if snapshot.snapshot_id not in self._persisted_snapshot_ids:
                self._persisted_snapshot_ids.add(snapshot.snapshot_id)
                self._counters.snapshots += 1
                _append_jsonl(
                    self.manifest_dir / "artifact_manifest.jsonl",
                    snapshot.to_jsonable(),
                )
            self._state = replace(
                self._state,
                completed_snapshot_ids=_stable_unique(
                    (*self._state.completed_snapshot_ids, snapshot.snapshot_id)
                ),
            )
            self._checkpoint()
            if 200 <= response.status_code < 300 and not response.transport_error:
                return _QueryResult(response, snapshot)
            retryable = response.status_code == 0 or response.status_code in {403, 429} or response.status_code >= 500
            if retryable and attempt < self.options.max_retries:
                time.sleep(min(30.0, float(attempt + 1)))
                continue
            self._emit_diagnostic(
                rule_id=(
                    "ch_sparql_rate_limited"
                    if response.status_code in {403, 429}
                    else "ch_sparql_transport_error"
                ),
                reason=response.transport_error or f"SPARQL HTTP status {response.status_code}",
                locator=locator,
                url="https://fedlex.data.admin.ch/sparqlendpoint",
                status_code=response.status_code,
                blocking=True,
            )
            self._set_stop("sparql_request_failed")
            return None
        return None

    def _ontology_query(self, limit: int) -> str:
        return (
            "SELECT ?subject ?predicate ?object WHERE {\n"
            "  ?subject ?predicate ?object .\n"
            f'  FILTER(STRSTARTS(STR(?subject), "{CH_ONTOLOGY_NAMESPACE}"))\n'
            "}\n"
            f"LIMIT {limit}"
        )

    def _run_ontology(self) -> None:
        # The endpoint's unbounded ontology scan times out around several
        # thousand rows; a bounded 500-row snapshot is responsive and the
        # explicit page-capped diagnostic keeps the remaining frontier visible.
        page_limit = self.options.limit or 500
        if self._stop_reason:
            return
        query = self._ontology_query(page_limit)
        result = self._request_query(
            lane=CHAcquisitionLane.ONTOLOGY,
            query=query,
            source_role=CHSourceRole.ONTOLOGY,
            page=self._counters.snapshots,
        )
        if result is None:
            return
        try:
            rows = _parse_rows(result.response.body)
        except CHAcquisitionParseError as exc:
            self._emit_diagnostic(
                rule_id="ch_ontology_response_unparsed",
                reason=str(exc),
                locator=result.snapshot.archive_locator,
                url=result.snapshot.source_uri,
                blocking=True,
            )
            return
        for row in rows:
            try:
                subject = _required_binding(row, "subject")
                predicate = _required_binding(row, "predicate")
                obj = _required_binding(row, "object")
            except CHAcquisitionParseError as exc:
                self._emit_diagnostic(
                    rule_id="ch_ontology_row_unresolved",
                    reason=str(exc),
                    locator=result.snapshot.archive_locator,
                    url=result.snapshot.source_uri,
                    blocking=True,
                )
                continue
            _append_jsonl(
                self.manifest_dir / "ontology_rows.jsonl",
                {
                    "schema": "lawvm.ch.ontology_row.v0",
                    "subject": subject,
                    "predicate": predicate,
                    "object": obj,
                    "snapshot_id": result.snapshot.snapshot_id,
                    "replay_claim": False,
                },
            )
            self._state = replace(self._state, last_ontology_key=f"rows:{len(rows)}")
            self._checkpoint()
        if self.options.limit is not None and len(rows) >= self.options.limit:
            self._limit_reached = True
        elif len(rows) >= page_limit:
            self._emit_diagnostic(
                rule_id="ch_ontology_snapshot_page_capped",
                reason="ontology snapshot reached its conservative page cap; rerun with a larger bounded lane if needed",
                locator=result.snapshot.archive_locator,
                url=result.snapshot.source_uri,
                blocking=False,
            )

    def _vocabulary_query(self, cursor: str, limit: int) -> str:
        cursor_filter = ""
        if cursor:
            escaped = cursor.replace("\\", "\\\\").replace('"', '\\"')
            cursor_filter = f'  FILTER(?rowKey > "{escaped}")\n'
        # The cursor is the complete multilingual row key, not merely the
        # scheme/concept pair.  Bind it for every page and order by that same
        # value; ordering only by concept lets language-label rows cross a
        # page boundary and makes a valid resume look stalled or lossy.
        cursor_binding = (
            '  BIND(CONCAT(STR(?scheme), "|", STR(?concept), "|", '
            'IF(bound(?notation), STR(?notation), ""), "|", '
            'IF(bound(?label), LANG(?label), ""), "|", '
            'IF(bound(?label), STR(?label), "")) AS ?rowKey)\n'
        )
        return (
            "PREFIX skos: <http://www.w3.org/2004/02/skos/core#>\n"
            "SELECT DISTINCT ?scheme ?concept ?notation ?label WHERE {\n"
            "  ?scheme a skos:ConceptScheme .\n"
            "  ?concept a skos:Concept ; skos:inScheme ?scheme .\n"
            '  FILTER(STRSTARTS(STR(?scheme), "https://fedlex.data.admin.ch/vocabulary/"))\n'
            "  OPTIONAL { ?concept skos:notation ?notation }\n"
            "  OPTIONAL { ?concept skos:prefLabel ?label }\n"
            f"{cursor_binding}"
            f"{cursor_filter}"
            "}\n"
            "ORDER BY ?rowKey\n"
            f"LIMIT {limit}"
        )

    def _run_vocabularies(self) -> None:
        remaining = self.options.limit
        cursor = self._state.last_vocabulary_key
        if cursor.startswith("rows:") or (cursor and cursor.count("|") < 4):
            self._emit_diagnostic(
                rule_id="ch_vocabulary_cursor_legacy_reset",
                reason="legacy scheme/concept or row-count checkpoint cannot serve as the multilingual label keyset cursor; restarting from the immutable snapshot frontier",
                locator="farchive://ch/vocabulary/cursor",
                url="https://fedlex.data.admin.ch/sparqlendpoint",
                blocking=False,
            )
            cursor = ""
        if self._stop_reason:
            return
        while not self._stop_reason:
            page_limit = min(self.options.batch_size, remaining) if remaining else self.options.batch_size
            result = self._request_query(
                lane=CHAcquisitionLane.VOCABULARIES,
                query=self._vocabulary_query(cursor, page_limit),
                source_role=CHSourceRole.VOCABULARY,
                page=self._counters.vocabulary_concepts,
            )
            if result is None:
                return
            try:
                rows = _parse_rows(result.response.body)
            except CHAcquisitionParseError as exc:
                self._emit_diagnostic(
                    rule_id="ch_vocabulary_response_unparsed",
                    reason=str(exc),
                    locator=result.snapshot.archive_locator,
                    url=result.snapshot.source_uri,
                    blocking=True,
                )
                return
            if not rows:
                return
            rows = tuple(sorted(rows, key=_vocabulary_sort_key))
            page_keys: list[str] = []
            seen_page_keys: set[str] = set()
            prior_cursor = cursor
            last_page_key = cursor
            for row in rows:
                try:
                    scheme = _required_binding(row, "scheme")
                    concept = _required_binding(row, "concept")
                    notation = _binding_value(row, "notation", required=False)
                    label = _binding_value(row, "label", required=False)
                except CHAcquisitionParseError as exc:
                    self._emit_diagnostic(
                        rule_id="ch_vocabulary_row_unresolved",
                        reason=str(exc),
                        locator=result.snapshot.archive_locator,
                        url=result.snapshot.source_uri,
                        blocking=True,
                    )
                    continue
                key = _vocabulary_row_key(row)
                if prior_cursor and key <= prior_cursor:
                    self._emit_diagnostic(
                        rule_id="ch_vocabulary_cursor_stalled",
                        reason="endpoint returned a row at or before the persisted keyset cursor",
                        locator=result.snapshot.archive_locator,
                        url=concept,
                        blocking=True,
                    )
                    self._set_stop("vocabulary_cursor_stalled")
                    return
                if last_page_key and key < last_page_key:
                    self._emit_diagnostic(
                        rule_id="ch_vocabulary_cursor_order_regressed",
                        reason="endpoint returned vocabulary rows out of keyset order",
                        locator=result.snapshot.archive_locator,
                        url=concept,
                        blocking=True,
                    )
                    self._set_stop("vocabulary_cursor_order_regressed")
                    return
                if key in seen_page_keys:
                    self._emit_diagnostic(
                        rule_id="ch_vocabulary_duplicate_row",
                        reason="endpoint repeated an identical multilingual vocabulary row; one typed row is retained and the duplicate is accounted",
                        locator=result.snapshot.archive_locator,
                        url=concept,
                        blocking=False,
                    )
                    continue
                seen_page_keys.add(key)
                page_keys.append(key)
                last_page_key = key
                if label is not None and label != label.strip():
                    normalized_label = label.strip()
                    self._emit_diagnostic(
                        rule_id="ch_vocabulary_label_whitespace_normalized",
                        reason=(
                            "surrounding whitespace was removed for the typed vocabulary label; "
                            f"raw={label!r}, normalized={normalized_label!r}; row={row.raw_excerpt}"
                        ),
                        locator=result.snapshot.archive_locator,
                        url=concept,
                        blocking=False,
                    )
                    label = normalized_label
                try:
                    concept_row = CHVocabularyConcept(
                        scheme_uri=scheme,
                        concept_uri=concept,
                        notation=notation,
                        label=label,
                        label_language=row.languages.get("label"),
                        snapshot_id=result.snapshot.snapshot_id,
                    )
                except CHSourceContractError as exc:
                    self._emit_diagnostic(
                        rule_id="ch_vocabulary_row_unresolved",
                        reason=f"{exc}; row={row.raw_excerpt}",
                        locator=result.snapshot.archive_locator,
                        url=concept,
                        blocking=True,
                    )
                    self._set_stop("vocabulary_row_unresolved")
                    return
                if concept_row.concept_id not in self._persisted_vocabulary_ids:
                    self._persisted_vocabulary_ids.add(concept_row.concept_id)
                    self._vocab.append(concept_row)
                    self._counters.vocabulary_concepts += 1
                    _append_jsonl(self.manifest_dir / "vocabulary_concepts.jsonl", concept_row.to_jsonable())
                cursor = key
                self._state = replace(self._state, last_vocabulary_key=cursor)
                self._checkpoint()
                if remaining is not None:
                    remaining -= 1
                    if remaining <= 0:
                        self._limit_reached = True
                        return
            if not page_keys:
                self._set_stop("vocabulary_cursor_stalled")
                return
            if len(rows) < page_limit:
                return
            if remaining is None:
                self._emit_diagnostic(
                    rule_id="ch_vocabulary_page_advanced",
                    reason="keyset page archived; continuing from the typed cursor",
                    locator=result.snapshot.archive_locator,
                    url=result.snapshot.source_uri,
                    blocking=False,
                )

    def _impact_query(
        self,
        cursor: str,
        limit: int,
        *,
        source_work: str | None = None,
    ) -> str:
        cursor_filter = f'FILTER(STR(?impact) > "{cursor}")' if cursor else ""
        source_work_filter = (
            f'  FILTER(?sourceWork = <{source_work}>)\n' if source_work is not None else ""
        )
        return (
            "PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>\n"
            "PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>\n"
            "SELECT ?impact ?sourceNode ?sourceWork ?targetNode ?targetWork ?effective "
            "?impactType ?impactTypeLabelDe ?impactTypeLabelFr ?impactTypeLabelIt "
            "?informationSource ?consolidatedBy ?resolvedConsolidation ?historical "
            "?targetSubdivisionType ?targetSubdivisionLabel WHERE {\n"
            "  ?impact a jolux:LegalResourceImpact ;\n"
            "    jolux:impactFromLegalResource ?sourceNode ;\n"
            "    jolux:impactToLegalResource ?targetNode ;\n"
            "    jolux:legalResourceImpactHasDateEntryInForce ?effective ;\n"
            "    jolux:legalResourceImpactHasType ?impactType .\n"
            "  OPTIONAL { ?sourceNode jolux:legalResourceSubdivisionIsPartOf ?sourceContainer . }\n"
            "  BIND(COALESCE(?sourceContainer, ?sourceNode) AS ?sourceWork)\n"
            "  OPTIONAL { ?targetNode jolux:legalResourceSubdivisionIsPartOf ?targetContainer . }\n"
            "  BIND(COALESCE(?targetContainer, ?targetNode) AS ?targetWork)\n"
            "  OPTIONAL { ?impact jolux:informationSource ?informationSource }\n"
            "  OPTIONAL { ?impact jolux:impactConsolidatedBy ?consolidatedBy }\n"
            "  OPTIONAL { ?consolidatedBy jolux:legalResourceSubdivisionIsPartOf ?resolvedConsolidation }\n"
            "  OPTIONAL { ?impact jolux:historicalImpact ?historical }\n"
            "  OPTIONAL { ?impactType <http://www.w3.org/2004/02/skos/core#prefLabel> ?impactTypeLabelDe . FILTER(LANG(?impactTypeLabelDe) = \"de\") }\n"
            "  OPTIONAL { ?impactType <http://www.w3.org/2004/02/skos/core#prefLabel> ?impactTypeLabelFr . FILTER(LANG(?impactTypeLabelFr) = \"fr\") }\n"
            "  OPTIONAL { ?impactType <http://www.w3.org/2004/02/skos/core#prefLabel> ?impactTypeLabelIt . FILTER(LANG(?impactTypeLabelIt) = \"it\") }\n"
            "  OPTIONAL { ?targetNode jolux:legalResourceSubdivisionType ?targetSubdivisionType }\n"
            "  OPTIONAL { ?targetNode <http://www.w3.org/2004/02/skos/core#prefLabel> ?targetSubdivisionLabel }\n"
            "  OPTIONAL { ?targetNode jolux:legalResourceSubdivisionHasType ?targetSubdivisionType }\n"
            "  OPTIONAL { ?targetNode jolux:legalResourceSubdivisionHasSubdivisionIdentificationDetail ?targetSubdivisionDetail .\n"
            "             ?targetSubdivisionDetail jolux:legalResourceSubdivisionDetailId ?targetSubdivisionLabel }\n"
            '  FILTER(?effective >= "2022-05-30"^^xsd:date)\n'
            # Preserve an absent historical flag for the typed inventory
            # classifier; filtering it out here would silently drop a source
            # row instead of emitting ch_historical_flag_unresolved.
            "  FILTER(!BOUND(?historical) || ?historical = false)\n"
            f'  FILTER(?informationSource = <{FEDLEX_LEGICONSO_INFORMATION_SOURCE}>)\n'
            f'  FILTER(STRSTARTS(STR(?sourceWork), "{FEDLEX_OC_PREFIX}"))\n'
            f'  FILTER(STRSTARTS(STR(?targetWork), "{FEDLEX_CC_PREFIX}"))\n'
            f"{source_work_filter}"
            f"  {cursor_filter}\n"
            "} ORDER BY ?impact\n"
            f"LIMIT {limit}"
        )

    def _run_impacts(self) -> None:
        cursor = self._state.last_impact_uri
        remaining = self.options.limit
        while not self._stop_reason:
            page_limit = min(self.options.batch_size, remaining) if remaining else self.options.batch_size
            query = self._impact_query(
                cursor,
                page_limit,
                source_work=self.options.impact_source_work,
            )
            result = self._request_query(
                lane=CHAcquisitionLane.IMPACTS,
                query=query,
                source_role=CHSourceRole.IMPACT_GRAPH,
                page=self._counters.impacts,
            )
            if result is None:
                return
            try:
                rows = _parse_rows(result.response.body)
            except CHAcquisitionParseError as exc:
                self._emit_diagnostic(
                    rule_id="ch_impact_response_unparsed",
                    reason=str(exc),
                    locator=result.snapshot.archive_locator,
                    url=result.snapshot.source_uri,
                    blocking=True,
                )
                return
            if not rows:
                return
            rows_by_impact: dict[str, list[_GraphRow]] = {}
            for row in rows:
                impact_uri = row.values.get("impact")
                if impact_uri is None:
                    self._emit_diagnostic(
                        rule_id="ch_impact_row_unresolved",
                        reason=f"missing binding impact; row={row.raw_excerpt}",
                        locator=result.snapshot.archive_locator,
                        url=result.snapshot.source_uri,
                        blocking=True,
                    )
                    continue
                rows_by_impact.setdefault(impact_uri, []).append(row)
            for impact_uri in sorted(rows_by_impact):
                witnesses: list[CHImpactWitness] = []
                for row in sorted(rows_by_impact[impact_uri], key=lambda item: item.raw_excerpt):
                    raw_subdivision_label = row.values.get("targetSubdivisionLabel")
                    if raw_subdivision_label is not None and not raw_subdivision_label.strip():
                        self._emit_diagnostic(
                            rule_id="ch_impact_empty_optional_binding",
                            reason=(
                                "empty target subdivision label is an absent optional binding; "
                                f"impact={impact_uri}; row={row.raw_excerpt}"
                            ),
                            locator=result.snapshot.archive_locator,
                            url=impact_uri,
                            blocking=False,
                        )
                    try:
                        witnesses.append(self._impact_from_row(row, result.snapshot.archive_locator))
                    except (CHAcquisitionParseError, CHSourceContractError) as exc:
                        self._emit_diagnostic(
                            rule_id="ch_impact_row_unresolved",
                            reason=f"{exc}; row={row.raw_excerpt}",
                            locator=result.snapshot.archive_locator,
                            url=result.snapshot.source_uri,
                            blocking=True,
                        )
                if not witnesses:
                    continue
                try:
                    witness = self._merge_impact_witnesses(tuple(witnesses))
                except CHAcquisitionParseError as exc:
                    self._emit_diagnostic(
                        rule_id="ch_impact_binding_ambiguous",
                        reason=f"{exc}; impact={impact_uri}",
                        locator=result.snapshot.archive_locator,
                        url=impact_uri,
                        blocking=True,
                    )
                    continue
                cursor = witness.impact_uri
                if witness.impact_id in self._persisted_impact_ids:
                    self._emit_diagnostic(
                        rule_id="ch_duplicate_impact_binding",
                        reason=(
                            "duplicate impact URI retained by the raw snapshot but not re-emitted; "
                            "the duplicate still consumes the bounded impact-row limit"
                        ),
                        locator=result.snapshot.archive_locator,
                        url=witness.impact_uri,
                        blocking=False,
                    )
                    self._state = replace(self._state, last_impact_uri=cursor)
                    self._checkpoint()
                    if remaining is not None:
                        remaining -= 1
                        if remaining <= 0:
                            self._limit_reached = True
                            return
                    continue
                self._persisted_impact_ids.add(witness.impact_id)
                self._impacts.append(witness)
                row_result = classify_impact(witness)
                self._inventory.append(row_result)
                self._inventory_by_impact_id[witness.impact_id] = row_result
                for finding in row_result.findings:
                    finding_key = self._finding_key(finding)
                    if finding_key in self._persisted_finding_keys:
                        continue
                    self._persisted_finding_keys.add(finding_key)
                    self._findings.append(finding)
                    _append_jsonl(self.manifest_dir / "findings.jsonl", finding.to_jsonable())
                self._counters.impacts += 1
                self._counters.inventory_rows += 1
                _append_jsonl(self.manifest_dir / "impact_witnesses.jsonl", witness.to_jsonable())
                _append_jsonl(self.manifest_dir / "inventory_rows.jsonl", row_result.to_jsonable())
                self._mark_impact_dirty(witness)
                self._impact_work_uris.add(witness.source_work_uri)
                self._reopen_manifestation_work(witness.source_work_uri)
                self._target_abstract_uris.add(witness.target_work_uri)
                if witness.resolved_consolidation_uri is not None:
                    self._resulting_consolidation_uris.add(witness.resolved_consolidation_uri)
                    self._resulting_consolidation_abstracts.setdefault(
                        witness.resolved_consolidation_uri, set()
                    ).add(witness.target_work_uri)
                self._invalidate_lane_completion(CHAcquisitionLane.VERSIONS)
                self._invalidate_lane_completion(CHAcquisitionLane.MANIFESTATIONS)
                self._state = replace(
                    self._state,
                    last_impact_uri=cursor,
                    queued_work_uris=_stable_unique(tuple(self._impact_work_uris)),
                    queued_consolidation_uris=_stable_unique(tuple(self._target_abstract_uris)),
                )
                self._checkpoint()
                if remaining is not None:
                    remaining -= 1
                    if remaining <= 0:
                        self._limit_reached = True
                        return
            if len(rows) < page_limit:
                return

    @staticmethod
    def _merge_impact_witnesses(witnesses: tuple[CHImpactWitness, ...]) -> CHImpactWitness:
        """Merge multilingual label rows without iteration-order authority."""

        if not witnesses:
            raise CHAcquisitionParseError("impact witness group is empty")
        base = witnesses[0]
        structural = tuple(
            (
                item.source_node_uri,
                item.source_work_uri,
                item.target_node_uri,
                item.target_work_uri,
                item.impact_date,
                item.impact_type_uri,
                item.information_source_uri,
                item.consolidated_by_uri,
                item.resolved_consolidation_uri,
                item.historical_impact,
                item.target_subdivision_type,
                item.target_subdivision_label,
            )
            for item in witnesses
        )
        if len(set(structural)) != 1:
            raise CHAcquisitionParseError("duplicate impact URI has conflicting non-label bindings")
        labels_by_language: dict[str, set[str]] = {}
        for item in witnesses:
            for language, label in item.impact_type_labels:
                labels_by_language.setdefault(language, set()).add(label)
        if any(len(labels) > 1 for labels in labels_by_language.values()):
            raise CHAcquisitionParseError("impact type has multiple labels in one language")
        label_rows: list[tuple[str, str]] = []
        for language, values in sorted(labels_by_language.items()):
            if len(values) != 1:
                raise CHAcquisitionParseError(
                    "impact type label set is not a singleton after validation"
                )
            label_rows.append((language, tuple(values)[0]))
        labels = tuple(label_rows)
        legacy_labels = tuple(
            sorted({item.impact_type_label for item in witnesses if item.impact_type_label is not None})
        )
        if len(legacy_labels) > 1:
            raise CHAcquisitionParseError(
                "duplicate impact URI has conflicting legacy impact-type labels"
            )
        if legacy_labels and labels and legacy_labels[0] not in {label for _language, label in labels}:
            raise CHAcquisitionParseError(
                "legacy impact-type label conflicts with multilingual labels"
            )
        preferred = next((label for language, label in labels if language in {"de", "fr", "it"}), None)
        return replace(
            base,
            impact_type_label=preferred or (legacy_labels[0] if legacy_labels else None),
            impact_type_labels=labels,
        )

    def _impact_from_row(self, row: _GraphRow, locator: str) -> CHImpactWitness:
        impact_uri = _required_binding(row, "impact")
        source_node = _required_binding(row, "sourceNode")
        source_work = _required_binding(row, "sourceWork")
        target_node = _required_binding(row, "targetNode")
        target_work = _required_binding(row, "targetWork")
        effective = _required_binding(row, "effective")
        impact_type = _binding_value(row, "impactType", required=False)
        labels = tuple(
            (language, label)
            for language, name in (
                ("de", "impactTypeLabelDe"),
                ("fr", "impactTypeLabelFr"),
                ("it", "impactTypeLabelIt"),
            )
            if (label := _binding_value(row, name, required=False)) is not None
        )
        # Accept the pre-multilingual synthetic/archived row shape while the
        # query migration is rolling through existing manifests.
        legacy_label = _binding_value(row, "impactTypeLabel", required=False)
        # Keep the legacy scalar only when the source row explicitly supplied
        # it.  A language label is projected after all duplicate-impact rows
        # are merged, never by first-row iteration order.
        impact_type_label = legacy_label
        information = _binding_value(row, "informationSource", required=False)
        consolidated = _binding_value(row, "consolidatedBy", required=False)
        resolved_consolidation = _binding_value(row, "resolvedConsolidation", required=False)
        historical_raw = _binding_value(row, "historical", required=False)
        subdivision_type = _binding_value(row, "targetSubdivisionType", required=False)
        subdivision_label = _binding_value(row, "targetSubdivisionLabel", required=False)
        if subdivision_label is not None and not subdivision_label.strip():
            # Fedlex serializes an absent work-level subdivision label as an
            # empty literal.  It is not a legal target claim and the typed
            # witness already carries targetNode/targetWork, so preserve the
            # source row while representing the optional field as absent.
            subdivision_label = None
        if source_work is None or not source_work.startswith(FEDLEX_OC_PREFIX):
            raise CHAcquisitionParseError("impact source work is not Official Compilation")
        if target_work is None or not target_work.startswith(FEDLEX_CC_PREFIX):
            raise CHAcquisitionParseError("impact target work is not Classified Compilation")
        return CHImpactWitness(
            impact_uri=impact_uri,
            source_node_uri=source_node,
            source_work_uri=source_work,
            target_node_uri=target_node,
            target_work_uri=target_work,
            impact_date=_date_literal(effective, "impact effective") if effective else date.min,
            impact_type_uri=impact_type,
            impact_type_label=impact_type_label,
            information_source_uri=information,
            consolidated_by_uri=consolidated,
            resolved_consolidation_uri=resolved_consolidation,
            historical_impact=_bool_literal(historical_raw),
            target_subdivision_type=subdivision_type,
            target_subdivision_label=subdivision_label,
            raw_response_locator=locator,
            impact_type_labels=labels,
        )

    def _version_query(self, abstract_uri: str) -> str:
        return (
            "PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>\n"
            "SELECT ?version ?applicableFrom ?applicableThrough ?published WHERE {\n"
            f"  ?version jolux:isMemberOf <{abstract_uri}> ;\n"
            "    jolux:dateApplicability ?applicableFrom .\n"
            "  OPTIONAL { ?version jolux:dateEndApplicability ?applicableThrough . }\n"
            "  OPTIONAL { ?version jolux:publicationDate ?published . }\n"
            "} ORDER BY ?applicableFrom ?version ?published"
        )

    @staticmethod
    def _resulting_version_query(version_uris: Sequence[str]) -> str:
        """Query applicability metadata for exact graph-resolved versions.

        An impact's ``resolved_consolidation_uri`` is already a typed graph
        witness.  Some Fedlex epochs do not expose that resource through the
        abstract ``isMemberOf`` join, so an exact ``VALUES`` closure is needed
        before bundle assembly can decide whether the after state exists.
        The URI list is bounded by the caller; no URI suffix is interpreted.
        """

        if not version_uris:
            raise CHAcquisitionParseError("resulting version query requires one URI")
        values: list[str] = []
        for version_uri in version_uris:
            if not version_uri.startswith(FEDLEX_CC_PREFIX):
                raise CHAcquisitionParseError(
                    "resulting version query contains a non-Classified-Compilation URI"
                )
            values.append(f"<{version_uri}>")
        joined = " ".join(values)
        return (
            "PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>\n"
            "SELECT ?version ?applicableFrom ?applicableThrough ?published WHERE {\n"
            f"  VALUES ?version {{ {joined} }}\n"
            "  ?version jolux:dateApplicability ?applicableFrom .\n"
            "  OPTIONAL { ?version jolux:dateEndApplicability ?applicableThrough . }\n"
            "  OPTIONAL { ?version jolux:publicationDate ?published . }\n"
            "} ORDER BY ?version ?applicableFrom ?published"
        )

    @staticmethod
    def _version_query_batch(abstract_uris: Sequence[str]) -> str:
        """Query a bounded set of abstracts without losing row ownership.

        The abstract is selected as a binding rather than reconstructed from
        a version URI.  Callers partition the response by that binding before
        passing rows to the single-abstract validator; a missing or outside
        binding therefore remains a typed row residual.
        """

        if not abstract_uris:
            raise CHAcquisitionParseError("version query batch requires one abstract URI")
        values: list[str] = []
        for abstract_uri in abstract_uris:
            if not abstract_uri.startswith(FEDLEX_CC_PREFIX):
                raise CHAcquisitionParseError(
                    "version query batch contains a non-Classified-Compilation URI"
                )
            values.append(f"<{abstract_uri}>")
        return (
            "PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>\n"
            "SELECT ?abstract ?version ?applicableFrom ?applicableThrough ?published WHERE {\n"
            f"  VALUES ?abstract {{ {' '.join(values)} }}\n"
            "  ?version jolux:isMemberOf ?abstract ;\n"
            "    jolux:dateApplicability ?applicableFrom .\n"
            "  OPTIONAL { ?version jolux:dateEndApplicability ?applicableThrough . }\n"
            "  OPTIONAL { ?version jolux:publicationDate ?published . }\n"
            "} ORDER BY ?abstract ?applicableFrom ?version ?published"
        )

    def _admit_version(self, version: CHConsolidationVersion) -> None:
        """Persist one validated version candidate and reopen its work."""

        persisted = self._versions.get(version.version_uri)
        if persisted is not None:
            if persisted.version_id != version.version_id:
                self._emit_diagnostic(
                    rule_id="ch_version_binding_ambiguous",
                    reason=(
                        "persisted and newly acquired rows disagree for one version URI "
                        f"({persisted.version_id} vs {version.version_id})"
                    ),
                    locator=version.version_uri,
                    url=version.version_uri,
                    blocking=True,
                )
            return
        self._store_version(version)
        self._persisted_version_ids.add(version.version_id)
        self._counters.versions += 1
        _append_jsonl(self.manifest_dir / "consolidation_versions.jsonl", version.to_jsonable())
        self._mark_target_dirty(version.abstract_uri)
        self._invalidate_lane_completion(CHAcquisitionLane.MANIFESTATIONS)
        self._reopen_manifestation_work(version.version_uri)
        self._state = replace(
            self._state,
            queued_manifestation_uris=_stable_unique(
                (*self._state.queued_manifestation_uris, version.version_uri)
            ),
        )

    def _version_candidates(
        self,
        rows: Sequence[_GraphRow],
        *,
        fallback_abstract_uri: str | None,
        exact_abstracts: Mapping[str, set[str]] | None,
        locator: str,
    ) -> tuple[CHConsolidationVersion, ...]:
        """Convert version rows into a validated zero/one candidate set."""

        by_version: dict[str, list[CHConsolidationVersion]] = {}
        for row in rows:
            try:
                version_uri = _required_binding(row, "version")
                applicable_from = _required_binding(row, "applicableFrom")
                through = _binding_value(row, "applicableThrough", required=False)
                published = _binding_value(row, "published", required=False)
                if fallback_abstract_uri is not None:
                    abstract_uri = fallback_abstract_uri
                else:
                    abstract_candidates = (
                        exact_abstracts.get(version_uri, set()) if exact_abstracts else set()
                    )
                    if len(abstract_candidates) != 1:
                        if len(abstract_candidates) > 1:
                            self._ambiguous_version_uris.add(version_uri)
                        self._emit_diagnostic(
                            rule_id="ch_source_version_binding_ambiguous"
                            if abstract_candidates
                            else "ch_source_version_binding_unresolved",
                            reason=(
                                "exact resulting version maps to multiple target abstracts"
                                if len(abstract_candidates) > 1
                                else "exact resulting version has no target abstract witness"
                            ),
                            locator=locator,
                            url=version_uri,
                            blocking=True,
                        )
                        continue
                    (abstract_uri,) = tuple(abstract_candidates)
                candidate = CHConsolidationVersion(
                    version_uri=version_uri,
                    abstract_uri=abstract_uri,
                    applicable_from=_date_literal(applicable_from, "version applicableFrom"),
                    applicable_through=(
                        _date_literal(through, "version applicableThrough") if through else None
                    ),
                    published=_date_literal(published, "version published") if published else None,
                    expression_artifact_ids=tuple(
                        artifact.artifact_id
                        for artifact in self._version_artifacts.get(version_uri, [])
                    ),
                )
            except (CHAcquisitionParseError, CHSourceContractError) as exc:
                self._emit_diagnostic(
                    rule_id="ch_version_row_unresolved",
                    reason=f"{exc}; row={row.raw_excerpt}",
                    locator=locator,
                    url=locator,
                    blocking=True,
                )
                continue
            by_version.setdefault(version_uri, []).append(candidate)
        candidates: list[CHConsolidationVersion] = []
        for version_uri, version_rows in sorted(by_version.items()):
            identities = {candidate.version_id for candidate in version_rows}
            if len(identities) > 1:
                self._ambiguous_version_uris.add(version_uri)
                self._emit_diagnostic(
                    rule_id="ch_version_binding_ambiguous",
                    reason=(
                        "one version URI has conflicting applicability/publication bindings "
                        f"({', '.join(sorted(identities))})"
                    ),
                    locator=locator,
                    url=version_uri,
                    blocking=True,
                )
                continue
            candidates.append(version_rows[0])
        return tuple(candidates)

    def _run_exact_resulting_version_closure(self) -> int:
        """Close graph-resolved after-version gaps before broad history.

        This bounded pass is intentionally first: a legacy checkpoint can
        contain thousands of abstract targets, while exact resulting URIs
        are the smallest discriminating closure needed by transition
        assembly.  Each candidate remains subject to typed zero/one/many
        validation; a missing row is retained as a blocker.
        """

        version_seen = 0
        unresolved_resulting_uris = self._pending_resulting_version_uris()
        exact_batch_size = min(50, self.options.batch_size)
        for start in range(0, len(unresolved_resulting_uris), exact_batch_size):
            if self._stop_reason:
                return version_seen
            batch = unresolved_resulting_uris[start : start + exact_batch_size]
            result = self._request_query(
                lane=CHAcquisitionLane.VERSIONS,
                query=self._resulting_version_query(batch),
                source_role=CHSourceRole.IMPACT_GRAPH,
                page=self._counters.versions,
            )
            if result is None:
                return version_seen
            try:
                rows = _parse_rows(result.response.body)
            except CHAcquisitionParseError as exc:
                self._emit_diagnostic(
                    rule_id="ch_version_response_unparsed",
                    reason=str(exc),
                    locator=result.snapshot.archive_locator,
                    url=result.snapshot.source_uri,
                    blocking=True,
                )
                return version_seen
            candidates = self._version_candidates(
                rows,
                fallback_abstract_uri=None,
                exact_abstracts=self._resulting_consolidation_abstracts,
                locator=result.snapshot.archive_locator,
            )
            candidates_by_uri = {candidate.version_uri: candidate for candidate in candidates}
            for version_uri in batch:
                version = candidates_by_uri.get(version_uri)
                if version is None:
                    if version_uri in self._ambiguous_version_uris:
                        continue
                    self._emit_diagnostic(
                        rule_id="ch_source_version_binding_unresolved",
                        reason="exact resulting version returned no applicability row",
                        locator=result.snapshot.archive_locator,
                        url=version_uri,
                        blocking=True,
                    )
                    self._state = replace(
                        self._state,
                        unresolved_version_uris=_stable_unique(
                            (*self._state.unresolved_version_uris, version_uri)
                        ),
                    )
                    continue
                before_count = self._counters.versions
                self._admit_version(version)
                version_seen += self._counters.versions - before_count
                if self.options.limit is not None and version_seen >= self.options.limit:
                    self._limit_reached = True
                    self._checkpoint()
                    return version_seen
            self._checkpoint()
        return version_seen

    def _run_versions(self) -> None:
        version_seen = self._run_exact_resulting_version_closure()
        if self._stop_reason:
            return
        abstract_uris = tuple(sorted(self._target_abstract_uris))
        query_batch_size = min(CH_VERSION_QUERY_BATCH_SIZE, self.options.batch_size)
        for start in range(0, len(abstract_uris), query_batch_size):
            if self._stop_reason:
                return
            abstract_batch = abstract_uris[start : start + query_batch_size]
            # Keep the scalar query for a one-abstract tail.  Besides making
            # the response shape backwards-compatible with archived smoke
            # fixtures, this avoids carrying an unnecessary ?abstract column
            # through the smallest targeted probe.
            batched = len(abstract_batch) > 1
            result = self._request_query(
                lane=CHAcquisitionLane.VERSIONS,
                query=(
                    self._version_query_batch(abstract_batch)
                    if batched
                    else self._version_query(abstract_batch[0])
                ),
                source_role=CHSourceRole.IMPACT_GRAPH,
                page=self._counters.versions,
            )
            if result is None:
                return
            try:
                rows = _parse_rows(result.response.body)
            except CHAcquisitionParseError as exc:
                self._emit_diagnostic(
                    rule_id="ch_version_response_unparsed",
                    reason=str(exc),
                    locator=result.snapshot.archive_locator,
                    url=result.snapshot.source_uri,
                    blocking=True,
                )
                return
            rows_by_abstract: dict[str, list[_GraphRow]] = {}
            if batched:
                requested = set(abstract_batch)
                for row in rows:
                    try:
                        row_abstract = _required_binding(row, "abstract")
                    except CHAcquisitionParseError as exc:
                        self._emit_diagnostic(
                            rule_id="ch_version_row_unresolved",
                            reason=f"{exc}; row={row.raw_excerpt}",
                            locator=result.snapshot.archive_locator,
                            url=result.snapshot.source_uri,
                            blocking=True,
                        )
                        continue
                    if row_abstract not in requested:
                        self._emit_diagnostic(
                            rule_id="ch_version_row_unresolved",
                            reason=(
                                "version response returned an abstract outside the requested "
                                f"batch: {row_abstract}"
                            ),
                            locator=result.snapshot.archive_locator,
                            url=row_abstract,
                            blocking=True,
                        )
                        continue
                    rows_by_abstract.setdefault(row_abstract, []).append(row)
            else:
                rows_by_abstract[abstract_batch[0]] = list(rows)

            # A version URI appearing under two abstract bindings cannot be
            # admitted by iteration order.  Mark it once, retain both rows as
            # evidence, and let the per-abstract candidate validator handle
            # any independent publication/applicability conflicts.
            version_abstracts: dict[str, set[str]] = {}
            if batched:
                for abstract_uri, abstract_rows in rows_by_abstract.items():
                    for row in abstract_rows:
                        try:
                            version_uri = _required_binding(row, "version")
                        except CHAcquisitionParseError:
                            continue
                        version_abstracts.setdefault(version_uri, set()).add(abstract_uri)
            cross_abstract_ambiguous: set[str] = set()
            for version_uri, candidates in sorted(version_abstracts.items()):
                if len(candidates) <= 1:
                    continue
                cross_abstract_ambiguous.add(version_uri)
                self._ambiguous_version_uris.add(version_uri)
                self._emit_diagnostic(
                    rule_id="ch_version_binding_ambiguous",
                    reason=(
                        "one version URI is claimed by multiple target abstracts "
                        f"({', '.join(sorted(candidates))})"
                    ),
                    locator=result.snapshot.archive_locator,
                    url=version_uri,
                    blocking=True,
                )

            for abstract_uri in abstract_batch:
                abstract_rows = tuple(rows_by_abstract.get(abstract_uri, ()))
                for version in self._version_candidates(
                    abstract_rows,
                    fallback_abstract_uri=abstract_uri,
                    exact_abstracts=None,
                    locator=result.snapshot.archive_locator,
                ):
                    if version.version_uri in cross_abstract_ambiguous:
                        continue
                    before_count = self._counters.versions
                    self._admit_version(version)
                    version_seen += self._counters.versions - before_count
                    if self.options.limit is not None and version_seen >= self.options.limit:
                        self._limit_reached = True
                        self._checkpoint()
                        return
                if not abstract_rows:
                    self._state = replace(
                        self._state,
                        unresolved_version_uris=_stable_unique(
                            (*self._state.unresolved_version_uris, abstract_uri)
                        ),
                    )
            self._checkpoint()

    def _manifestation_query(self, work_uri: str) -> str:
        return (
            "PREFIX jolux: <http://data.legilux.public.lu/resource/ontology/jolux#>\n"
            "SELECT ?work ?expression ?language ?manifestation ?userFormat ?file ?fileRole WHERE {\n"
            f"  VALUES ?work {{ <{work_uri}> }}\n"
            "  ?work jolux:isRealizedBy ?expression .\n"
            "  ?expression jolux:language ?language ; jolux:isEmbodiedBy ?manifestation .\n"
            "  OPTIONAL { ?manifestation jolux:userFormat ?userFormat . }\n"
            "  { ?manifestation jolux:isExemplifiedBy ?file . BIND(\"current\" AS ?fileRole) }\n"
            "  UNION { ?manifestation jolux:wasExemplifiedBy ?file . BIND(\"previous\" AS ?fileRole) }\n"
            "} ORDER BY ?language ?userFormat ?fileRole ?file"
        )

    @staticmethod
    def _manifestation_work_sort_key(work_uri: str) -> tuple[int, str]:
        """Prioritize affecting OC works before historical CC versions.

        The broad queue contains both source-publication works and resulting
        consolidation versions.  Fetching the OC witnesses first increases
        the chance of closing source-complete transition bundles before a
        long historical CC tail consumes the invocation budget; URI order is
        retained as the deterministic tie-breaker.
        """

        if work_uri.startswith(FEDLEX_OC_PREFIX):
            return (0, work_uri)
        if work_uri.startswith(FEDLEX_CC_PREFIX):
            return (1, work_uri)
        return (2, work_uri)

    def _run_manifestations(self) -> None:
        if self.options.manifestation_work is not None:
            work_uris = {self.options.manifestation_work}
        elif self.options.limit is not None:
            work_uris = {self.options.smoke_work}
        else:
            completed = set(self._state.completed_manifestation_work_uris)
            work_pool = set(self._impact_work_uris) | set(self._state.queued_manifestation_uris)
            work_uris = {
                work_uri
                for work_uri in work_pool
                if work_uri not in completed
                or self._manifestation_selector_revisits_completed(work_uri)
            }
        for work_uri in sorted(work_uris, key=self._manifestation_work_sort_key):
            if self._stop_reason:
                return
            query_complete = self._acquire_work_manifestations(
                work_uri,
                classified=work_uri.startswith(FEDLEX_CC_PREFIX),
            )
            if query_complete:
                self._state = replace(
                    self._state,
                    queued_manifestation_uris=tuple(
                        item
                        for item in self._state.queued_manifestation_uris
                        if item != work_uri
                    ),
                    completed_manifestation_work_uris=_stable_unique(
                        (*self._state.completed_manifestation_work_uris, work_uri)
                    ),
                )
            self._checkpoint()

    def _manifestation_selector_revisits_completed(self, work_uri: str) -> bool:
        """Return whether an explicit selector changes a completed witness set.

        The broad cursor is intentionally keyed by work URI, but a format or
        revision selector asks for a different source-evidence projection.
        A later explicit relation must revisit both OC and CC work; a rendered
        format is meaningful only for official OC work because CC rows are
        classified XML.  This is an orchestration cursor rule: it does not
        choose a legal representation or grant replay authority.
        """

        if self.options.manifestation_relation is not None:
            return True
        return (
            self.options.rendered_format is not None
            and work_uri.startswith(FEDLEX_OC_PREFIX)
        )

    def _acquire_work_manifestations(self, work_uri: str, *, classified: bool) -> bool:
        result = self._request_query(
            lane=CHAcquisitionLane.MANIFESTATIONS,
            query=self._manifestation_query(work_uri),
            source_role=CHSourceRole.IMPACT_GRAPH,
            page=len(self._source_artifacts) + len(self._version_artifacts),
        )
        if result is None:
            return False
        try:
            rows = _parse_rows(result.response.body)
        except CHAcquisitionParseError as exc:
            self._emit_diagnostic(
                rule_id="ch_manifestation_response_unparsed",
                reason=str(exc),
                locator=result.snapshot.archive_locator,
                url=result.snapshot.source_uri,
                blocking=True,
            )
            return False
        candidates = self._manifestation_candidates(rows, result.snapshot.archive_locator)
        selected = self._select_manifestations(
            candidates,
            classified=classified,
            rendered_format=self.options.rendered_format,
            manifestation_relation=self.options.manifestation_relation,
        )
        for candidate, artifact_role in selected:
            self._acquire_candidate(candidate, artifact_role=artifact_role, classified=classified)
        return True

    def _manifestation_candidates(
        self,
        rows: tuple[_GraphRow, ...],
        locator: str,
    ) -> tuple[_ManifestationCandidate, ...]:
        candidates: list[_ManifestationCandidate] = []
        for row in rows:
            try:
                work_uri = _required_binding(row, "work")
                expression_uri = _required_binding(row, "expression")
                language_raw = _required_binding(row, "language")
                manifestation_uri = _required_binding(row, "manifestation")
                format_uri = _binding_value(row, "userFormat", required=False) or manifestation_uri
                file_uri = _required_binding(row, "file")
                role_raw = _required_binding(row, "fileRole")
                language = _language_from_uri(language_raw)
                if language is None:
                    language_code = language_raw.rstrip("/").rsplit("/", 1)[-1].lower()
                    if language_code in CH_AUXILIARY_LANGUAGE_CODES:
                        self._emit_diagnostic(
                            rule_id="ch_auxiliary_manifestation_ignored",
                            reason=(
                                f"auxiliary language witness is retained in the raw graph but is outside "
                                f"the required de/fr/it source set: {language_raw}"
                            ),
                            locator=locator,
                            url=work_uri,
                            blocking=False,
                        )
                    else:
                        self._emit_diagnostic(
                            rule_id="ch_manifestation_language_unresolved",
                            reason=f"language binding is outside de/fr/it and known auxiliary set: {language_raw}",
                            locator=locator,
                            url=work_uri,
                            blocking=True,
                        )
                    continue
                relation = CHManifestationRelation(role_raw)
                if _uri_is_private(file_uri):
                    self._emit_diagnostic(
                        rule_id="ch_private_manifestation_rejected",
                        reason="private/intranet exemplar is never acquired",
                        locator=locator,
                        url=file_uri,
                        blocking=True,
                    )
                    continue
                candidates.append(
                    _ManifestationCandidate(
                        work_uri=work_uri,
                        expression_uri=expression_uri,
                        language=language,
                        manifestation_uri=manifestation_uri,
                        format_name=format_uri,
                        exemplar_uri=file_uri,
                        relation=relation,
                    )
                )
            except (CHAcquisitionParseError, ValueError) as exc:
                self._emit_diagnostic(
                    rule_id="ch_manifestation_row_unresolved",
                    reason=f"{exc}; row={row.raw_excerpt}",
                    locator=locator,
                    url=locator,
                    blocking=True,
                )
        return tuple(candidates)

    def _select_manifestations(
        self,
        candidates: tuple[_ManifestationCandidate, ...],
        *,
        classified: bool,
        rendered_format: CHRenderedFormat | None,
        manifestation_relation: CHManifestationRelation | None,
    ) -> tuple[tuple[_ManifestationCandidate, CHArtifactRole], ...]:
        """Select only uniquely-resolved format/relation rows.

        A current/previous pair is retained as two evidence rows.  A duplicate
        within the same language/format/relation is not resolved by URL order;
        it remains a blocking ambiguity and no exemplar from that bucket is
        silently fetched.
        """

        selected: list[tuple[_ManifestationCandidate, CHArtifactRole]] = []
        by_language: dict[CHLanguage, list[_ManifestationCandidate]] = {}
        for candidate in candidates:
            if manifestation_relation is not None and candidate.relation is not manifestation_relation:
                continue
            by_language.setdefault(candidate.language, []).append(candidate)
        for language in (CHLanguage.DE, CHLanguage.FR, CHLanguage.IT):
            rows = by_language.get(language, [])
            xml = [
                row
                for row in rows
                if _media_for_format(row.format_name)
                and row.format_name.rstrip("/").rsplit("/", 1)[-1].lower() == "xml"
            ]
            rendered = [
                row
                for row in rows
                if row.format_name.rstrip("/").rsplit("/", 1)[-1].lower() in {"pdf-a", "pdf", "html"}
            ]
            if rendered_format is not None:
                rendered = [
                    row
                    for row in rendered
                    if row.format_name.rstrip("/").rsplit("/", 1)[-1].lower()
                    == rendered_format.value
                ]
            if not xml:
                self._emit_diagnostic(
                    rule_id="ch_missing_public_xml",
                    reason=f"no public XML manifestation for {language.value}",
                    locator=rows[0].work_uri if rows else "farchive://ch/manifestation/missing",
                    url=rows[0].work_uri if rows else "unknown",
                    blocking=True,
                )
            else:
                relation_groups = {
                    relation: tuple(row for row in xml if row.relation is relation)
                    for relation in CHManifestationRelation
                }
                if any(len(group) > 1 for group in relation_groups.values()):
                    self._emit_diagnostic(
                        rule_id="ch_manifestation_candidate_ambiguous",
                        reason=f"multiple XML exemplars share language/relation for {language.value}; no URL-order choice is permitted",
                        locator=rows[0].work_uri,
                        url=rows[0].work_uri,
                        blocking=True,
                    )
                else:
                    selected.extend(
                        (
                            row,
                            CHArtifactRole.CLASSIFIED_XML if classified else CHArtifactRole.OFFICIAL_XML,
                        )
                        for row in xml
                    )
            if not classified:
                if not rendered:
                    self._emit_diagnostic(
                        rule_id=(
                            "ch_missing_selected_rendered_format"
                            if rendered_format is not None
                            else "ch_missing_public_rendered"
                        ),
                        reason=(
                            f"no public {rendered_format.value} manifestation for {language.value}"
                            if rendered_format is not None
                            else f"no public PDF/HTML manifestation for {language.value}"
                        ),
                        locator=rows[0].work_uri if rows else "farchive://ch/manifestation/missing",
                        url=rows[0].work_uri if rows else "unknown",
                        blocking=True,
                    )
                else:
                    relation_groups = {
                        relation: tuple(row for row in rendered if row.relation is relation)
                        for relation in CHManifestationRelation
                    }
                    same_format_duplicate_groups = {
                        relation: group
                        for relation, group in relation_groups.items()
                        if any(
                            sum(
                                row.format_name.rstrip("/").rsplit("/", 1)[-1].lower()
                                == format_name
                                for row in group
                            )
                            > 1
                            for format_name in {
                                row.format_name.rstrip("/").rsplit("/", 1)[-1].lower()
                                for row in group
                            }
                        )
                    }
                    format_ambiguous = {
                        relation: group
                        for relation, group in relation_groups.items()
                        if len({
                            row.format_name.rstrip("/").rsplit("/", 1)[-1].lower()
                            for row in group
                        })
                        > 1
                    }
                    if same_format_duplicate_groups:
                        self._emit_diagnostic(
                            rule_id="ch_manifestation_candidate_ambiguous",
                            reason=(
                                f"multiple rendered exemplars share language/format/relation for "
                                f"{language.value}; no URL-order choice is permitted"
                            ),
                            locator=rows[0].work_uri,
                            url=rows[0].work_uri,
                            blocking=True,
                        )
                    if format_ambiguous:
                        relations = ", ".join(sorted(relation.value for relation in format_ambiguous))
                        self._emit_diagnostic(
                            rule_id="ch_rendered_format_unresolved",
                            reason=(
                                f"multiple rendered formats share language/relation for "
                                f"{language.value} ({relations}); pass --rendered-format "
                                "to choose an explicit co-witness"
                            ),
                            locator=rows[0].work_uri,
                            url=rows[0].work_uri,
                            blocking=True,
                        )
                    if not same_format_duplicate_groups and not format_ambiguous:
                        selected.extend((row, CHArtifactRole.OFFICIAL_RENDERED) for row in rendered)
        return tuple(selected)

    def _acquire_candidate(
        self,
        candidate: _ManifestationCandidate,
        *,
        artifact_role: CHArtifactRole,
        classified: bool,
    ) -> CHArtifactAcquisitionResult | None:
        media = _media_for_format(candidate.format_name)
        if media is None:
            self._emit_diagnostic(
                rule_id="ch_unsupported_manifestation_format",
                reason=f"unsupported userFormat {candidate.format_name}",
                locator=_uri_locator("artifact", candidate.exemplar_uri),
                url=candidate.exemplar_uri,
                blocking=False,
            )
            return None
        expected_media, accept = media
        role = CHSourceRole.CLASSIFIED_COMPILATION_XML if classified else (
            CHSourceRole.OFFICIAL_COMPILATION_XML
            if artifact_role is CHArtifactRole.OFFICIAL_XML
            else CHSourceRole.OFFICIAL_COMPILATION_RENDERED
        )
        request = CHArtifactAcquisitionRequest(
            work_uri=candidate.work_uri,
            expression_uri=candidate.expression_uri,
            manifestation_uri=candidate.manifestation_uri,
            exemplar_uri=candidate.exemplar_uri,
            exemplar_relation=candidate.relation,
            language=candidate.language,
            source_role=role,
            artifact_role=artifact_role,
            archive_locator=_uri_locator("artifact", candidate.exemplar_uri),
            accept=accept,
            expected_media_type=expected_media,
        )
        cached = self._cached_artifact_witness(candidate, artifact_role=artifact_role)
        if cached is not None:
            # Even a local cache hit can close a transition whose persisted
            # bundle was assembled before this witness was hydrated.  Mark
            # the owning transition dirty so the next bounded assembly pass
            # re-derives the projection from the complete evidence ledger;
            # this does not grant semantic or replay authority.
            self._mark_artifact_dirty(cached)
            self._emit_diagnostic(
                rule_id="ch_manifestation_cached_witness_reused",
                reason=(
                    "hydrated artifact witness and farchive bytes have the same digest; "
                    "the resumable lane reused the exact source evidence without a new HTTP request"
                ),
                locator=cached.archive_locator,
                url=candidate.exemplar_uri,
                blocking=False,
                family="orchestration",
            )
            return CHArtifactAcquisitionResult(
                request,
                CHAcquisitionStatus.ALREADY_PRESENT,
                cached,
            )
        if self._last_request_at:
            elapsed = time.monotonic() - self._last_request_at
            if elapsed < self.options.delay_seconds:
                time.sleep(self.options.delay_seconds - elapsed)
        result: CHArtifactAcquisitionResult | None = None
        for attempt in range(self.options.max_retries + 1):
            if (
                self.options.request_budget is not None
                and self._budget_request_count >= self.options.request_budget
            ):
                self._set_stop("request_budget_exhausted")
                return result
            self._last_request_at = time.monotonic()
            self._budget_request_count += 1
            self._request_count += 1
            self._counters.requests += 1
            result = acquire_artifact(
                self._archive_writer(),
                request,
                transport=self.transport,
                timeout_s=self.options.timeout_seconds,
            )
            status_code = result.diagnostic.status_code if result.diagnostic else 200
            retryable = status_code == 0 or status_code in {403, 429} or status_code >= 500
            if result.status is not CHAcquisitionStatus.FAILED or not retryable or attempt >= self.options.max_retries:
                break
            time.sleep(min(30.0, float(attempt + 1)))
        if result is None:
            raise CHSourceContractError("ch_acquisition.artifact_request_without_result")
        if result.status is CHAcquisitionStatus.FAILED:
            if result.diagnostic is not None:
                self._diagnostics.append(result.diagnostic)
                self._counters.diagnostics += 1
                _append_jsonl(
                    self.manifest_dir / "acquisition_diagnostics.jsonl",
                    result.diagnostic.to_jsonable(),
                )
            self._state = replace(
                self._state,
                failed_locators=_stable_unique(
                    (*self._state.failed_locators, request.archive_locator)
                ),
            )
            self._checkpoint()
            return result
        artifact = result.artifact
        if artifact is None:
            raise CHSourceContractError("ch_acquisition.success_without_artifact")
        is_new_artifact = artifact.artifact_id not in self._persisted_artifact_ids
        if is_new_artifact:
            self._persisted_artifact_ids.add(artifact.artifact_id)
            if result.status is CHAcquisitionStatus.STORED:
                self._counters.artifacts_stored += 1
            else:
                self._counters.artifacts_cached += 1
            _append_jsonl(self.manifest_dir / "artifact_manifest.jsonl", artifact.to_jsonable())
        target = self._version_artifacts if classified else self._source_artifacts
        rows = target.setdefault(candidate.work_uri, [])
        if not any(item.artifact_id == artifact.artifact_id for item in rows):
            rows.append(artifact)
            self._mark_artifact_dirty(artifact)
        self._completed_artifact_hashes.add(artifact.sha256)
        self._checkpoint()
        return result

    def _cached_artifact_witness(
        self,
        candidate: _ManifestationCandidate,
        *,
        artifact_role: CHArtifactRole,
    ) -> CHArtifactWitness | None:
        """Return a hydrated witness only when its archived bytes still match.

        The graph query remains the authority for selecting a candidate.  This
        helper is an orchestration optimization for a resumable run: it never
        invents a witness from a locator, and a missing or digest-mismatched
        blob falls through to the normal fetch/revision check.
        """

        target = (
            self._version_artifacts
            if artifact_role is CHArtifactRole.CLASSIFIED_XML
            else self._source_artifacts
        )
        for artifact in target.get(candidate.work_uri, []):
            if (
                artifact.artifact_role is not artifact_role
                or artifact.exemplar_uri != candidate.exemplar_uri
                or artifact.manifestation_uri != candidate.manifestation_uri
                or artifact.expression_uri != candidate.expression_uri
                or artifact.exemplar_relation is not candidate.relation
                or artifact.language is not candidate.language
            ):
                continue
            payload = self._archive_writer().get(artifact.archive_locator)
            if payload is None:
                return None
            digest = f"sha256:{hashlib.sha256(payload).hexdigest()}"
            if digest == artifact.sha256:
                return artifact
            # A stale witness must not hide a source revision.  Let the normal
            # acquisition path fetch and classify the locator conflict.
            return None
        return None

    def _assemble_bundles(self) -> None:
        # Persisted acquisition rows can number in the tens of thousands.  A
        # bounded manifestation resume normally changes only one source or
        # version work, so rebuilding every historical transition here turns
        # a small request into an unbounded append/flush loop.  Fresh runners
        # (and the partial-stop test seam) have no bundle receipt yet; in that
        # case all currently held impacts are the dirty frontier.
        if self._dirty_transition_subjects:
            dirty_subjects = frozenset(self._dirty_transition_subjects)
        elif self._persisted_bundle_ids:
            return
        else:
            dirty_subjects = None
        grouped: dict[tuple[str, str, date], list[CHImpactWitness]] = {}
        for impact in self._impacts:
            if impact.consolidated_by_uri is None:
                continue
            resulting_uri = impact.resolved_consolidation_uri or impact.consolidated_by_uri
            grouped.setdefault(
                (impact.target_work_uri, resulting_uri, impact.impact_date),
                [],
            ).append(impact)
        for (target, resulting, effective), impacts in sorted(grouped.items()):
            subject = _TransitionSubject(target, resulting, effective)
            if dirty_subjects is not None and subject not in dirty_subjects:
                continue
            key = CHTransitionKey(target, resulting, effective)
            before_candidates = tuple(
                version
                for version in self._versions_by_abstract.get(target, {}).values()
                if version.applies_at(effective - timedelta(days=1))
            )
            if len(before_candidates) > 1:
                self._emit_diagnostic(
                    rule_id="ch_source_version_binding_ambiguous",
                    reason="multiple before versions apply at the requested legal instant",
                    locator=target,
                    url=target,
                    blocking=True,
                )
            elif not before_candidates:
                self._emit_diagnostic(
                    rule_id="ch_source_version_binding_unresolved",
                    reason="no before version applies at the requested legal instant",
                    locator=target,
                    url=target,
                    blocking=True,
                )
            before = before_candidates[0] if len(before_candidates) == 1 else None
            resulting_version = self._versions.get(resulting)
            after: CHConsolidationVersion | None = None
            after_candidates: tuple[CHConsolidationVersion, ...] = ()
            if (
                resulting_version is not None
                and resulting_version.abstract_uri == target
                and resulting_version.applies_at(effective)
            ):
                after_candidates = (resulting_version,)
                after = resulting_version
            if len(after_candidates) > 1:
                self._emit_diagnostic(
                    rule_id="ch_source_version_binding_ambiguous",
                    reason="multiple resulting versions match the exact consolidated-by URI",
                    locator=resulting,
                    url=resulting,
                    blocking=True,
                )
            elif not after_candidates and not self._version_binding_is_ambiguous(resulting):
                self._emit_diagnostic(
                    rule_id="ch_source_version_binding_unresolved",
                    reason="consolidated-by resource did not resolve to one enclosing applicable version; subdivision paths require graph proof",
                    locator=resulting,
                    url=resulting,
                    blocking=True,
                )
            def enrich(version: CHConsolidationVersion | None) -> CHConsolidationVersion | None:
                if version is None:
                    return None
                enriched = CHConsolidationVersion(
                    version_uri=version.version_uri,
                    abstract_uri=version.abstract_uri,
                    applicable_from=version.applicable_from,
                    applicable_through=version.applicable_through,
                    published=version.published,
                    expression_artifact_ids=tuple(
                        artifact.artifact_id
                        for artifact in self._version_artifacts.get(version.version_uri, [])
                    ),
                )
                self._store_version(enriched)
                return enriched

            before = enrich(before)
            after = enrich(after)

            publication_rows: list[CHArtifactWitness] = []
            publication_ids: set[str] = set()
            for impact in impacts:
                for artifact in self._source_artifacts.get(impact.source_work_uri, []):
                    if artifact.artifact_role not in {
                        CHArtifactRole.OFFICIAL_XML,
                        CHArtifactRole.OFFICIAL_RENDERED,
                    }:
                        continue
                    if artifact.artifact_id in publication_ids:
                        continue
                    publication_ids.add(artifact.artifact_id)
                    publication_rows.append(artifact)

            def language_sets(
                artifacts: Sequence[CHArtifactWitness],
            ) -> tuple[CHLanguageArtifactSet, ...] | None:
                grouped: dict[CHLanguage, list[CHArtifactWitness]] = {}
                for artifact in artifacts:
                    rows = grouped.setdefault(artifact.language, [])
                    if not any(item.artifact_id == artifact.artifact_id for item in rows):
                        rows.append(artifact)
                sets: list[CHLanguageArtifactSet] = []
                for language, rows in sorted(grouped.items(), key=lambda item: item[0].value):
                    by_role_relation: dict[tuple[CHArtifactRole, CHManifestationRelation], list[CHArtifactWitness]] = {}
                    for artifact in rows:
                        by_role_relation.setdefault(
                            (artifact.artifact_role, artifact.exemplar_relation), []
                        ).append(artifact)
                    duplicate_keys = tuple(
                        sorted(
                            key
                            for key, candidates in by_role_relation.items()
                            if len(candidates) > 1
                        )
                    )
                    if duplicate_keys:
                        roles = ", ".join(
                            f"{role.value}/{relation.value}"
                            for role, relation in duplicate_keys
                        )
                        self._emit_diagnostic(
                            rule_id="ch_manifestation_artifact_ambiguous",
                            reason=(
                                "multiple distinct artifact witnesses share one "
                                f"language/role/relation ({language.value}: {roles}); "
                                "no artifact-order choice is permitted"
                            ),
                            locator=key.target_consolidation_abstract_uri,
                            url=key.resulting_consolidation_uri,
                            blocking=True,
                        )
                        return None
                    sets.append(CHLanguageArtifactSet(language, tuple(rows)))
                return tuple(sets)

            before_sets = language_sets(
                [
                    artifact
                    for artifact in self._version_artifacts.get(before.version_uri, [])
                ]
                if before is not None
                else []
            )
            after_sets = language_sets(
                self._version_artifacts.get(after.version_uri, []) if after is not None else []
            )
            source_sets = language_sets(
                [
                    artifact
                    for impact in impacts
                    for artifact in self._source_artifacts.get(impact.source_work_uri, [])
                ]
            )
            if before_sets is None or after_sets is None or source_sets is None:
                # The impact/version/artifact rows remain persisted and the
                # typed blocker above owns this transition subject.  Do not
                # construct a partially authoritative bundle or crash while
                # materializing a language set with duplicate witnesses.
                self._dirty_transition_subjects.discard(subject)
                continue
            bundle = assemble_transition_bundle(
                key=key,
                impact_witnesses=tuple(impacts),
                affecting_publications=tuple(publication_rows),
                before_expressions=before_sets,
                after_expressions=after_sets,
                source_expressions=source_sets,
                before_version=before,
                after_version=after,
            )
            is_new_bundle = bundle.bundle_id not in self._persisted_bundle_ids
            if is_new_bundle:
                self._persisted_bundle_ids.add(bundle.bundle_id)
                _append_jsonl(self.manifest_dir / "transition_candidates.jsonl", bundle.to_jsonable())
                _append_jsonl(self.manifest_dir / "transition_bundles.jsonl", bundle.to_jsonable())
                for reason in bundle.nonclaim_reasons:
                    finding = CHFinding(
                        rule_id=reason,
                        phase="transition",
                        family="source_pathology",
                        reason=reason,
                        blocking=True,
                        strict_disposition="block",
                        source_locator=key.target_consolidation_abstract_uri,
                    )
                    finding_key = self._finding_key(finding)
                    if finding_key in self._persisted_finding_keys:
                        continue
                    self._persisted_finding_keys.add(finding_key)
                    self._findings.append(finding)
                    _append_jsonl(self.manifest_dir / "findings.jsonl", finding.to_jsonable())
                self._counters.transition_bundles += 1
            self._dirty_transition_subjects.discard(subject)

    def _run_versions_and_bundles_after_manifestations(self) -> None:
        self._assemble_bundles()


def run_acquisition(
    options: CHAcquisitionOptions,
    *,
    transport: CHTransport | None = None,
    archive: CHArchiveWriter | None = None,
) -> CHAcquisitionSummary:
    """Run the requested lane set and return the non-authorizing summary."""

    runner = CHCorpusAcquisition(options, transport=transport, archive=archive)
    summary = runner.run()
    return summary


def main(args: object) -> None:
    lane_raw = getattr(args, "ch_acquisition_lane", "all")
    try:
        lane = CHAcquisitionLane(lane_raw)
    except ValueError as exc:
        raise SystemExit(f"ERROR: unsupported Switzerland acquisition lane {lane_raw!r}") from exc
    db_value = getattr(args, "ch_acquisition_db", None)
    manifest_value = getattr(args, "ch_acquisition_manifest_dir", None)
    rendered_format_raw = getattr(args, "ch_acquisition_rendered_format", None)
    manifestation_relation_raw = getattr(args, "ch_acquisition_relation", None)
    options = CHAcquisitionOptions(
        db_path=Path(db_value) if db_value else None,
        manifest_dir=(
            Path(manifest_value)
            if manifest_value
            else resolve_data_path("switzerland", "manifests")
        ),
        lane=lane,
        limit=getattr(args, "ch_acquisition_limit", None),
        batch_size=getattr(args, "ch_acquisition_batch_size", 2000),
        delay_seconds=getattr(args, "ch_acquisition_delay", 1.0),
        workers=getattr(args, "ch_acquisition_workers", 1),
        request_budget=getattr(
            args,
            "ch_acquisition_request_budget",
            CH_DEFAULT_REQUEST_BUDGET,
        ),
        max_retries=getattr(args, "ch_acquisition_max_retries", 2),
        timeout_seconds=getattr(args, "ch_acquisition_timeout", 60.0),
        rendered_format=(
            CHRenderedFormat(rendered_format_raw)
            if rendered_format_raw
            else None
        ),
        manifestation_work=getattr(args, "ch_acquisition_work", None),
        impact_source_work=getattr(args, "ch_acquisition_source_work", None),
        manifestation_relation=(
            CHManifestationRelation(manifestation_relation_raw)
            if manifestation_relation_raw
            else None
        ),
    )
    summary = run_acquisition(options)
    print(json.dumps(summary.to_jsonable(), ensure_ascii=False, sort_keys=True))
    if summary.stopped_reason not in {"", "complete", "limit_reached", "operator_stopped"}:
        raise SystemExit(1)


__all__ = [
    "CHAcquisitionFrontierState",
    "CHAcquisitionLane",
    "CHAcquisitionOptions",
    "CH_DEFAULT_REQUEST_BUDGET",
    "CHAcquisitionSummary",
    "CHCorpusAcquisition",
    "run_acquisition",
    "main",
]
