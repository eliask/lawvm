"""Archive-backed New Zealand source-history owner.

The NZ API archive contains more than the version-label surface used by
``source_history_qualification``: it retains the XML bytes, the API version
detail rows, and an observation span for every fetched XML locator.  This
module admits those facts into the substrate source-history account without
turning a version date, a history note, or a rendered text comparison into a
legal correction claim.

The adapter is intentionally bounded:

* one ``SourceRecord`` and one ``SourceUnitCoordinate`` represent one API
  work;
* each archived XML version is one immutable manifestation and one revision;
* adjacent version changes are represented by a generic, evidence-only
  ``source_correction`` record.  The archive does not distinguish keeper
  republication, extraction revision, and official corrigendum, so this lane
  does not invent one of those kinds;
* an independently supplied ``SourceAccountExpectedUniverse`` is mandatory;
* historical selection/currentness are delegated to the substrate policy and
  production-adapter owners.

The resulting objects are source/evidence-plane values only.  No operation,
timeline, or execution authority is emitted here.
"""

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
from pathlib import Path
from collections.abc import Mapping
from typing import ClassVar, Protocol, cast

from lawvm.core.source_document.extraction import SourceManifestation as AcquisitionSourceManifestation
from lawvm.core.semantic_stream_store import (
    SemanticStreamAppendRequest,
    SemanticStreamCommitReceipt,
    SemanticStreamHead,
    SemanticStreamStore,
)
from lawvm.new_zealand.acquisition import ArchiveStore, open_farchive
from lawvm.new_zealand.source_tree import NZHistoryWitness, NZSourceDocument, parse_nz_source_document
from lawvm.new_zealand.version_diff import (
    NZArchivedVersion,
    NZNodeChange,
    NZVersionDiff,
    archived_xml_versions_for_work,
    diff_source_documents,
)
from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash
from lawvm.substrate.source import Availability, Locator, SourceManifestation, SourceRecord
from lawvm.substrate.source_account_checker import (
    SourceAccountCheckInput,
    SourceAccountCheckResult,
    SourceAccountExpectedUniverse,
    check_source_account,
)
from lawvm.substrate.source_history import (
    AvailabilityEvent,
    DesignationAction,
    ManifestationDesignationEvent,
    ManifestationObservationEvent,
    SourceAccount,
    SourceChange,
    SourceCoordinateCrosswalk,
    SourceCoordinateCrosswalkDisposition,
    SourceCorrectionClosure,
    SourceCorrectionEvent,
    SourceCorrectionRecord,
    SourceCurrentnessResult,
    SourceCurrentnessStatus,
    SourceDerivedArtifact,
    SourceEvent,
    SourceHistoryBundle,
    SourceHistoryPolicy,
    SourceHistoryProductionAdapter,
    SourceHistoryResidual,
    SourcePolicyMode,
    SourceSelectionResult,
    SourceSelectionStatus,
    SourceUnitDeltaAccount,
    SourceUnitCoordinate,
    SourceUnitRevision,
    SourceWorkBindingAssessment,
    SourceWorkBindingVerdict,
    UnitCorrespondence,
    UnitDeltaRelation,
    UnitRevisionDesignationEvent,
    assess_source_correction,
    build_source_history_production_adapter_from_acquisition,
    check_source_correction_closure,
    check_source_work_binding_assessment,
    freeze_bundle,
    select_sources,
    source_change_from_correction,
)

NZ_SOURCE_HISTORY_ADAPTER_RULE_ID = "nz.source_history.archive_account.v1"
_NZ_SOURCE_HISTORY_EVIDENCE_DOMAIN = "nz_source_history_version_transition"
NZ_SOURCE_HISTORY_CODEC_SCHEMA = "lawvm.nz.source_history.codec.v1"
NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID = "nz.source_history.codec.shape"
NZ_SOURCE_HISTORY_CODEC_INTEGRITY_RULE_ID = "nz.source_history.codec.integrity"


class NZSourceHistoryAdapterError(ValueError):
    """Malformed archive fact or source-history commitment."""


class NZSourceHistoryStrictError(NZSourceHistoryAdapterError):
    """Strict mode rejected a source-history qualification with residuals."""

    def __init__(self, report: NZSourceHistoryQualification) -> None:
        if type(report) is not NZSourceHistoryQualification:
            raise TypeError("strict error requires NZSourceHistoryQualification")
        self.report = report
        reasons = [
            f"account_check={report.account_check.status.value}",
            f"closure_residuals={len(report.correction_closure.residuals)}",
        ]
        if report.production_adapter is None:
            reasons.append("production_adapter=missing")
        elif report.production_adapter.currentness is not None:
            reasons.append(
                f"currentness={report.production_adapter.currentness.status.value}"
            )
        if report.work_binding_residuals:
            reasons.append(f"work_binding_residuals={len(report.work_binding_residuals)}")
        super().__init__("NZ source-history qualification blocked: " + ", ".join(reasons))


class NZSourceHistoryTransitionCodec:
    """Canonical framing for append-only NZ transition evidence.

    The codec is storage framing only.  It preserves the existing raw
    transition projection as a legacy decode path and never turns source
    history, currentness, or version dates into replay authority.
    """

    _ENVELOPE_KEYS = frozenset(
        {"schema", "kind", "payload", "payload_hash", "payload_length"}
    )
    _PAYLOAD_KEYS = frozenset(
        {
            "schema",
            "work_id",
            "before_version_id",
            "after_version_id",
            "before_manifestation_id",
            "after_manifestation_id",
            "before_raw_witness_hash",
            "after_raw_witness_hash",
            "diff",
            "before_history_witness_ids",
            "after_history_witness_ids",
            "transition_kind",
            "legal_effect",
            "authorizes_mutation",
            "replay_authorized",
            "evidence_id",
        }
    )

    @staticmethod
    def _canonical_bytes(value: Mapping[str, object]) -> bytes:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

    @classmethod
    def _decode_payload_bytes(cls, data: bytes) -> Mapping[str, object]:
        if type(data) is not bytes:
            raise TypeError(
                "NZ source-history codec input must be bytes; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        try:
            decoded = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                "NZ source-history codec payload is not UTF-8 JSON; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            ) from exc
        if not isinstance(decoded, Mapping):
            raise TypeError(
                "NZ source-history codec record must be a JSON object; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        # The raw pre-codec transition projection has its own internal schema.
        if decoded.get("schema") == "lawvm.nz.source_version_transition_evidence.internal.v1":
            return decoded
        if set(decoded) != set(cls._ENVELOPE_KEYS):
            raise ValueError(
                "NZ source-history codec envelope has missing or extra fields; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        if decoded["schema"] != NZ_SOURCE_HISTORY_CODEC_SCHEMA:
            raise ValueError(
                "NZ source-history codec schema is unsupported; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        if decoded["kind"] != "transition_evidence":
            raise ValueError(
                "NZ source-history codec record kind is unsupported; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        payload = decoded["payload"]
        if not isinstance(payload, Mapping):
            raise TypeError(
                "NZ source-history codec payload must be a JSON object; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        payload_bytes = cls._canonical_bytes(payload)
        if decoded["payload_hash"] != (
            "sha256:" + hashlib.sha256(payload_bytes).hexdigest()
        ):
            raise ValueError(
                "NZ source-history codec payload hash mismatch; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_INTEGRITY_RULE_ID}"
            )
        if type(decoded["payload_length"]) is not int:
            raise TypeError(
                "NZ source-history codec payload length must be an integer; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        if decoded["payload_length"] != len(payload_bytes):
            raise ValueError(
                "NZ source-history codec payload length mismatch; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_INTEGRITY_RULE_ID}"
            )
        return payload

    @classmethod
    def _bool_field(cls, value: object, *, field_name: str) -> bool:
        if type(value) is not bool:
            raise NZSourceHistoryAdapterError(
                f"NZ source-history codec field {field_name!r} must be bool; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        return value

    @classmethod
    def _text(
        cls, value: object, *, field_name: str, allow_empty: bool = False
    ) -> str:
        if type(value) is not str or (not allow_empty and not value.strip()):
            raise NZSourceHistoryAdapterError(
                f"NZ source-history codec field {field_name!r} must be text; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        return value

    @classmethod
    def _decode_transition(
        cls, payload: Mapping[str, object]
    ) -> NZSourceVersionTransitionEvidence:
        if set(payload) != set(cls._PAYLOAD_KEYS):
            raise ValueError(
                "NZ source-history codec payload has missing or extra fields; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        if payload["schema"] != "lawvm.nz.source_version_transition_evidence.internal.v1":
            raise ValueError(
                "NZ source-history transition schema is unsupported; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        diff_value = payload["diff"]
        if not isinstance(diff_value, Mapping) or set(diff_value) != {
            "summary",
            "changes",
        }:
            raise ValueError(
                "NZ source-history codec diff shape is invalid; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        typed_diff = cast(Mapping[str, object], diff_value)
        summary = typed_diff["summary"]
        changes = typed_diff["changes"]
        if not isinstance(summary, Mapping) or not isinstance(changes, list):
            raise TypeError(
                "NZ source-history codec diff summary/changes are malformed; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        typed_summary = cast(Mapping[str, object], summary)
        typed_changes = cast(list[object], changes)
        parsed_changes: list[NZNodeChange] = []
        for index, change_value in enumerate(typed_changes):
            change = change_value
            if not isinstance(change, Mapping):
                raise TypeError(
                    f"NZ source-history codec change {index} is not an object; "
                    f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
                )
            expected_change_keys = {
                "path",
                "change_type",
                "before_xml_id",
                "after_xml_id",
                "before_heading",
                "after_heading",
            }
            if set(change) != expected_change_keys:
                raise ValueError(
                    "NZ source-history codec change has missing or extra fields; "
                    f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
                )
            typed_change = cast(Mapping[str, object], change)
            path = typed_change["path"]
            if not isinstance(path, list) or any(type(item) is not str for item in path):
                raise TypeError(
                    "NZ source-history codec change path is malformed; "
                    f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
                )
            parsed_changes.append(
                NZNodeChange(
                    path=tuple(cast(str, item) for item in path),
                    change_type=cls._text(
                        typed_change["change_type"], field_name="change_type"
                    ),
                    before_xml_id=cls._text(
                        typed_change["before_xml_id"],
                        field_name="before_xml_id",
                        allow_empty=True,
                    ),
                    after_xml_id=cls._text(
                        typed_change["after_xml_id"],
                        field_name="after_xml_id",
                        allow_empty=True,
                    ),
                    before_heading=cls._text(
                        typed_change["before_heading"],
                        field_name="before_heading",
                        allow_empty=True,
                    ),
                    after_heading=cls._text(
                        typed_change["after_heading"],
                        field_name="after_heading",
                        allow_empty=True,
                    ),
                )
            )
        diff = NZVersionDiff(
            before_version_id=cls._text(
                typed_summary.get("before_version_id"), field_name="before_version_id"
            ),
            after_version_id=cls._text(
                typed_summary.get("after_version_id"), field_name="after_version_id"
            ),
            before_xml_locator=cls._text(
                typed_summary.get("before_xml_locator"), field_name="before_xml_locator"
            ),
            after_xml_locator=cls._text(
                typed_summary.get("after_xml_locator"), field_name="after_xml_locator"
            ),
            changes=tuple(parsed_changes),
            order_inverted=cls._bool_field(
                typed_summary.get("order_inverted", False), field_name="order_inverted"
            ),
            correspondence_complete=cls._bool_field(
                typed_summary.get("correspondence_complete", True),
                field_name="correspondence_complete",
            ),
        )
        if diff.to_jsonable() != dict(typed_diff):
            raise ValueError(
                "NZ source-history codec diff commitment mismatch; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_INTEGRITY_RULE_ID}"
            )
        before_history = payload["before_history_witness_ids"]
        after_history = payload["after_history_witness_ids"]
        if not isinstance(before_history, list) or not isinstance(after_history, list):
            raise TypeError(
                "NZ source-history codec history witnesses must be lists; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        evidence = NZSourceVersionTransitionEvidence(
            work_id=cls._text(payload["work_id"], field_name="work_id"),
            before_version_id=cls._text(
                payload["before_version_id"], field_name="before_version_id"
            ),
            after_version_id=cls._text(
                payload["after_version_id"], field_name="after_version_id"
            ),
            before_manifestation_id=cls._text(
                payload["before_manifestation_id"], field_name="before_manifestation_id"
            ),
            after_manifestation_id=cls._text(
                payload["after_manifestation_id"], field_name="after_manifestation_id"
            ),
            before_raw_witness_hash=cls._text(
                payload["before_raw_witness_hash"], field_name="before_raw_witness_hash"
            ),
            after_raw_witness_hash=cls._text(
                payload["after_raw_witness_hash"], field_name="after_raw_witness_hash"
            ),
            diff=diff,
            before_history_witness_ids=tuple(
                cls._text(item, field_name="before_history_witness_id")
                for item in before_history
            ),
            after_history_witness_ids=tuple(
                cls._text(item, field_name="after_history_witness_id")
                for item in after_history
            ),
            transition_kind=cls._text(
                payload["transition_kind"], field_name="transition_kind"
            ),
            legal_effect=cls._text(payload["legal_effect"], field_name="legal_effect"),
        )
        if payload["authorizes_mutation"] is not False or payload["replay_authorized"] is not False:
            raise ValueError(
                "NZ source-history codec cannot carry authority flags; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_INTEGRITY_RULE_ID}"
            )
        if payload["evidence_id"] != evidence.evidence_id:
            raise ValueError(
                "NZ source-history codec evidence id mismatch; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_INTEGRITY_RULE_ID}"
            )
        return evidence

    def encode_transition(self, evidence: NZSourceVersionTransitionEvidence) -> bytes:
        if type(evidence) is not NZSourceVersionTransitionEvidence:
            raise TypeError(
                "NZ source-history codec requires exact transition evidence; "
                f"rule_id={NZ_SOURCE_HISTORY_CODEC_SHAPE_RULE_ID}"
            )
        payload = evidence.to_canonical_dict()
        return self._canonical_bytes(
            {
                "kind": "transition_evidence",
                "payload": payload,
                "payload_hash": "sha256:"
                + hashlib.sha256(self._canonical_bytes(payload)).hexdigest(),
                "payload_length": len(self._canonical_bytes(payload)),
                "schema": NZ_SOURCE_HISTORY_CODEC_SCHEMA,
            }
        )

    def decode_transition(self, data: bytes) -> NZSourceVersionTransitionEvidence:
        return self._decode_transition(self._decode_payload_bytes(data))


class NZSourceHistoryStreamAdapter:
    """Bind the existing NZ transition codec to the generic stream waist.

    The adapter owns the source stream key and codec framing.  The substrate
    store never interprets ``source_version_transition`` as a correction,
    currentness result, or replay input.
    """

    codec_schema = NZ_SOURCE_HISTORY_CODEC_SCHEMA

    @staticmethod
    def stream_id(work_id: str) -> str:
        return "nz:source-history:" + _require_text(work_id, "work_id")

    @classmethod
    def append_transition(
        cls,
        *,
        store: SemanticStreamStore,
        transition: NZSourceVersionTransitionEvidence,
        expected_head: SemanticStreamHead,
        idempotency_key: str,
        actor: str,
    ) -> SemanticStreamCommitReceipt:
        if type(store) is not SemanticStreamStore:
            raise TypeError("store must be exactly SemanticStreamStore")
        if type(transition) is not NZSourceVersionTransitionEvidence:
            raise TypeError("transition must be exactly NZSourceVersionTransitionEvidence")
        stream = cls.stream_id(transition.work_id)
        if expected_head.stream_id != stream:
            raise NZSourceHistoryAdapterError(
                "NZ stream head belongs to a different source stream"
            )
        payload = NZSourceHistoryTransitionCodec().encode_transition(transition)
        object_id = _bytes_hash(payload)
        reference = store.put_object(
            schema_id=cls.codec_schema,
            object_id=object_id,
            payload=payload,
        )
        return store.append(
            SemanticStreamAppendRequest(
                stream_id=stream,
                expected_head_hash=expected_head.head_hash,
                expected_generation=expected_head.generation,
                record=reference,
                idempotency_key=idempotency_key,
                actor=actor,
            )
        )

    @classmethod
    def read_transitions(
        cls,
        *,
        store: SemanticStreamStore,
        work_id: str,
    ) -> tuple[NZSourceVersionTransitionEvidence, ...]:
        if type(store) is not SemanticStreamStore:
            raise TypeError("store must be exactly SemanticStreamStore")
        stream = cls.stream_id(work_id)
        events = store.read_stream(stream_id=stream)
        codec = NZSourceHistoryTransitionCodec()
        return tuple(
            codec.decode_transition(
                store.read_object(
                    schema_id=event.record.schema_id,
                    object_id=event.record.object_id,
                )
            )
            for event in events
        )


class _ArchiveHistorySpan(Protocol):
    """The small farchive observation waist used by this adapter."""

    @property
    def digest(self) -> str: ...
    @property
    def observed_from(self) -> datetime: ...


class _ArchiveWithHistory(ArchiveStore, Protocol):
    def history(self, locator: str) -> list[_ArchiveHistorySpan]: ...


def _require_text(value: str, field_name: str) -> str:
    if type(value) is not str or not value.strip() or value != value.strip():
        raise NZSourceHistoryAdapterError(f"{field_name} must be non-empty stripped text")
    return value


def _require_hash(value: str, field_name: str) -> str:
    if type(value) is not str or not value.startswith("sha256:") or len(value) != 71:
        raise NZSourceHistoryAdapterError(f"{field_name} must be a sha256: identifier")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise NZSourceHistoryAdapterError(f"{field_name} must contain hexadecimal digest text") from exc
    return value


def _bytes_hash(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def _document_hash(document: NZSourceDocument, *, domain: str) -> str:
    """Hash the complete typed source document, not raw prose fragments."""

    return leaf_hash(domain, document.to_jsonable(include_nodes=True))


def _history_witness_ids(document: NZSourceDocument) -> tuple[str, ...]:
    witnesses: list[NZHistoryWitness] = [
        witness
        for node in document.nodes
        for witness in node.history
    ]
    witnesses.extend(document.document_history)
    return tuple(
        sorted(
            leaf_hash("nz_source_history_witness", witness.to_jsonable())
            for witness in witnesses
        )
    )


def _observed_at(archive: _ArchiveWithHistory, locator: str) -> str:
    """Require the archive's typed observation span; never use version date."""

    try:
        spans = archive.history(locator)
    except (AttributeError, TypeError) as exc:
        raise NZSourceHistoryAdapterError(
            "NZ archive does not expose typed observation history for " + locator
        ) from exc
    if type(spans) is not list or not spans:
        raise NZSourceHistoryAdapterError(
            "NZ archive has no retained observation span for " + locator
        )
    first = spans[0]
    observed = first.observed_from
    if not isinstance(observed, datetime):
        raise NZSourceHistoryAdapterError(
            "NZ archive observation span has no datetime for " + locator
        )
    return observed.isoformat()


def _archive_digest(archive: _ArchiveWithHistory, locator: str, data: bytes) -> str:
    """Check farchive's digest witness before admitting bytes."""

    digest = _bytes_hash(data)
    try:
        spans = archive.history(locator)
    except (AttributeError, TypeError) as exc:
        raise NZSourceHistoryAdapterError(
            "NZ archive does not expose digest history for " + locator
        ) from exc
    if type(spans) is not list or not spans:
        raise NZSourceHistoryAdapterError(
            "NZ archive has no digest witness for " + locator
        )
    observed_digest = spans[0].digest
    if type(observed_digest) is not str or observed_digest != digest[7:]:
        raise NZSourceHistoryAdapterError(
            "NZ archive digest does not match retained XML bytes for " + locator
        )
    return digest


def _version_sort_key(version: NZArchivedVersion) -> tuple[str, str]:
    return version.version_date, version.version_id


def _delta_relation(diff: NZVersionDiff) -> UnitDeltaRelation:
    """Classify one whole-work old/new relation from the typed diff only.

    An empty known-change list is equivalence only when every occurrence was
    identity-paired and no identity-pair order conflict remains. Ambiguous
    correspondence is unclassified, not a positive replace/insert/delete.
    """

    change_kinds = {item.change_type for item in diff.changes}
    if not diff.correspondence_complete or "ambiguous" in change_kinds:
        return UnitDeltaRelation.UNCLASSIFIED
    if diff.order_inverted and not change_kinds:
        return UnitDeltaRelation.UNCLASSIFIED
    if not change_kinds:
        return UnitDeltaRelation.EQUIVALENT
    if change_kinds == {"added"}:
        return UnitDeltaRelation.INSERTED
    if change_kinds == {"removed"}:
        return UnitDeltaRelation.DELETED
    return UnitDeltaRelation.REPLACED


@dataclass(frozen=True, slots=True)
class NZSourceVersionTransitionEvidence:
    """Append-only evidence for one adjacent archived-version transition.

    ``transition_kind`` is deliberately ``source_version_transition``.  The
    archive facts do not prove a keeper republication, extraction correction,
    or official corrigendum, so no one of those legal/source categories is
    inferred here.
    """

    work_id: str
    before_version_id: str
    after_version_id: str
    before_manifestation_id: str
    after_manifestation_id: str
    before_raw_witness_hash: str
    after_raw_witness_hash: str
    diff: NZVersionDiff
    before_history_witness_ids: tuple[str, ...]
    after_history_witness_ids: tuple[str, ...]
    transition_kind: str = "source_version_transition"
    legal_effect: str = "evidence_only"
    evidence_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_text(self.work_id, "transition.work_id")
        for field_name in ("before_version_id", "after_version_id"):
            _require_text(getattr(self, field_name), f"transition.{field_name}")
        for field_name in (
            "before_manifestation_id",
            "after_manifestation_id",
            "before_raw_witness_hash",
            "after_raw_witness_hash",
        ):
            _require_hash(getattr(self, field_name), f"transition.{field_name}")
        if type(self.diff) is not NZVersionDiff:
            raise NZSourceHistoryAdapterError("transition.diff must be NZVersionDiff")
        if self.diff.before_version_id != self.before_version_id or self.diff.after_version_id != self.after_version_id:
            raise NZSourceHistoryAdapterError("transition diff endpoints do not match version ids")
        if type(self.before_history_witness_ids) is not tuple or type(self.after_history_witness_ids) is not tuple:
            raise NZSourceHistoryAdapterError("transition history witness ids must be tuples")
        if any(type(value) is not str or not value.strip() for value in (*self.before_history_witness_ids, *self.after_history_witness_ids)):
            raise NZSourceHistoryAdapterError("transition history witness ids must be non-empty text")
        _require_text(self.transition_kind, "transition.transition_kind")
        _require_text(self.legal_effect, "transition.legal_effect")
        object.__setattr__(self, "evidence_id", leaf_hash(_NZ_SOURCE_HISTORY_EVIDENCE_DOMAIN, self._body()))

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.nz.source_version_transition_evidence.internal.v1",
            "work_id": self.work_id,
            "before_version_id": self.before_version_id,
            "after_version_id": self.after_version_id,
            "before_manifestation_id": self.before_manifestation_id,
            "after_manifestation_id": self.after_manifestation_id,
            "before_raw_witness_hash": self.before_raw_witness_hash,
            "after_raw_witness_hash": self.after_raw_witness_hash,
            "diff": self.diff.to_jsonable(),
            "before_history_witness_ids": list(self.before_history_witness_ids),
            "after_history_witness_ids": list(self.after_history_witness_ids),
            "transition_kind": self.transition_kind,
            "legal_effect": self.legal_effect,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "evidence_id": self.evidence_id}


@dataclass(frozen=True, slots=True)
class NZSourceHistoryQualification:
    """Complete source-only account/check/currentness report for one NZ work."""

    work_id: str
    account: SourceAccount
    policy: SourceHistoryPolicy
    selection: SourceSelectionResult
    historical_bundle: SourceHistoryBundle
    current_selection: SourceSelectionResult
    currentness: SourceCurrentnessResult
    account_check: SourceAccountCheckResult
    correction_evidence: tuple[NZSourceVersionTransitionEvidence, ...]
    correction_closure: SourceCorrectionClosure
    production_adapter: SourceHistoryProductionAdapter
    work_binding_assessment: SourceWorkBindingAssessment
    coordinate_crosswalk: SourceCoordinateCrosswalk
    work_binding_residuals: tuple[SourceHistoryResidual, ...] = ()
    rule_id: str = NZ_SOURCE_HISTORY_ADAPTER_RULE_ID
    qualification_id: str = field(init=False)

    authorizes_mutation: ClassVar[bool] = False
    replay_authorized: ClassVar[bool] = False
    grants_execution_permit: ClassVar[bool] = False

    def __post_init__(self) -> None:
        _require_text(self.work_id, "qualification.work_id")
        if type(self.account) is not SourceAccount:
            raise NZSourceHistoryAdapterError("qualification.account must be SourceAccount")
        if type(self.policy) is not SourceHistoryPolicy:
            raise NZSourceHistoryAdapterError("qualification.policy must be SourceHistoryPolicy")
        if type(self.selection) is not SourceSelectionResult or type(self.current_selection) is not SourceSelectionResult:
            raise NZSourceHistoryAdapterError("qualification selections must be SourceSelectionResult")
        if type(self.historical_bundle) is not SourceHistoryBundle:
            raise NZSourceHistoryAdapterError("qualification.historical_bundle must be SourceHistoryBundle")
        if type(self.currentness) is not SourceCurrentnessResult:
            raise NZSourceHistoryAdapterError("qualification.currentness must be SourceCurrentnessResult")
        if type(self.account_check) is not SourceAccountCheckResult:
            raise NZSourceHistoryAdapterError("qualification.account_check must be SourceAccountCheckResult")
        if type(self.correction_closure) is not SourceCorrectionClosure:
            raise NZSourceHistoryAdapterError(
                "qualification.correction_closure must be SourceCorrectionClosure"
            )
        if type(self.correction_evidence) is not tuple or any(type(item) is not NZSourceVersionTransitionEvidence for item in self.correction_evidence):
            raise NZSourceHistoryAdapterError("qualification.correction_evidence must be typed")
        if type(self.production_adapter) is not SourceHistoryProductionAdapter:
            raise NZSourceHistoryAdapterError("qualification.production_adapter must be SourceHistoryProductionAdapter")
        if type(self.work_binding_assessment) is not SourceWorkBindingAssessment:
            raise NZSourceHistoryAdapterError(
                "qualification.work_binding_assessment must be SourceWorkBindingAssessment"
            )
        if type(self.coordinate_crosswalk) is not SourceCoordinateCrosswalk:
            raise NZSourceHistoryAdapterError(
                "qualification.coordinate_crosswalk must be SourceCoordinateCrosswalk"
            )
        if type(self.work_binding_residuals) is not tuple or any(
            type(item) is not SourceHistoryResidual for item in self.work_binding_residuals
        ):
            raise NZSourceHistoryAdapterError(
                "qualification.work_binding_residuals must be typed"
            )
        object.__setattr__(self, "qualification_id", leaf_hash("nz_source_history_qualification", self._body()))

    @property
    def qualified(self) -> bool:
        return (
            self.account_check.valid()
            and self.correction_closure.closed()
            and self.selection.status is SourceSelectionStatus.SELECTED
            and self.current_selection.status is SourceSelectionStatus.SELECTED
            and self.currentness.status is not SourceCurrentnessStatus.BLOCKED
            and all(not plan.residuals for plan in self.production_adapter.invalidation_plans)
            and not self.work_binding_residuals
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.nz.source_history_qualification.internal.v1",
            "work_id": self.work_id,
            "policy": self.policy.to_canonical_dict(),
            "selection": self.selection.to_canonical_dict(),
            "historical_bundle": self.historical_bundle.to_canonical_dict(),
            "current_selection": self.current_selection.to_canonical_dict(),
            "currentness": self.currentness.to_canonical_dict(),
            "account_check": self.account_check.to_canonical_dict(),
            "correction_evidence": [item.to_canonical_dict() for item in self.correction_evidence],
            "correction_closure": self.correction_closure.to_canonical_dict(),
            "production_adapter": self.production_adapter.to_canonical_dict(),
            "work_binding_assessment": self.work_binding_assessment.to_canonical_dict(),
            "coordinate_crosswalk": self.coordinate_crosswalk.to_canonical_dict(),
            "work_binding_residuals": [
                item.to_canonical_dict() for item in self.work_binding_residuals
            ],
            "rule_id": self.rule_id,
            "authorizes_mutation": False,
            "replay_authorized": False,
            "grants_execution_permit": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "qualification_id": self.qualification_id}


def _load_versions(
    archive: _ArchiveWithHistory,
    *,
    work_id: str,
) -> tuple[tuple[NZArchivedVersion, bytes, NZSourceDocument, str], ...]:
    versions = tuple(sorted(archived_xml_versions_for_work(archive, work_id), key=_version_sort_key))
    if len(versions) < 2:
        raise NZSourceHistoryAdapterError(
            f"NZ source work has fewer than two archived XML versions: {work_id}"
        )
    rows: list[tuple[NZArchivedVersion, bytes, NZSourceDocument, str]] = []
    for version in versions:
        data = archive.get(version.xml_locator)
        if data is None:
            raise NZSourceHistoryAdapterError(
                "NZ archived version locator has no retained XML bytes: " + version.xml_locator
            )
        raw_hash = _archive_digest(archive, version.xml_locator, data)
        document = parse_nz_source_document(
            data,
            xml_locator=version.xml_locator,
            version_id=version.version_id,
        )
        rows.append((version, data, document, raw_hash))
    return tuple(rows)


def _build_account(
    archive: _ArchiveWithHistory,
    rows: tuple[tuple[NZArchivedVersion, bytes, NZSourceDocument, str], ...],
    *,
    work_id: str,
) -> tuple[
    SourceAccount,
    SourceHistoryPolicy,
    tuple[NZSourceVersionTransitionEvidence, ...],
    tuple[int, ...],
    tuple[SourceChange, ...],
]:
    record = SourceRecord(
        jurisdiction="nz",
        keeper="nz_legislation_api_v0",
        logical_kind="act_xml",
        logical_key=work_id,
        work_id_hint=work_id,
    )
    coordinate = SourceUnitCoordinate(
        source_record_id=record.source_record_id(),
        work_id=work_id,
        unit_kind="act",
        unit_key=work_id,
        source_role="official_consolidation_checkpoint",
        topology_path=("act", "document"),
        source_anchor_hash=leaf_hash(
            "nz_source_coordinate_anchor",
            {
                "source_record_id": record.source_record_id(),
                "unit_kind": "act",
                "unit_key": work_id,
            },
        ),
    )
    manifestations: list[SourceManifestation] = []
    revisions: list[SourceUnitRevision] = []
    deltas: list[SourceUnitDeltaAccount] = []
    corrections: list[SourceCorrectionRecord] = []
    events: list[SourceEvent] = []
    evidence_rows: list[NZSourceVersionTransitionEvidence] = []
    version_heads: list[int] = []
    changes: list[SourceChange] = []
    account_seq = 1

    for index, (version, data, document, raw_hash) in enumerate(rows):
        observed_at = _observed_at(archive, version.xml_locator)
        manifestation = SourceManifestation(
            source_record_id=record.source_record_id(),
            raw_witness_hash=raw_hash,
            media_type="application/xml",
            fetched_at=observed_at,
            locator=Locator("url", version.xml_locator, byte_count=len(data)),
            availability=Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE,
            supersedes_manifestation_id=(manifestations[-1].manifestation_id() if manifestations else None),
            keeper_version_hints=None,
        )
        revision = SourceUnitRevision(
            coordinate_id=coordinate.coordinate_id(),
            manifestation_id=manifestation.manifestation_id(),
            extraction_profile_id="nz.legislation_api.xml.source_tree.v1",
            semantic_text_hash=_document_hash(document, domain="nz_source_document_semantic_text"),
            structure_root=_document_hash(document, domain="nz_source_document_structure"),
            semantic_metadata_root=leaf_hash("nz_source_document_metadata", dict(document.metadata)),
            source_anchor_hash=leaf_hash(
                "nz_source_document_anchor",
                {"version_id": version.version_id, "xml_locator": version.xml_locator},
            ),
            extraction_basis="nz_legislation_api_xml",
            source_evidence_refs=(
                f"nz:version:{version.version_id}",
                version.xml_locator,
            ),
        )
        manifestations.append(manifestation)
        revisions.append(revision)
        events.append(
            ManifestationObservationEvent(
                account_seq,
                record.source_record_id(),
                manifestation.manifestation_id(),
                source_evidence_refs=(version.xml_locator,),
            )
        )
        account_seq += 1

        if index > 0:
            previous_version, _previous_data, previous_document, previous_raw_hash = rows[index - 1]
            previous_manifestation = manifestations[-2]
            previous_revision = revisions[-2]
            diff = diff_source_documents(previous_document, document)
            evidence = NZSourceVersionTransitionEvidence(
                work_id=work_id,
                before_version_id=previous_version.version_id,
                after_version_id=version.version_id,
                before_manifestation_id=previous_manifestation.manifestation_id(),
                after_manifestation_id=manifestation.manifestation_id(),
                before_raw_witness_hash=previous_raw_hash,
                after_raw_witness_hash=raw_hash,
                diff=diff,
                before_history_witness_ids=_history_witness_ids(previous_document),
                after_history_witness_ids=_history_witness_ids(document),
            )
            evidence_rows.append(evidence)
            delta = SourceUnitDeltaAccount(
                source_record_id=record.source_record_id(),
                from_manifestation_id=previous_manifestation.manifestation_id(),
                to_manifestation_id=manifestation.manifestation_id(),
                old_revision_ids=(previous_revision.revision_id(),),
                new_revision_ids=(revision.revision_id(),),
                correspondences=(
                    UnitCorrespondence(
                        relation=_delta_relation(diff),
                        old_revision_ids=(previous_revision.revision_id(),),
                        new_revision_ids=(revision.revision_id(),),
                        rationale_code="nz.source_version_transition.diff.v1",
                        source_evidence_refs=(evidence.evidence_id,),
                    ),
                ),
            )
            deltas.append(delta)
            correction_id = leaf_hash(
                "nz_source_correction",
                {
                    "work_id": work_id,
                    "before_version_id": previous_version.version_id,
                    "after_version_id": version.version_id,
                    "from_manifestation_id": previous_manifestation.manifestation_id(),
                    "to_manifestation_id": manifestation.manifestation_id(),
                    "delta_account_id": delta.delta_account_id(),
                    "evidence_id": evidence.evidence_id,
                    "correction_kind": "source_correction",
                    "legal_effect": "evidence_only",
                },
            )
            correction = SourceCorrectionRecord(
                correction_event_id=correction_id,
                account_seq=account_seq,
                source_record_id=record.source_record_id(),
                from_manifestation_id=previous_manifestation.manifestation_id(),
                to_manifestation_id=manifestation.manifestation_id(),
                delta_account_id=delta.delta_account_id(),
                source_evidence_refs=(
                    evidence.evidence_id,
                    f"nz:version:{previous_version.version_id}",
                    f"nz:version:{version.version_id}",
                ),
                legal_effect="evidence_only",
                correction_kind="source_correction",
            )
            corrections.append(correction)
            events.append(
                SourceCorrectionEvent(
                    account_seq,
                    observed_at,
                    correction_id,
                    record.source_record_id(),
                    previous_manifestation.manifestation_id(),
                    manifestation.manifestation_id(),
                    delta.delta_account_id(),
                    source_evidence_refs=correction.source_evidence_refs,
                    legal_effect="evidence_only",
                    correction_kind="source_correction",
                )
            )
            account_seq += 1

        events.extend(
            (
                ManifestationDesignationEvent(
                    account_seq,
                    observed_at,
                    "nz:legislation_api:manifestation",
                    record.source_record_id(),
                    DesignationAction.DESIGNATE,
                    manifestation.manifestation_id(),
                    source_evidence_refs=(f"nz:version:{version.version_id}",),
                ),
                UnitRevisionDesignationEvent(
                    account_seq + 1,
                    observed_at,
                    "nz:legislation_api:extraction",
                    coordinate.coordinate_id(),
                    DesignationAction.DESIGNATE,
                    revision.revision_id(),
                    source_evidence_refs=(version.xml_locator,),
                ),
                AvailabilityEvent(
                    account_seq + 2,
                    observed_at,
                    "nz:legislation_api:archive",
                    manifestation.manifestation_id(),
                    Availability.AVAILABLE_IN_EXTERNAL_ARCHIVE,
                    source_evidence_refs=(version.xml_locator,),
                ),
            )
        )
        account_seq += 3
        version_heads.append(account_seq - 1)

    account = SourceAccount(
        records=(record,),
        manifestations=tuple(manifestations),
        coordinates=(coordinate,),
        revisions=tuple(revisions),
        delta_accounts=tuple(deltas),
        corrections=tuple(corrections),
        events=tuple(events),
    )
    policy = SourceHistoryPolicy(
        policy_id="nz:legislation_api:official-version.v1",
        mode=SourcePolicyMode.LATEST_DESIGNATED,
        trusted_manifestation_authorities=("nz:legislation_api:manifestation",),
        trusted_unit_authorities=("nz:legislation_api:extraction",),
        trusted_availability_observers=("nz:legislation_api:archive",),
        allowed_extraction_bases=("nz_legislation_api_xml",),
    )
    # A correction is the total source transition owner.  Do not emit a
    # second change for the same delta: the correction assessment already
    # carries the delta dimensions and its evidence-only boundary.
    for correction in account.corrections:
        assessment = assess_source_correction(account, correction)
        changes.append(source_change_from_correction(assessment))
    return account, policy, tuple(evidence_rows), tuple(version_heads), tuple(changes)


def build_nz_source_history_from_archive(
    db_path: Path,
    *,
    work_id: str,
    expected: SourceAccountExpectedUniverse,
    corpus_version: str,
    historical_version_id: str | None = None,
    artifacts: tuple[SourceDerivedArtifact, ...] | list[SourceDerivedArtifact] = (),
    strict: bool = False,
) -> NZSourceHistoryQualification:
    """Build and qualify one real NZ source account from the local farchive.

    ``expected`` is mandatory and caller-owned.  The adapter never derives an
    expected universe from the account it is checking.  ``historical_version_id``
    selects an exact archived version prefix; omitted means the newest version.
    """

    work_id = _require_text(work_id, "work_id")
    corpus_version = _require_text(corpus_version, "corpus_version")
    if type(expected) is not SourceAccountExpectedUniverse:
        raise NZSourceHistoryAdapterError("expected must be SourceAccountExpectedUniverse")
    archive = cast(_ArchiveWithHistory, open_farchive(db_path, readonly=True))
    try:
        rows = _load_versions(archive, work_id=work_id)
        account, policy, evidence_rows, version_heads, changes = _build_account(
            archive,
            rows,
            work_id=work_id,
        )
        latest_version, latest_data, _latest_document, latest_raw_hash = rows[-1]
        acquisition_manifestation = AcquisitionSourceManifestation(
            artifact_digest=latest_raw_hash.removeprefix("sha256:"),
            source_bytes=latest_data,
            locator=latest_version.xml_locator,
            source_role="statute",
            fetched_at=datetime.fromisoformat(
                _observed_at(archive, latest_version.xml_locator)
            ),
            media_type="application/xml",
        )
    finally:
        archive.close()

    version_ids = tuple(item[0].version_id for item in rows)
    selected_version_id = historical_version_id or version_ids[-1]
    if selected_version_id not in version_ids:
        raise NZSourceHistoryAdapterError(
            f"historical_version_id is not an archived XML version for {work_id}: {selected_version_id}"
        )
    selected_index = version_ids.index(selected_version_id)
    historical_head = version_heads[selected_index]
    selection = select_sources(account, policy, account_head=historical_head)
    current_selection = select_sources(account, policy)
    if selection.status is not SourceSelectionStatus.SELECTED:
        raise NZSourceHistoryAdapterError("historical NZ source selection is not selected")
    if current_selection.status is not SourceSelectionStatus.SELECTED:
        raise NZSourceHistoryAdapterError("current NZ source selection is not selected")
    bundle = freeze_bundle(
        selection,
        corpus_version=corpus_version,
        checkable_under_policy=policy,
    )
    closure = check_source_correction_closure(account, policy, head=account.account_head().source_ledger_head)
    account_check = check_source_account(
        # The expected universe is intentionally not reconstructed here.
        SourceAccountCheckInput(account=account, expected=expected)
    )
    if len(account.coordinates) != 1:
        raise NZSourceHistoryAdapterError(
            "NZ source-history account must contain exactly one source-local coordinate"
        )
    coordinate = account.coordinates[0]
    binding_assessment = SourceWorkBindingAssessment(
        revision_id=account.revisions[-1].revision_id(),
        candidate_work_id=work_id,
        proposition="nz.source_history.work_binding",
        source_account_head=account.account_head().source_ledger_head,
        source_account_root=account.account_head().source_account_root,
        policy_id=policy.policy_id,
        protocol_id=NZ_SOURCE_HISTORY_ADAPTER_RULE_ID,
        verdict=SourceWorkBindingVerdict.BOUND,
        recorded_at=acquisition_manifestation.fetched_at.isoformat(),
        source_evidence_refs=(account.records[0].source_record_id(), latest_version.xml_locator),
    )
    binding_residuals = check_source_work_binding_assessment(account, binding_assessment)
    coordinate_crosswalk = SourceCoordinateCrosswalk(
        legacy_coordinate_id=coordinate.legacy_coordinate_id(),
        source_local_coordinate_id=coordinate.coordinate_id(),
        revision_ids=tuple(item.revision_id() for item in account.revisions),
        assessment_ids=(binding_assessment.assessment_id(),),
        disposition=SourceCoordinateCrosswalkDisposition.MAPPED,
        source_evidence_refs=(account.records[0].source_record_id(), latest_version.xml_locator),
    )
    production_adapter = build_source_history_production_adapter_from_acquisition(
        account,
        policy,
        source_record=account.records[0],
        acquisition_manifestation=acquisition_manifestation,
        substrate_manifestation=account.manifestations[-1],
        selection=selection,
        historical_bundle=bundle,
        current_account=account,
        current_policy=policy,
        current_selection=current_selection,
        artifacts=artifacts,
        changes=changes,
    )
    currentness = production_adapter.currentness
    if currentness is None:
        raise NZSourceHistoryAdapterError("NZ production adapter did not emit currentness")
    report = NZSourceHistoryQualification(
        work_id=work_id,
        account=account,
        policy=policy,
        selection=selection,
        historical_bundle=bundle,
        current_selection=current_selection,
        currentness=currentness,
        account_check=account_check,
        correction_evidence=evidence_rows,
        correction_closure=closure,
        production_adapter=production_adapter,
        work_binding_assessment=binding_assessment,
        coordinate_crosswalk=coordinate_crosswalk,
        work_binding_residuals=binding_residuals,
    )
    if strict and not report.qualified:
        raise NZSourceHistoryStrictError(report)
    return report


__all__ = [
    "NZSourceHistoryAdapterError",
    "NZSourceHistoryStreamAdapter",
    "NZSourceHistoryTransitionCodec",
    "NZSourceHistoryQualification",
    "NZSourceHistoryStrictError",
    "NZSourceVersionTransitionEvidence",
    "build_nz_source_history_from_archive",
]
