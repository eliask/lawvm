"""Index Norway amendment sources into replayable metadata."""
import hashlib
import json
from datetime import datetime, UTC
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.contracts import to_wire_jsonable
from lawvm.core.source_lane import (
    SourceLaneAttempt,
    SourceLaneSelectionEvidence,
    nest_source_lane_selection_detail,
)
from lawvm.norway.grafter import iter_no_document_change_ops, lovdata_amendment_filename_to_id
from lawvm.norway.sources import (
    NOLocatedArtifact,
    effective_date_from_amendment,
    iter_no_amendment_artifacts,
    iter_no_unmapped_lovtidend_xml_members,
    no_source_metadata,
    parse_header_value,
    resolve_no_source_path,
)
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.core.quirks_disposition import QuirksDisposition, coerce_quirks_disposition

NO_ACQUISITION_DUPLICATE_LOGICAL_LOCATOR = "no_acquisition_duplicate_logical_locator"

@dataclass(frozen=True)
class NOAmendmentIndexEntry:
    source_id: str
    archive: str
    member_name: str
    effective_status: str
    effective_date: str | None = None
    raw_date_in_force: str = ""
    title: str = ""
    base_ids: tuple[str, ...] = ()
    n_ops: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "archive": self.archive,
            "member_name": self.member_name,
            "effective_status": self.effective_status,
            "effective_date": self.effective_date,
            "raw_date_in_force": self.raw_date_in_force,
            "title": self.title,
            "base_ids": list(self.base_ids),
            "n_ops": self.n_ops,
        }


@dataclass
class NOAmendmentIndex:
    data_dir: str
    source_kind: str = "dir"
    generated_at_utc: str = ""
    archive_names: list[str] = field(default_factory=list)
    archive_metadata: dict[str, dict[str, int | str]] = field(default_factory=dict)
    entries: list[NOAmendmentIndexEntry] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "data_dir": self.data_dir,
            "source_kind": self.source_kind,
            "generated_at_utc": self.generated_at_utc,
            "archive_names": list(self.archive_names),
            "archive_metadata": self.archive_metadata,
            "entries": [entry.to_dict() for entry in self.entries],
            "diagnostics": list(self.diagnostics),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NOAmendmentIndex:
        raw_entries = data.get("entries", [])
        entries = [
            NOAmendmentIndexEntry(
                source_id=entry["source_id"],
                archive=entry["archive"],
                member_name=entry["member_name"],
                effective_status=entry["effective_status"],
                effective_date=entry.get("effective_date"),
                raw_date_in_force=entry.get("raw_date_in_force", ""),
                title=entry.get("title", ""),
                base_ids=tuple(entry.get("base_ids", [])),
                n_ops=int(entry.get("n_ops", 0)),
            )
            for entry in raw_entries
            if isinstance(entry, dict)
        ]
        archive_names = [str(item) for item in data.get("archive_names", [])]
        archive_metadata = data.get("archive_metadata", {})
        raw_diagnostics = data.get("diagnostics", [])
        return cls(
            data_dir=str(data.get("data_dir", "")),
            source_kind=str(data.get("source_kind", "dir")),
            generated_at_utc=str(data.get("generated_at_utc", "")),
            archive_names=archive_names,
            archive_metadata={
                str(key): value for key, value in archive_metadata.items()
                if isinstance(key, str) and isinstance(value, dict)
            },
            entries=entries,
            diagnostics=[dict(item) for item in raw_diagnostics if isinstance(item, dict)],
        )

    def entries_for_base(self, base_id: str) -> list[NOAmendmentIndexEntry]:
        return [entry for entry in self.entries if base_id in entry.base_ids]

    def status_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entry in self.entries:
            counts[entry.effective_status] = counts.get(entry.effective_status, 0) + 1
        return counts

    def staleness_report(self, data_dir: Path | None = None) -> dict[str, object]:
        data_dir = resolve_no_source_path(data_dir or Path(self.data_dir))
        if self.source_kind == "farchive":
            if not data_dir.exists():
                return {
                    "index_stale": True,
                    "missing_archives": [str(data_dir)],
                    "stale_archives": [],
                }
            stat = data_dir.stat()
            current = {
                "size": int(stat.st_size),
                "mtime_ns": int(stat.st_mtime_ns),
            }
            recorded = self.archive_metadata.get("__farchive__", {})
            expected = {
                "size": int(recorded.get("size", -1)),
                "mtime_ns": int(recorded.get("mtime_ns", -1)),
            }
            return {
                "index_stale": current != expected,
                "missing_archives": [],
                "stale_archives": [] if current == expected else [{"archive": str(data_dir), "recorded": expected, "current": current}],
            }
        stale_archives = []
        missing_archives = []
        for archive_name in self.archive_names:
            path = data_dir / archive_name
            meta = self.archive_metadata.get(archive_name, {})
            if not path.exists():
                missing_archives.append(archive_name)
                continue
            stat = path.stat()
            current = {
                "size": int(stat.st_size),
                "mtime_ns": int(stat.st_mtime_ns),
            }
            recorded = {
                "size": int(meta.get("size", -1)),
                "mtime_ns": int(meta.get("mtime_ns", -1)),
            }
            if current != recorded:
                stale_archives.append(
                    {
                        "archive": archive_name,
                        "recorded": recorded,
                        "current": current,
                    }
                )
        return {
            "index_stale": bool(stale_archives or missing_archives),
            "missing_archives": missing_archives,
            "stale_archives": stale_archives,
        }


def build_no_amendment_index(data_dir: Path | None = None) -> NOAmendmentIndex:
    data_dir = resolve_no_source_path(data_dir)
    source_meta = no_source_metadata(data_dir)
    archive_names = [str(item) for item in source_meta.get("archive_names", [])]
    archive_metadata: dict[str, dict[str, int | str]] = {}
    raw_archive_metadata = source_meta.get("archive_metadata", {})
    if isinstance(raw_archive_metadata, dict):
        archive_metadata = cast(dict[str, dict[str, int | str]], raw_archive_metadata)
    if source_meta.get("source_kind") == "farchive" and source_meta.get("exists"):
        archive_metadata = {
            "__farchive__": {
                "size": int(source_meta.get("size", 0)),
                "mtime_ns": int(source_meta.get("mtime_ns", 0)),
            }
        }
    index = NOAmendmentIndex(
        data_dir=str(data_dir),
        source_kind=str(source_meta.get("source_kind", "dir")),
        generated_at_utc=datetime.now(UTC).isoformat(),
        archive_names=archive_names,
        archive_metadata=archive_metadata,
    )

    if index.source_kind == "dir":
        for artifact in iter_no_unmapped_lovtidend_xml_members(data_dir):
            index.diagnostics.append(
                _no_index_unmapped_member_diagnostic(
                    artifact=artifact,
                )
            )

    for artifact in _deduplicated_no_amendment_artifacts(
        tuple(iter_no_amendment_artifacts(data_dir)),
        diagnostics=index.diagnostics,
    ):
        source_id = artifact.logical_id
        if lovdata_amendment_filename_to_id(artifact.member_name) is None and not artifact.locator.startswith("no://lovtid/"):
            index.diagnostics.append(
                _no_index_skipped_artifact_diagnostic(
                    rule_id="no_amendment_index_unrecognized_amendment_locator",
                    artifact=artifact,
                    reason="Norway amendment index skipped artifact whose member name and locator did not identify an amendment source lane",
                    phase="acquisition",
                )
            )
            continue
        parser_adjudications: list[CompileAdjudication] = []
        grouped = iter_no_document_change_ops(
            artifact.payload,
            source_id,
            adjudications_out=parser_adjudications,
        )
        for adjudication in parser_adjudications:
            index.diagnostics.append(
                _no_index_parser_adjudication_diagnostic(
                    adjudication=adjudication,
                    artifact=artifact,
                )
            )
        if not grouped:
            index.diagnostics.append(
                _no_index_skipped_artifact_diagnostic(
                    rule_id="no_amendment_index_no_change_ops",
                    artifact=artifact,
                    reason="Norway amendment artifact did not yield document-change operations",
                    phase="extraction",
                )
            )
            continue
        effective = effective_date_from_amendment(
            artifact.payload,
            source_date=source_id.removeprefix("no/lovtid/"),
        )
        index.entries.append(
            NOAmendmentIndexEntry(
                source_id=source_id,
                archive=artifact.source_name,
                member_name=artifact.member_name,
                effective_status=effective.effective_status,
                effective_date=effective.effective_date,
                raw_date_in_force=effective.raw_text,
                title=parse_header_value(artifact.payload, "title") or parse_header_value(artifact.payload, "titleShort"),
                base_ids=tuple(sorted({base_id for base_id, _ops in grouped})),
                n_ops=sum(len(ops) for _base_id, ops in grouped),
            )
        )

    index.entries.sort(key=lambda entry: (entry.source_id, entry.archive, entry.member_name))
    return index


def _payload_digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _deduplicated_no_amendment_artifacts(
    artifacts: tuple[NOLocatedArtifact, ...],
    *,
    diagnostics: list[dict[str, Any]],
) -> tuple[NOLocatedArtifact, ...]:
    grouped: dict[tuple[str, str], list[NOLocatedArtifact]] = {}
    for artifact in artifacts:
        if artifact.logical_id and artifact.locator:
            grouped.setdefault((artifact.logical_id, artifact.locator), []).append(artifact)

    duplicate_keys = {key for key, items in grouped.items() if len(items) > 1}
    selected: dict[tuple[str, str], NOLocatedArtifact] = {}
    blocked: set[tuple[str, str]] = set()
    for key in sorted(duplicate_keys):
        items = sorted(grouped[key], key=lambda item: (item.source_name, item.member_name))
        digests = {_payload_digest(item.payload) for item in items}
        identical_payloads = len(digests) == 1
        diagnostics.append(
            _no_index_duplicate_logical_locator_diagnostic(
                logical_id=key[0],
                locator=key[1],
                artifacts=items,
                identical_payloads=identical_payloads,
            )
        )
        if identical_payloads:
            selected[key] = items[0]
        else:
            blocked.add(key)

    deduplicated: list[NOLocatedArtifact] = []
    emitted_selected: set[tuple[str, str]] = set()
    for artifact in artifacts:
        key = (artifact.logical_id, artifact.locator)
        if key in blocked:
            continue
        if key in selected:
            if key in emitted_selected:
                continue
            deduplicated.append(selected[key])
            emitted_selected.add(key)
            continue
        deduplicated.append(artifact)
    return tuple(deduplicated)


def _no_index_duplicate_logical_locator_diagnostic(
    *,
    logical_id: str,
    locator: str,
    artifacts: list[NOLocatedArtifact],
    identical_payloads: bool,
) -> dict[str, Any]:
    selected = min(artifacts, key=lambda item: (item.source_name, item.member_name)) if identical_payloads else None
    selected_locator = _no_artifact_source_lane_locator(selected)
    source_lane_selection_evidence = _no_duplicate_logical_locator_source_lane_evidence(
        logical_id=logical_id,
        locator=locator,
        artifacts=artifacts,
        identical_payloads=identical_payloads,
        selected=selected,
    )
    return diagnostic_detail(
        rule_id=NO_ACQUISITION_DUPLICATE_LOGICAL_LOCATOR,
        family="source_pathology",
        phase="acquisition",
        reason=(
            "Norway acquisition found duplicate byte-identical artifacts for the same logical source locator; "
            "quirks mode selected a deterministic witness."
            if identical_payloads
            else "Norway acquisition found conflicting artifacts for the same logical source locator; source is ambiguous."
        ),
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.SELECT_FIRST_IDENTICAL if identical_payloads else QuirksDisposition.BLOCK,
        source_id=logical_id,
        locator=locator,
        duplicate_count=len(artifacts),
        identical_payloads=identical_payloads,
        payload_digests=sorted({_payload_digest(artifact.payload) for artifact in artifacts}),
        source_lane_selection=nest_source_lane_selection_detail(source_lane_selection_evidence),
        candidates=[
            {
                "archive": artifact.source_name,
                "member_name": artifact.member_name,
                "payload_digest": _payload_digest(artifact.payload),
            }
            for artifact in artifacts
        ],
        selected_archive=selected.source_name if selected is not None else "",
        selected_member_name=selected.member_name if selected is not None else "",
        selected_source_locator=selected_locator,
    )


def _no_artifact_source_lane_locator(artifact: NOLocatedArtifact | None) -> str:
    if artifact is None:
        return ""
    return f"{artifact.source_name}:{artifact.member_name}"


def _no_duplicate_logical_locator_source_lane_evidence(
    *,
    logical_id: str,
    locator: str,
    artifacts: list[NOLocatedArtifact],
    identical_payloads: bool,
    selected: NOLocatedArtifact | None,
) -> SourceLaneSelectionEvidence:
    """Build duplicate-locator lane selection as the shared typed source-lane carrier.

    Projection to diagnostic/JSON detail is the caller's job at the nest —
    this function does not flatten the typed evidence.
    """

    return SourceLaneSelectionEvidence(
        rule_id=NO_ACQUISITION_DUPLICATE_LOGICAL_LOCATOR,
        phase="acquisition",
        reason=(
            "Norway amendment indexing selected one byte-identical duplicate "
            "source witness deterministically."
            if identical_payloads
            else "Norway amendment indexing found conflicting duplicate source witnesses and selected no lane."
        ),
        selected_lane=(
            "norway_lovtidend_archive_member"
            if selected is not None
            else "no_source_lane_selected_conflicting_duplicates"
        ),
        selected_locator=_no_artifact_source_lane_locator(selected),
        attempts=tuple(
            SourceLaneAttempt(
                lane="norway_lovtidend_archive_member",
                locator=_no_artifact_source_lane_locator(artifact),
                lane_attempt_status=(
                    "selected_identical_duplicate"
                    if selected is artifact
                    else (
                        "duplicate_identical_not_selected"
                        if identical_payloads
                        else "blocked_conflicting_duplicate"
                    )
                ),
                detail={
                    "logical_id": logical_id,
                    "logical_locator": locator,
                    "payload_digest": _payload_digest(artifact.payload),
                },
            )
            for artifact in artifacts
        ),
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.SELECT_FIRST_IDENTICAL if identical_payloads else QuirksDisposition.BLOCK,
        detail={
            "logical_id": logical_id,
            "logical_locator": locator,
            "identical_payloads": identical_payloads,
        },
    )


def _no_index_unmapped_member_diagnostic(
    *,
    artifact: NOLocatedArtifact,
) -> dict[str, Any]:
    return diagnostic_detail(
        rule_id="no_amendment_index_unmapped_lovtidend_xml_member",
        family="source_pathology",
        phase="acquisition",
        reason="Norway Lovtidend XML member filename could not be mapped to a law or amendment source id",
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        source_id="",
        locator="",
        archive=artifact.source_name,
        member_name=artifact.member_name,
    )


def _no_index_skipped_artifact_diagnostic(
    *,
    rule_id: str,
    artifact: NOLocatedArtifact,
    reason: str,
    phase: str,
) -> dict[str, Any]:
    return diagnostic_detail(
        rule_id=rule_id,
        family="source_pathology",
        phase=phase,
        reason=reason,
        blocking=True,
        strict_disposition="block",
        quirks_disposition=QuirksDisposition.RECORD,
        source_id=artifact.logical_id,
        locator=artifact.locator,
        archive=artifact.source_name,
        member_name=artifact.member_name,
    )


def _no_index_parser_adjudication_diagnostic(
    *,
    adjudication: CompileAdjudication,
    artifact: NOLocatedArtifact,
) -> dict[str, Any]:
    detail = dict(adjudication.detail)
    rule_id = str(detail.get("rule_id") or adjudication.kind)
    phase = str(detail.get("phase") or "parse")
    family = str(detail.get("family") or "source_pathology")
    diagnostic = dict(diagnostic_detail(
        rule_id=rule_id,
        family=family,
        phase=phase,
        reason=adjudication.message,
        blocking=bool(detail.get("blocking", True)),
        strict_disposition=str(detail.get("strict_disposition") or "block"),
        quirks_disposition=coerce_quirks_disposition(detail.get("quirks_disposition") or QuirksDisposition.RECORD),
        kind=adjudication.kind,
        source_id=adjudication.source_statute,
        op_id=adjudication.op_id,
        locator=artifact.locator,
        archive=artifact.source_name,
        member_name=artifact.member_name,
    ))
    # The index is a JSON artifact: the adjudication detail crosses it as a
    # JSON projection, not as the in-memory frozen carrier.
    diagnostic["detail"] = to_wire_jsonable(adjudication.detail, path="NOAmendmentIndex.diagnostics.detail")
    return diagnostic


def load_no_amendment_index(path: Path) -> NOAmendmentIndex:
    return NOAmendmentIndex.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save_no_amendment_index(index: NOAmendmentIndex, path: Path) -> None:
    path.write_text(json.dumps(index.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
