"""CLI adapters for the Japanese frontend."""

from __future__ import annotations

import cProfile
import hashlib
import json
import os
import pstats
import shutil
import tempfile
from argparse import Namespace
from collections import Counter, OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from io import StringIO
from pathlib import Path
from typing import Literal, Protocol, TextIO, cast

from lawvm.core.ir import IRStatute
from lawvm.core.operation_group import OperationGroup, OperationGroupMember
from lawvm.core.stage_result import Residual, StageResult

from lawvm.japan.acquisition import JapanAcquisitionOptions, acquire_japan_corpus
from lawvm.japan.acquisition_audit import audit_japan_acquisition_run
from lawvm.japan.attachments import (
    JapanAttachmentOptions,
    acquire_japan_attachments,
)
from lawvm.japan.attachment_census import build_japan_attachment_role_census
from lawvm.japan.attachment_observation import extract_japan_attachment_observation
from lawvm.japan.law_data import JapanLawDataOptions, acquire_japan_law_data
from lawvm.japan.bulk import JapanBulkOptions, acquire_japan_bulk
from lawvm.japan.census import JPCensusSummary, build_japan_source_census
from lawvm.japan.transition_census import (
    JPEdgeCensusSummary,
    build_japan_qualification_matrix,
    build_japan_transition_census,
    write_japan_qualification_matrix,
)
from lawvm.japan.review_pack import (
    JPQualificationReviewPack,
    write_japan_qualification_review_pack,
)
from lawvm.japan.qualification_review import (
    JPQualificationDisposition,
    JPQualificationReview,
    JPQualificationReviewDecision,
    write_japan_qualification_review,
)
from lawvm.japan.house import JapanHouseOptions, acquire_japan_house
from lawvm.japan.law_xml import JPLawDocument, parse_japanese_law_xml
from lawvm.japan.models import (
    JPRevisionId,
    JPRevisionRecord,
    parse_law_history,
    revision_xml_locator,
)
from lawvm.japan.sources import (
    JapanArchiveReader,
    open_japan_farchive,
    resolve_japan_farchive_path,
)
from lawvm.japan.house_text import JPHouseManifestation, parse_house_manifestation
from lawvm.japan.house_census import build_japan_house_partition_census
from lawvm.japan.amendment_ast import (
    JPAmendmentClause,
    JPAmendmentParse,
)
from lawvm.japan.amendment_parser import (
    build_japanese_parser_lifecycle_report,
    build_japanese_parser_parity_report,
    parse_japanese_amendments,
)
from lawvm.japan.family_qualification import (
    build_japan_family_qualification_matrix,
)
from lawvm.japan.amendment_xml import parse_japanese_xml_amendments
from lawvm.japan.target_resolution import (
    JPQuoteResolution,
    resolve_japanese_quote_target,
    resolve_japanese_structural_target,
)
from lawvm.japan.commencement import (
    JPCommencementParse,
    JPTemporalAssessment,
    admit_house_commencement_branch,
    admit_external_evidence_appointed_branch,
    assess_revision_commencement,
    parse_house_commencement,
    temporal_admitted_for_operation,
)
from lawvm.japan.external_sources import (
    JPArchivedExternalSourcePageSet,
    JPExternalSourceEvidenceRecord,
    read_japan_external_source_evidence_record,
    read_japan_external_source_page_set,
)
from lawvm.japan.supplementary import (
    JPSupplementaryParse,
    parse_house_supplementary_effects,
)
from lawvm.japan.comparison_table import parse_japanese_comparison_tables
from lawvm.japan.lowering import lower_japanese_clause
from lawvm.japan.replay import replay_japanese_operation, replay_japanese_operation_group
from lawvm.japan.execution_qualification import (
    build_japan_execution_qualification_matrix,
    observe_japan_clause_execution,
)
from lawvm.japan.observed_timeline import (
    JPObservedPrecedenceWitness,
    build_observed_timeline,
    select_observed_checkpoint,
)
from lawvm.japan.observed_lowering import lower_japanese_law_document
from lawvm.japan.observed_projection import audit_observed_projection
from lawvm.japan.dossier import build_quote_dossier
from lawvm.japan.temporal_scope import (
    admit_japan_temporal_scope,
    assess_japan_temporal_scope,
)
from lawvm.japan.temporal_crosswalk import (
    JAPAN_ACT70_CITED_REVISION_ID,
    JAPAN_ACT70_SUBJECT_ID,
    JPAct70TemporalAdmission,
    admit_japan_act70_dependency,
)
from lawvm.japan.checkpoint import compare_japanese_checkpoint
from lawvm.japan.source_bundle import JPSourceSearchAttempt
from lawvm.japan.xml_role_census import build_japan_xml_role_census
from lawvm.japan.replay_corpus import (
    JPCorpusReplayCase,
    JPReplayCaseReceipt,
    JPReplayCorpusReport,
    JPReplayCorpusFileWriteReport,
    JPReplayManifestFileWriteReport,
    JPReplayShard,
    build_japan_replay_manifest_file,
    build_japan_replay_case_manifest,
    iter_japan_replay_manifest_file,
    scan_japan_replay_manifest_file,
)


_ACT_46_EXTERNAL_EVIDENCE_LOCATOR = (
    "jp://source/gazette/20211110/g00254/evidence/503AC0000000046.json"
)
_ACT_46_BRANCH2_EXTERNAL_EVIDENCE_LOCATOR = (
    "jp://source/gazette/20220413/h00714/evidence/"
    "503AC0000000046-item2.json"
)
_ACT_46_BRANCH1_EXTERNAL_EVIDENCE_LOCATOR = (
    "jp://source/gazette/20210709/g00154/evidence/"
    "503AC0000000046-item1.json"
)
_ACT_46_SUBJECT_ID = "503AC0000000046"
_ACT_46_HOUSE_SOURCE_CROSSWALK_RULE_ID = (
    "japan.act46.house_source_subject_crosswalk.v1"
)
_ACT_46_HOUSE_SOURCE_LOCATOR = (
    "jp://source/house/act/204%3A%E4%BB%A4%E5%92%8C%E4%B8%89%E5%B9%B4%E6%B3%95%E5%BE%8B"
    "%E7%AC%AC%E5%9B%9B%E5%8D%81%E5%85%AD%E5%8F%B7%3A"
    "https%3A%2F%2Fwww.shugiin.go.jp%2Finternet%2Fitdb_housei.nsf%2Fhtml%2Fhousei%2F"
    "20420210526046.htm/text.html"
)
_ACT_46_EXTERNAL_SCOPE_ITEM_BY_INSTRUMENT: dict[str, str | None] = {
    "503CO0000000308": None,
    "503CO0000000200": "一",
    "504CO0000000174": "二",
}
_ACT_46_EXTERNAL_BRANCH_SCOPE_RULE_ID = (
    "japan.act46.external_branch_scope_crosswalk.v1"
)
_ACT_70_EXTERNAL_EVIDENCE_LOCATOR = (
    "jp://source/gazette/20201120/g00242/evidence/501AC0000000070.json"
)


@dataclass(frozen=True, slots=True)
class _JPAct46ScopedTemporalAdmission:
    """Operation-local Act 46 temporal result and optional Act-70 dossier.

    The assessment is what existing lower/replay lanes consume.  The nested
    Act-70 admission remains alongside it so a dossier can project the exact
    identity/date join instead of reducing that evidence back to a bare
    boolean or assessment.
    """

    assessment: JPTemporalAssessment
    act70: JPAct70TemporalAdmission | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.assessment, JPTemporalAssessment):
            raise TypeError("assessment must be JPTemporalAssessment")
        if self.act70 is not None and not isinstance(
            self.act70, JPAct70TemporalAdmission
        ):
            raise TypeError(
                "act70 must be JPAct70TemporalAdmission or None"
            )


class _JapanCliArchive(JapanArchiveReader, Protocol):
    def close(self) -> None: ...


@dataclass(frozen=True, slots=True)
class _JPHouseReplayCacheEntry:
    """Parsed source bundle reused by one bounded replay shard."""

    manifestation: JPHouseManifestation
    parsed: StageResult[JPAmendmentParse]
    supplementary: StageResult[JPSupplementaryParse]


@dataclass(slots=True)
class _JPHouseReplayCache:
    """Bounded source-root cache with explicit eviction at shard end.

    Parsing a House manifestation is the dominant per-case cost.  The cache
    is deliberately bounded and stores only typed source/syntax carriers; it
    never grants replay authority.  ``clear`` is the source-root lifecycle
    seam required before a long run releases the retained trees.
    """

    max_entries: int = 64
    _entries: OrderedDict[str, _JPHouseReplayCacheEntry] = field(
        default_factory=OrderedDict
    )

    def __post_init__(self) -> None:
        if type(self.max_entries) is not int or self.max_entries <= 0:
            raise ValueError("House replay cache max_entries must be positive")
        self._entries.clear()

    def get(
        self, archive: JapanArchiveReader, locator: str
    ) -> _JPHouseReplayCacheEntry:
        entry = self._entries.pop(locator, None)
        if entry is not None:
            self._entries[locator] = entry
            return entry
        manifestation, parsed = _read_house_manifestation(archive, locator)
        entry = _JPHouseReplayCacheEntry(
            manifestation=manifestation,
            parsed=parsed,
            supplementary=parse_house_supplementary_effects(manifestation),
        )
        self._entries[locator] = entry
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)
        return entry

    def clear(self) -> None:
        self._entries.clear()


@dataclass(frozen=True, slots=True)
class JapanInventory:
    archive: str
    history_count: int
    revision_xml_count: int
    acquisition_run_count: int
    acquisition_manifest_count: int
    acquisition_failure_count: int
    bulk_manifest_count: int
    bulk_xml_member_count: int
    attachment_archive_count: int
    attachment_member_count: int
    law_data_count: int
    attachment_expectation_count: int
    response_envelope_count: int
    house_session_count: int
    house_act_record_count: int
    house_text_count: int
    source_failure_count: int

    def as_dict(self) -> dict[str, object]:
        return {
            "archive": self.archive,
            "history_count": self.history_count,
            "revision_xml_count": self.revision_xml_count,
            "acquisition_run_count": self.acquisition_run_count,
            "acquisition_manifest_count": self.acquisition_manifest_count,
            "acquisition_failure_count": self.acquisition_failure_count,
            "bulk_manifest_count": self.bulk_manifest_count,
            "bulk_xml_member_count": self.bulk_xml_member_count,
            "attachment_archive_count": self.attachment_archive_count,
            "attachment_member_count": self.attachment_member_count,
            "law_data_count": self.law_data_count,
            "attachment_expectation_count": self.attachment_expectation_count,
            "response_envelope_count": self.response_envelope_count,
            "house_session_count": self.house_session_count,
            "house_act_record_count": self.house_act_record_count,
            "house_text_count": self.house_text_count,
            "source_failure_count": self.source_failure_count,
        }


def main(args: Namespace) -> None:
    command = args.japan_command
    if command == "acquire":
        report = acquire_japan_corpus(
            JapanAcquisitionOptions(
                db_path=_path_arg(args, "dest"),
                workers=int(args.workers),
                page_size=int(args.page_size),
                current_only=bool(args.current_only),
                max_laws=_optional_int(args, "max_laws"),
                max_revisions=_optional_int(args, "max_revisions"),
                strict=bool(args.strict),
                min_interval_seconds=float(args.min_interval),
                progress_every=int(args.progress_every),
                history_circuit_breaker=int(args.history_circuit_breaker),
                retry_only=bool(args.retry_only),
            )
        )
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        if report.failures:
            raise SystemExit(1)
        return
    if command == "bulk":
        report = acquire_japan_bulk(
            JapanBulkOptions(
                db_path=_path_arg(args, "dest"),
                zip_path=Path(str(args.zip)),
                url=str(args.url) if args.url else JapanBulkOptions().url,
                download=not bool(args.no_download),
                timeout_seconds=int(args.timeout),
                retries=int(args.retries),
                max_member_bytes=int(args.max_member_bytes),
                max_members=_optional_int(args, "max_members"),
                progress_every=int(args.progress_every),
            )
        )
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        if report.failures:
            raise SystemExit(1)
        return
    if command == "attachments":
        report = acquire_japan_attachments(
            JapanAttachmentOptions(
                db_path=_path_arg(args, "dest"),
                min_interval_seconds=float(args.min_interval),
                max_revisions=_optional_int(args, "max_revisions"),
                max_zip_bytes=int(args.max_zip_bytes),
                max_members=int(args.max_members),
                max_total_uncompressed_bytes=int(args.max_total_uncompressed_bytes),
                max_member_bytes=int(args.max_member_bytes),
                progress_every=int(args.progress_every),
                retry_only=bool(args.retry_only),
            )
        )
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        if report.failures:
            raise SystemExit(1)
        return
    if command == "law-data":
        report = acquire_japan_law_data(
            JapanLawDataOptions(
                db_path=_path_arg(args, "dest"),
                min_interval_seconds=float(args.min_interval),
                max_revisions=_optional_int(args, "max_revisions"),
                progress_every=int(args.progress_every),
                strict=bool(args.strict),
                retry_only=bool(args.retry_only),
            )
        )
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        if report.failures:
            raise SystemExit(1)
        return
    if command == "house":
        report = acquire_japan_house(
            JapanHouseOptions(
                db_path=_path_arg(args, "dest"),
                min_interval_seconds=float(args.min_interval),
                max_sessions=_optional_int(args, "max_sessions"),
                target_law_numbers=tuple(str(value) for value in args.law_number),
                from_egov_history=not bool(args.no_egov_targets),
                fetch_texts=not bool(args.index_only),
                progress_every=int(args.progress_every),
            )
        )
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
        if report.failures:
            raise SystemExit(1)
        return
    if command == "inventory":
        inventory = inventory_japan(_path_arg(args, "dest"))
        if bool(args.json):
            print(json.dumps(inventory.as_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"Japan farchive: {inventory.archive}")
            print(f"  law histories:       {inventory.history_count:,}")
            print(f"  revision XML:        {inventory.revision_xml_count:,}")
            print(f"  acquisition runs:    {inventory.acquisition_run_count:,}")
            print(
                f"  acquisition manifests:{inventory.acquisition_manifest_count:,}"
            )
            print(f"  acquisition failures:{inventory.acquisition_failure_count:,}")
            print(f"  bulk manifests:      {inventory.bulk_manifest_count:,}")
            print(f"  bulk XML members:    {inventory.bulk_xml_member_count:,}")
            print(f"  attachment archives: {inventory.attachment_archive_count:,}")
            print(f"  attachment members:  {inventory.attachment_member_count:,}")
            print(f"  law_data envelopes:  {inventory.law_data_count:,}")
            print(
                f"  attachment indexes:  {inventory.attachment_expectation_count:,}"
            )
            print(f"  response envelopes:   {inventory.response_envelope_count:,}")
            print(f"  House sessions:      {inventory.house_session_count:,}")
            print(f"  House Act records:   {inventory.house_act_record_count:,}")
            print(f"  House Act texts:     {inventory.house_text_count:,}")
            print(f"  source-lane failures: {inventory.source_failure_count:,}")
        return
    if command == "acquisition-audit":
        archive = open_japan_farchive(
            _path_arg(args, "dest"), readonly=True, allow_active_report=True
        )
        try:
            audit = audit_japan_acquisition_run(
                archive, str(args.run_id) if args.run_id else None
            )
        finally:
            archive.close()
        print(json.dumps(audit.as_dict(), ensure_ascii=False, indent=2))
        if not audit.clean:
            raise SystemExit(1)
        return
    if command == "show":
        document = read_revision_document(
            _path_arg(args, "dest"), str(args.revision_id)
        )
        payload = _document_summary(document)
        if bool(args.json):
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"Japan revision: {document.revision_id.raw}")
            print(f"  law:          {document.law_id}")
            print(f"  title:        {document.title}")
            print(f"  type/language:{document.law_type}/{document.language}")
            print(f"  articles:     {payload['article_count']:,}")
            print(f"  supplements:  {len(document.supplements):,}")
            print(f"  observations: {len(document.observations):,}")
        return
    if command == "parse-xml-amendment":
        payload = parse_xml_amendment_japan(
            _path_arg(args, "dest"), str(args.revision_id)
        )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if command == "census":
        summary = census_japan(_path_arg(args, "dest"), _optional_int(args, "max_rows"))
        if args.out:
            output = Path(args.out)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("w", encoding="utf-8") as handle:
                for row in summary.transitions:
                    handle.write(json.dumps(row.as_dict(), ensure_ascii=False) + "\n")
        if bool(args.json):
            print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"Japan transition census: {len(summary.transitions):,} rows")
            for outcome, count in sorted(summary.outcome_counts.items()):
                print(f"  {outcome}: {count:,}")
            print(f"  malformed histories: {summary.malformed_history_count:,}")
        return
    if command == "edge-census":
        summary = edge_census_japan(_path_arg(args, "dest"), _optional_int(args, "max_edges"))
        if args.out:
            output = Path(args.out)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("w", encoding="utf-8") as handle:
                for edge in summary.edges:
                    handle.write(json.dumps(edge.as_dict(), ensure_ascii=False) + "\n")
        if bool(args.json):
            print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"Japan edge census: {len(summary.edges):,} edges")
            for disposition, count in sorted(summary.qualification_counts.items()):
                print(f"  {disposition}: {count:,}")
            print(f"  history rows: {summary.revision_row_count:,}")
            print(f"  total edges accounted: {summary.total_edge_count:,}")
            print(f"  omitted by scope cap: {summary.omitted_edge_count:,}")
            print(f"  malformed histories: {summary.malformed_history_count:,}")
        return
    if command == "qualification-matrix":
        summary = edge_census_japan(
            _path_arg(args, "dest"), _optional_int(args, "max_edges")
        )
        matrix = build_japan_qualification_matrix(
            summary, limit=int(args.limit)
        )
        if args.out:
            write_japan_qualification_matrix(matrix, Path(args.out))
        print(json.dumps(matrix.as_dict(), ensure_ascii=False, indent=2))
        return
    if command == "qualification-review-pack":
        summary = edge_census_japan(
            _path_arg(args, "dest"), _optional_int(args, "max_edges")
        )
        matrix = build_japan_qualification_matrix(summary, limit=int(args.limit))
        pack = JPQualificationReviewPack(matrix=matrix)
        payload = pack.as_dict()
        if args.out:
            receipt = write_japan_qualification_review_pack(pack, Path(args.out))
            payload["export_receipt"] = receipt.as_dict()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if command == "qualification-review":
        summary = edge_census_japan(
            _path_arg(args, "dest"), _optional_int(args, "max_edges")
        )
        matrix = build_japan_qualification_matrix(summary, limit=int(args.limit))
        decisions_path = Path(str(args.decisions))
        raw_decisions = json.loads(decisions_path.read_text(encoding="utf-8"))
        if isinstance(raw_decisions, dict):
            raw_decisions = raw_decisions.get("decisions")
        if not isinstance(raw_decisions, list):
            raise ValueError(
                "Japan qualification decisions JSON must be a list or an object with "
                "a decisions list"
            )
        decisions: list[JPQualificationReviewDecision] = []
        for index, item in enumerate(raw_decisions):
            if not isinstance(item, Mapping):
                raise ValueError(
                    f"qualification decision {index} must be a JSON object"
                )
            row = cast(Mapping[str, object], item)
            allowed = {"edge_id", "disposition", "rationale", "reviewer", "evidence_ids"}
            extra = set(row) - allowed
            missing = {"edge_id", "disposition", "rationale", "reviewer"} - set(row)
            if extra or missing:
                raise ValueError(
                    f"qualification decision {index} has invalid keys "
                    f"(missing={sorted(missing)!r}, extra={sorted(extra)!r})"
                )
            evidence_ids = row.get("evidence_ids", ())
            if not isinstance(evidence_ids, list):
                raise ValueError(
                    f"qualification decision {index}.evidence_ids must be a list"
                )
            required_text: dict[str, str] = {}
            for key in ("edge_id", "disposition", "rationale", "reviewer"):
                value = row[key]
                if type(value) is not str or not value.strip():
                    raise ValueError(
                        f"qualification decision {index}.{key} must be non-empty text"
                    )
                required_text[key] = value
            if any(type(value) is not str or not value.strip() for value in evidence_ids):
                raise ValueError(
                    f"qualification decision {index}.evidence_ids must contain text"
                )
            decisions.append(
                JPQualificationReviewDecision(
                    edge_id=required_text["edge_id"],
                    disposition=cast(
                        JPQualificationDisposition, required_text["disposition"]
                    ),
                    rationale=required_text["rationale"],
                    reviewer=required_text["reviewer"],
                    evidence_ids=tuple(cast(list[str], evidence_ids)),
                )
            )
        review = JPQualificationReview.from_matrix(matrix, tuple(decisions))
        payload = review.as_dict()
        if args.out:
            receipt = write_japan_qualification_review(review, Path(args.out))
            payload["export_receipt"] = receipt.as_dict()
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if command == "xml-role-census":
        archive = open_japan_farchive(_path_arg(args, "dest"), readonly=True)
        try:
            census = build_japan_xml_role_census(
                archive, max_documents=_optional_int(args, "max_documents")
            )
        finally:
            archive.close()
        projected = _strict_payload(
            census.as_dict(), strict=bool(getattr(args, "strict", False))
        )
        if args.out:
            output = Path(args.out)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(projected, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        _print_japan_payload(
            census.as_dict(), strict=bool(getattr(args, "strict", False))
        )
        return
    if command == "attachment-role-census":
        archive = open_japan_farchive(_path_arg(args, "dest"), readonly=True)
        try:
            census = build_japan_attachment_role_census(
                archive, max_members=_optional_int(args, "max_members")
            )
        finally:
            archive.close()
        projected = _strict_payload(
            census.as_dict(), strict=bool(getattr(args, "strict", False))
        )
        if args.out:
            output = Path(args.out)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(projected, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        _print_japan_payload(
            census.as_dict(), strict=bool(getattr(args, "strict", False))
        )
        return
    if command == "house-partition-census":
        archive = open_japan_farchive(_path_arg(args, "dest"), readonly=True)
        try:
            census = build_japan_house_partition_census(
                archive,
                max_manifests=_optional_int(args, "max_manifests"),
            )
        finally:
            archive.close()
        projected = _strict_payload(
            census.as_dict(), strict=bool(getattr(args, "strict", False))
        )
        if args.out:
            output = Path(args.out)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(projected, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        _print_japan_payload(
            census.as_dict(), strict=bool(getattr(args, "strict", False))
        )
        return
    if command == "observe-attachment":
        archive = _open_archive_for_cli(_path_arg(args, "dest"))
        try:
            raw = archive.get(str(args.locator))
            if raw is None:
                raise FileNotFoundError(
                    f"JAPAN_ATTACHMENT_MEMBER_MISSING: {args.locator}"
                )
        finally:
            archive.close()
        result = extract_japan_attachment_observation(
            raw,
            locator=str(args.locator),
            media_type=str(args.media_type) if args.media_type else None,
            max_pages=int(args.max_pages),
            max_text_chars=int(args.max_text_chars),
        )
        coverage = result.coverage
        print(
            json.dumps(
                {
                    "observation": result.value.as_dict(),
                    "residuals": [
                        {
                            "kind": item.kind,
                            "reason": item.reason,
                            "scope": item.scope,
                            "text": item.text,
                            "blocking": item.blocking,
                        }
                        for item in result.residuals
                    ],
                    "coverage": {
                        "unit": coverage.unit,
                        "total": coverage.total,
                        "owned": coverage.owned,
                        "residual": coverage.residual,
                        "violation": coverage.violation,
                        "is_partition": coverage.is_partition(),
                    },
                    "replay_authorized": result.authority.effect_execution_authorization,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    if command == "source-inspect":
        payload = source_inspect_japan(
            _path_arg(args, "dest"),
            str(args.house_locator),
            str(args.old_text) if args.old_text else "",
        )
        _print_japan_payload(payload, strict=bool(getattr(args, "strict", False)))
        return
    if command == "parse-amendment":
        payload = parse_amendment_japan(
            _path_arg(args, "dest"),
            str(args.house_locator),
            str(args.old_text) if args.old_text else "",
        )
        _print_japan_payload(payload, strict=bool(getattr(args, "strict", False)))
        return
    if command == "parse-supplementary":
        payload = parse_supplementary_japan(
            _path_arg(args, "dest"), str(args.house_locator)
        )
        _print_japan_payload(payload, strict=bool(getattr(args, "strict", False)))
        return
    if command == "parse-comparison-table":
        payload = parse_comparison_table_japan(
            _path_arg(args, "dest"), str(args.house_locator)
        )
        _print_japan_payload(payload, strict=bool(getattr(args, "strict", False)))
        return
    if command == "lower":
        payload = lower_japan(
            _path_arg(args, "dest"),
            str(args.house_locator),
            str(args.revision_id),
            str(args.old_text) if args.old_text else "",
        )
        _print_japan_payload(payload, strict=bool(getattr(args, "strict", False)))
        return
    if command == "replay":
        payload = replay_japan(
            _path_arg(args, "dest"),
            str(args.house_locator),
            str(args.revision_id),
            str(args.old_text) if args.old_text else "",
            authorize=bool(args.authorize),
            strict=bool(args.strict),
        )
        _print_japan_payload(payload, strict=bool(getattr(args, "strict", False)))
        return
    if command == "pit":
        payload = pit_japan(
            _path_arg(args, "dest"),
            str(args.law_id),
            date.fromisoformat(str(args.as_of)),
            precedence_witness_path=(
                Path(str(args.precedence_witness))
                if args.precedence_witness
                else None
            ),
        )
        _print_japan_payload(payload, strict=bool(getattr(args, "strict", False)))
        return
    if command == "dossier":
        payload = dossier_japan(
            _path_arg(args, "dest"),
            str(args.house_locator),
            str(args.revision_id),
            str(args.old_text) if args.old_text else "",
        )
        strict = bool(getattr(args, "strict", False))
        projected = _strict_payload(payload, strict=strict)
        rendered = json.dumps(projected, ensure_ascii=False, indent=2)
        output_path = getattr(args, "out", None)
        if output_path:
            output = Path(str(output_path))
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        if strict and projected["strict_blocked"] is True:
            raise SystemExit(1)
        return
    if command == "profile":
        payload = profile_japan_dossier(
            _path_arg(args, "dest"),
            str(args.house_locator),
            str(args.revision_id),
            str(args.old_text) if args.old_text else "",
            output_path=Path(str(args.out)) if args.out else None,
            top=int(args.top),
        )
        projected = _strict_payload(payload, strict=bool(args.strict))
        print(json.dumps(projected, ensure_ascii=False, indent=2))
        if bool(args.strict) and projected["strict_blocked"] is True:
            raise SystemExit(1)
        return
    if command == "replay-corpus":
        shard = _replay_shard(args)
        if args.out:
            report = replay_corpus_japan_file(
                _path_arg(args, "dest"),
                Path(str(args.manifest)),
                Path(str(args.out)),
                max_cases=_optional_int(args, "max_cases"),
                scope_label=str(args.scope_label),
                shard=shard,
                cache_house_sources=True,
            )
        else:
            report = replay_corpus_japan(
                _path_arg(args, "dest"),
                Path(str(args.manifest)),
                max_cases=_optional_int(args, "max_cases"),
                scope_label=str(args.scope_label),
                shard=shard,
            )
        projected = report.as_dict()
        if bool(args.strict):
            projected["strict_profile"] = "japan.replay.corpus.strict.v1"
            projected["strict_blocked"] = not report.zero_error_rate
        if args.out and not isinstance(report, JPReplayCorpusFileWriteReport):
            output = Path(str(args.out))
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(
                json.dumps(projected, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        print(json.dumps(projected, ensure_ascii=False, indent=2))
        if bool(args.strict) and not report.zero_error_rate:
            raise SystemExit(1)
        return
    if command == "build-replay-manifest":
        archive = _open_archive_for_cli(_path_arg(args, "dest"))
        try:
            max_edges = _optional_int(args, "max_edges")
            max_cases = _optional_int(args, "max_cases")
            if args.out:
                report = build_japan_replay_manifest_file(
                    archive,
                    Path(str(args.out)),
                    max_edges=max_edges,
                    max_cases=max_cases,
                )
            else:
                report = build_japan_replay_case_manifest(
                    archive,
                    max_edges=max_edges,
                    max_cases=max_cases,
                )
        finally:
            archive.close()
        projected = report.as_dict()
        print(json.dumps(projected, ensure_ascii=False, indent=2))
        if isinstance(report, JPReplayManifestFileWriteReport):
            strict_blocked = (
                not report.accounting_complete
                or report.census_omitted_edge_count > 0
                or report.omitted_case_count > 0
                or report.residual_count > 0
            )
        else:
            strict_blocked = (
                not report.accounting_complete
                or report.census_omitted_edge_count > 0
                or report.omitted_case_count > 0
                or bool(report.residuals)
            )
        if bool(args.strict) and strict_blocked:
            raise SystemExit(1)
        return
    raise SystemExit(f"unknown japan command: {command!r}")


def inventory_japan(db_path: Path | None = None) -> JapanInventory:
    if db_path is None:
        db_path, _rule = resolve_japan_farchive_path()
    if not db_path.exists():
        raise FileNotFoundError(
            f"JAPAN_FARCHIVE_MISSING: archive does not exist: {db_path}"
        )
    archive = open_japan_farchive(db_path, readonly=True)
    try:
        run_locators = archive.locators("jp://acquisition/run/%.json")
        return JapanInventory(
            archive=str(db_path),
            history_count=len(archive.locators("jp://law/%/history.json")),
            revision_xml_count=len(archive.locators("jp://law/%/revision/%.xml")),
            acquisition_run_count=sum(
                _is_acquisition_run_report_locator(locator) for locator in run_locators
            ),
            acquisition_manifest_count=len(
                archive.locators("jp://acquisition/run/%/manifest.json")
            ),
            acquisition_failure_count=len(
                archive.locators("jp://acquisition/run/%/failure/%.json")
            ),
            bulk_manifest_count=len(
                archive.locators("jp://source/egov/bulk/%/manifest.json")
            ),
            bulk_xml_member_count=len(
                archive.locators("jp://source/egov/bulk/%/member/%")
            ),
            attachment_archive_count=len(
                archive.locators("jp://law/%/revision/%/attachments.zip")
            ),
            attachment_member_count=len(
                archive.locators("jp://law/%/revision/%/attachment/%")
            ),
            law_data_count=len(
                archive.locators("jp://law/%/revision/%/data.json")
            ),
            attachment_expectation_count=len(
                archive.locators("jp://law/%/revision/%/data.json.attachments.json")
            ),
            response_envelope_count=(
                len(archive.locators("jp://acquisition/run/%/catalog/%.response.json"))
                + len(
                    archive.locators(
                        "jp://acquisition/run/%/history/%/attempt/%.response.json"
                    )
                )
                + len(archive.locators("jp://acquisition/run/%/revision/%.response.json"))
                + len(
                    archive.locators(
                        "jp://acquisition/law-data/run/%/response/%.response.json"
                    )
                )
                + len(
                    archive.locators(
                        "jp://acquisition/attachment/run/%/response/%.response.json"
                    )
                )
            ),
            house_session_count=len(
                archive.locators("jp://source/house/session/%/index.html")
            ),
            house_act_record_count=len(
                archive.locators("jp://source/house/act/%/record.json")
            ),
            house_text_count=len(
                archive.locators("jp://source/house/act/%/text.html")
            ),
            source_failure_count=(
                len(archive.locators("jp://acquisition/run/%/failure/%.json"))
                + len(archive.locators("jp://acquisition/law-data/run/%/failure/%.json"))
                + len(archive.locators("jp://acquisition/japan-attachments/failure/%.json"))
                + len(archive.locators("jp://acquisition/japan-house/failure/%.json"))
                + len(archive.locators("jp://source/egov/bulk/%/failure/%.json"))
            ),
        )
    finally:
        archive.close()


def _is_acquisition_run_report_locator(locator: str) -> bool:
    """Distinguish top-level run reports from nested receipts/manifests."""

    prefix = "jp://acquisition/run/"
    if not locator.startswith(prefix):
        return False
    tail = locator.removeprefix(prefix)
    return tail.endswith(".json") and "/" not in tail


def census_japan(db_path: Path | None, max_rows: int | None) -> JPCensusSummary:
    if db_path is None:
        db_path, _rule = resolve_japan_farchive_path()
    if not db_path.exists():
        raise FileNotFoundError(
            f"JAPAN_FARCHIVE_MISSING: archive does not exist: {db_path}"
        )
    archive = open_japan_farchive(db_path, readonly=True)
    try:
        return build_japan_source_census(archive, max_rows=max_rows)
    finally:
        archive.close()


def edge_census_japan(
    db_path: Path | None, max_edges: int | None
) -> JPEdgeCensusSummary:
    if db_path is None:
        db_path, _rule = resolve_japan_farchive_path()
    if not db_path.exists():
        raise FileNotFoundError(
            f"JAPAN_FARCHIVE_MISSING: archive does not exist: {db_path}"
        )
    archive = open_japan_farchive(db_path, readonly=True)
    try:
        return build_japan_transition_census(archive, max_edges=max_edges)
    finally:
        archive.close()


def read_revision_document(
    db_path: Path | None, revision_raw: str
) -> JPLawDocument:
    revision = JPRevisionId.parse(revision_raw)
    if db_path is None:
        db_path, _rule = resolve_japan_farchive_path()
    if not db_path.exists():
        raise FileNotFoundError(
            f"JAPAN_FARCHIVE_MISSING: archive does not exist: {db_path}"
        )
    archive = open_japan_farchive(db_path, readonly=True)
    try:
        locator = revision_xml_locator(revision)
        raw = archive.get(locator)
        if raw is None:
            raise FileNotFoundError(
                f"JAPAN_REVISION_XML_MISSING: archive has no {locator}"
            )
    finally:
        archive.close()
    return parse_japanese_law_xml(
        raw,
        law_id=revision.law_id,
        revision_id=revision,
        source_locator=locator,
    )


def parse_xml_amendment_japan(
    db_path: Path | None, revision_raw: str
) -> dict[str, object]:
    """Project observation-only XML amendment candidates for one revision."""
    document = read_revision_document(db_path, revision_raw)
    parsed = parse_japanese_xml_amendments(document)
    coverage = parsed.coverage
    return {
        "revision_id": revision_raw,
        "source_locator": document.source_locator,
        "parse": parsed.value.as_dict(),
        "residuals": [item.kind for item in parsed.residuals],
        "coverage": {
            "unit": coverage.unit,
            "total": coverage.total,
            "owned": coverage.owned,
            "residual": coverage.residual,
            "violation": coverage.violation,
            "totality_claimed": coverage.totality_claimed,
            "is_partition": coverage.is_partition(),
        },
    }


def _read_house_manifestation(
    archive: JapanArchiveReader, locator: str
) -> tuple[JPHouseManifestation, StageResult[JPAmendmentParse]]:
    raw = archive.get(locator)
    if raw is None:
        raise FileNotFoundError(f"JAPAN_HOUSE_TEXT_MISSING: {locator}")
    manifestation = parse_house_manifestation(
        raw,
        locator=locator,
        artifact_id=locator,
    )
    parsed = parse_japanese_amendments(manifestation)
    return manifestation, parsed


def _select_clause(
    parsed: StageResult[JPAmendmentParse], old_text: str, clause_id: str = ""
) -> JPAmendmentClause:
    clauses = _candidate_clauses(parsed, old_text, clause_id)
    if old_text:
        detail = f"old_text={old_text[:120]!r}"
    else:
        detail = "old_text not supplied"
    if len(clauses) != 1:
        raise ValueError(
            "JAPAN_CLAUSE_SELECTION_UNRESOLVED: expected exactly one clause; "
            f"candidates={len(clauses)} {detail}"
        )
    return clauses[0]


def _candidate_clauses(
    parsed: StageResult[JPAmendmentParse],
    old_text: str,
    clause_id: str = "",
) -> tuple[JPAmendmentClause, ...]:
    """Return the explicitly scoped clause candidates without choosing one."""

    clauses = parsed.value.clauses
    if clause_id:
        clauses = tuple(item for item in clauses if item.clause_id == clause_id)
    if old_text:
        return tuple(item for item in clauses if item.old_text.text == old_text)
    return clauses


def _select_clauses_by_ids(
    parsed: StageResult[JPAmendmentParse], clause_ids: tuple[str, ...]
) -> tuple[JPAmendmentClause, ...]:
    if not clause_ids:
        return ()
    if len(set(clause_ids)) != len(clause_ids):
        raise ValueError("JAPAN_CLAUSE_GROUP_DUPLICATE_ID")
    by_id = {item.clause_id: item for item in parsed.value.clauses}
    selected: list[JPAmendmentClause] = []
    for clause_id in clause_ids:
        clause = by_id.get(clause_id)
        if clause is None:
            raise ValueError(f"JAPAN_CLAUSE_GROUP_MEMBER_MISSING: {clause_id}")
        selected.append(clause)
    return tuple(selected)


def _resolve_japanese_clause_target(
    statute: IRStatute,
    clause: JPAmendmentClause,
    *,
    surface_cache: dict[int, str] | None = None,
) -> StageResult[JPQuoteResolution]:
    """Route each typed amendment family to its owning target resolver."""
    expected_target_law_number = _expected_target_law_number(statute)

    if clause.family == "exact_quote":
        return resolve_japanese_quote_target(
            statute,
            clause,
            expected_target_law_number=expected_target_law_number,
            _surface_cache=surface_cache,
        )
    return resolve_japanese_structural_target(
        statute,
        clause,
        expected_target_law_number=expected_target_law_number,
    )


def _expected_target_law_number(statute: IRStatute) -> str | None:
    """Read the observed checkpoint's declared law number for binding only."""
    value = statute.metadata.get("law_num")
    if isinstance(value, str) and value.strip():
        return value
    return None


def _parse_japanese_temporal(
    manifestation: JPHouseManifestation, record: JPRevisionRecord
) -> tuple[StageResult[JPCommencementParse], StageResult[JPTemporalAssessment]]:
    """Parse source commencement facts before assessing replay time."""

    source = parse_house_commencement(manifestation)
    assessment = assess_revision_commencement(record, source.value)
    if (
        not source.residuals
        and len(source.value.facts) == 1
        and len(assessment.value.branches) == 1
        and assessment.value.branches[0].source_fact.kind
        in {"fixed_date", "promulgation_day", "elapsed_time"}
    ):
        branch = assessment.value.branches[0]
        admitted = admit_house_commencement_branch(
            assessment.value,
            manifestation,
            branch_id=branch.branch_id,
        )
        return source, admitted
    return source, assessment


def _read_act_46_external_evidence(
    archive: JapanArchiveReader, record: JPRevisionRecord, source_locator: str
) -> StageResult[JPExternalSourceEvidenceRecord | None]:
    """Read the exact archived Gazette dossier for Act 46 when applicable.

    This is deliberately an observation hook.  It is exposed to the dossier
    projection but does not alter commencement assessment or replay authority.
    The exact House locator is a named source crosswalk because replay-corpus
    edges carry the pre-amendment revision's law ID, not the Act 46 source ID;
    a different source artifact never broadens into this subject.
    """

    amendment_law_id = record.amendment_law_id or record.revision_id.amendment_law_id
    if (
        amendment_law_id != _ACT_46_SUBJECT_ID
        and source_locator != _ACT_46_HOUSE_SOURCE_LOCATOR
    ):
        return StageResult(value=None)
    return read_japan_external_source_evidence_record(
        archive,
        _ACT_46_EXTERNAL_EVIDENCE_LOCATOR,
        expected_subject_id=_ACT_46_SUBJECT_ID,
    )


def _read_act_46_external_evidence_records(
    archive: JapanArchiveReader, record: JPRevisionRecord, source_locator: str
) -> StageResult[tuple[JPExternalSourceEvidenceRecord, ...]]:
    """Read every exact Act 46 Gazette dossier without granting authority.

    The record/source-locator crosswalk is governed by
    ``_ACT_46_HOUSE_SOURCE_CROSSWALK_RULE_ID`` and is intentionally exact.
    """

    amendment_law_id = record.amendment_law_id or record.revision_id.amendment_law_id
    if (
        amendment_law_id != _ACT_46_SUBJECT_ID
        and source_locator != _ACT_46_HOUSE_SOURCE_LOCATOR
    ):
        return StageResult(value=())
    records: list[JPExternalSourceEvidenceRecord] = []
    residuals: list[Residual] = []
    for locator in (
        _ACT_46_EXTERNAL_EVIDENCE_LOCATOR,
        _ACT_46_BRANCH1_EXTERNAL_EVIDENCE_LOCATOR,
        _ACT_46_BRANCH2_EXTERNAL_EVIDENCE_LOCATOR,
    ):
        result = read_japan_external_source_evidence_record(
            archive, locator, expected_subject_id=_ACT_46_SUBJECT_ID
        )
        residuals.extend(result.residuals)
        if result.value is not None:
            records.append(result.value)
    if residuals:
        return StageResult(value=tuple(records), residuals=tuple(residuals))
    return StageResult(value=tuple(records))


def _read_act_70_dependency_sources(
    archive: JapanArchiveReader,
) -> StageResult[
    tuple[JPArchivedExternalSourcePageSet, JPExternalSourceEvidenceRecord] | None
]:
    """Read the exact Act-70 Gazette page-set and evidence receipt."""

    evidence = read_japan_external_source_evidence_record(
        archive,
        _ACT_70_EXTERNAL_EVIDENCE_LOCATOR,
        expected_subject_id=JAPAN_ACT70_SUBJECT_ID,
    )
    if evidence.value is None:
        return StageResult(value=None, residuals=evidence.residuals)
    page_set = read_japan_external_source_page_set(
        archive,
        evidence.value.page_set_receipt_locator,
        expected_subject_id=JAPAN_ACT70_SUBJECT_ID,
    )
    if page_set.value is None:
        return StageResult(
            value=None,
            residuals=(*evidence.residuals, *page_set.residuals),
        )
    return StageResult(
        value=(page_set.value, evidence.value),
        residuals=(*evidence.residuals, *page_set.residuals),
    )


def _read_exact_japan_revision_record(
    archive: JapanArchiveReader,
    revision_raw: str,
) -> StageResult[JPRevisionRecord | None]:
    """Read one cited revision row without treating its XML as authority."""

    revision = JPRevisionId.parse(revision_raw)
    locator = f"jp://law/{revision.law_id}/history.json"
    raw = archive.get(locator)
    if raw is None:
        return StageResult(
            value=None,
            residuals=(
                Residual(
                    kind="japan_act70_cited_history_missing",
                    reason="exact cited-work history is absent from the archive",
                    scope=revision_raw,
                    source_unit_id=locator,
                    text=locator,
                    blocking=True,
                ),
            ),
        )
    history = parse_law_history(raw, endpoint=locator)
    record = next(
        (item for item in history.revisions if item.revision_id.raw == revision_raw),
        None,
    )
    if record is None:
        return StageResult(
            value=None,
            residuals=(
                Residual(
                    kind="japan_act70_cited_revision_missing",
                    reason="exact cited-work revision is absent from its history",
                    scope=revision_raw,
                    source_unit_id=locator,
                    text=revision_raw,
                    blocking=True,
                ),
            ),
        )
    return StageResult(value=record)


def _admit_act_46_scoped_temporal_branch_record(
    archive: JapanArchiveReader,
    manifestation: JPHouseManifestation,
    clause: JPAmendmentClause,
    temporal: JPTemporalAssessment,
    temporal_scope: object,
    evidence_records: tuple[JPExternalSourceEvidenceRecord, ...],
) -> StageResult[_JPAct46ScopedTemporalAdmission]:
    """Promote a uniquely crosswalked Act 46 branch for one clause.

    The instrument→numbered-item table is a named source adjudication, not a
    date or text guess.  It is intentionally limited to the archived Act 46
    dossiers and leaves unrepresented dependency/savings branches untouched.
    """

    from lawvm.japan.temporal_scope import JPTemporalScopeDecision

    if type(temporal_scope) is not JPTemporalScopeDecision:
        raise TypeError("temporal_scope must be exactly JPTemporalScopeDecision")
    if type(manifestation) is not JPHouseManifestation:
        raise TypeError("manifestation must be exactly JPHouseManifestation")
    if temporal_scope.status != "selected_witness_pending":
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(assessment=temporal)
        )
    if len(temporal_scope.selected_branch_ids) != 1:
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(assessment=temporal)
        )
    selected_id = temporal_scope.selected_branch_ids[0]
    selected = next(
        (item for item in temporal.branches if item.branch_id == selected_id),
        None,
    )
    if selected is None:
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(assessment=temporal),
            residuals=(
                Residual(
                    kind="japan_temporal_scope_branch_missing",
                    reason="scope decision names no branch in the temporal assessment",
                    scope=clause.clause_id,
                    text=selected_id,
                    blocking=True,
                ),
            ),
        )
    scope_item = (
        selected.source_fact.scope.item_label
        if selected.source_fact.scope is not None
        else None
    )
    if selected.source_fact.kind in {
        "fixed_date",
        "promulgation_day",
        "elapsed_time",
    }:
        # A scoped fixed/promulgation/elapsed branch has an exact witness in
        # the immutable House manifestation itself.  Promote that branch
        # through the source-span admission seam, then apply the already
        # selected clause-local scope.  This does not choose among branches;
        # competing facts remain residual evidence on the result.
        admitted_house = admit_house_commencement_branch(
            temporal,
            manifestation,
            branch_id=selected_id,
        )
        if admitted_house.value is None:
            return StageResult(
                value=_JPAct46ScopedTemporalAdmission(assessment=temporal),
                residuals=admitted_house.residuals,
            )
        admitted_scope = admit_japan_temporal_scope(
            admitted_house.value,
            replace(temporal_scope, status="selected_admitted"),
        )
        if admitted_scope.value is None:
            return StageResult(
                value=_JPAct46ScopedTemporalAdmission(
                    assessment=admitted_house.value
                ),
                residuals=(
                    *admitted_house.residuals,
                    *admitted_scope.residuals,
                ),
                coverage=admitted_scope.coverage,
            )
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(
                assessment=admitted_scope.value
            ),
            residuals=(
                *admitted_house.residuals,
                *admitted_scope.residuals,
            ),
            coverage=admitted_scope.coverage,
        )
    if (
        scope_item == "三"
        and manifestation.locator == _ACT_46_HOUSE_SOURCE_LOCATOR
    ):
        dependency_sources = _read_act_70_dependency_sources(archive)
        if dependency_sources.value is None:
            return StageResult(
                value=_JPAct46ScopedTemporalAdmission(assessment=temporal),
                residuals=dependency_sources.residuals,
            )
        page_set, evidence = dependency_sources.value
        cited_record = _read_exact_japan_revision_record(
            archive,
            JAPAN_ACT70_CITED_REVISION_ID,
        )
        if cited_record.value is None:
            return StageResult(
                value=_JPAct46ScopedTemporalAdmission(assessment=temporal),
                residuals=(
                    *dependency_sources.residuals,
                    *cited_record.residuals,
                ),
            )
        admitted_dependency = admit_japan_act70_dependency(
            temporal,
            temporal_scope,
            page_set,
            evidence,
            cited_record.value,
        )
        return StageResult(
            value=(
                _JPAct46ScopedTemporalAdmission(
                    assessment=admitted_dependency.value.dependent_assessment,
                    act70=admitted_dependency.value,
                )
                if admitted_dependency.value is not None
                else _JPAct46ScopedTemporalAdmission(assessment=temporal)
            ),
            residuals=(
                *dependency_sources.residuals,
                *cited_record.residuals,
                *admitted_dependency.residuals,
            ),
            coverage=admitted_dependency.coverage,
        )
    candidates = tuple(
        item
        for item in evidence_records
        if _ACT_46_EXTERNAL_SCOPE_ITEM_BY_INSTRUMENT.get(item.instrument_id)
        == scope_item
    )
    if len(candidates) != 1:
        # No candidate is an explicit source gap for the dependency branch;
        # do not manufacture a new residual when this lane is not represented.
        if not candidates:
            return StageResult(
                value=_JPAct46ScopedTemporalAdmission(assessment=temporal)
            )
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(assessment=temporal),
            residuals=(
                Residual(
                    kind="japan_temporal_scope_external_crosswalk_ambiguous",
                    reason=(
                        "Act 46 source evidence does not identify exactly one "
                        "instrument for the selected commencement scope"
                    ),
                    scope=clause.clause_id,
                    source_unit_id=clause.source_unit_id,
                    text=(
                        f"rule={_ACT_46_EXTERNAL_BRANCH_SCOPE_RULE_ID}; "
                        f"scope_item={scope_item!r}; candidates={len(candidates)}"
                    )[:400],
                    blocking=True,
                ),
            ),
        )
    evidence = candidates[0]
    page_set = read_japan_external_source_page_set(
        archive,
        evidence.page_set_receipt_locator,
        expected_subject_id=_ACT_46_SUBJECT_ID,
    )
    if page_set.value is None:
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(assessment=temporal),
            residuals=page_set.residuals,
        )
    admitted = admit_external_evidence_appointed_branch(
        temporal,
        page_set.value,
        evidence,
        branch_id=selected_id,
        expected_subject_id=_ACT_46_SUBJECT_ID,
        expected_instrument_id=evidence.instrument_id,
    )
    if admitted.value is None:
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(assessment=temporal),
            residuals=admitted.residuals,
        )
    rescoped = assess_japan_temporal_scope(admitted.value, clause)
    residuals = (*admitted.residuals, *rescoped.residuals)
    if rescoped.value is None:
        return StageResult(
            value=_JPAct46ScopedTemporalAdmission(assessment=admitted.value),
            residuals=residuals,
        )
    admitted_scope = admit_japan_temporal_scope(
        admitted.value,
        rescoped.value,
    )
    return StageResult(
        value=_JPAct46ScopedTemporalAdmission(assessment=admitted_scope.value),
        residuals=(*residuals, *admitted_scope.residuals),
        coverage=admitted_scope.coverage,
    )


def _admit_act_46_scoped_temporal_branch(
    archive: JapanArchiveReader,
    manifestation: JPHouseManifestation,
    clause: JPAmendmentClause,
    temporal: JPTemporalAssessment,
    temporal_scope: object,
    evidence_records: tuple[JPExternalSourceEvidenceRecord, ...],
) -> StageResult[JPTemporalAssessment]:
    """Keep the established assessment-only seam for lower/replay callers."""

    admitted = _admit_act_46_scoped_temporal_branch_record(
        archive,
        manifestation,
        clause,
        temporal,
        temporal_scope,
        evidence_records,
    )
    if admitted.value is None:
        return StageResult(value=temporal, residuals=admitted.residuals)
    return StageResult(
        value=admitted.value.assessment,
        residuals=admitted.residuals,
        coverage=admitted.coverage,
    )


def _read_revision_and_statute(
    archive: JapanArchiveReader, revision_raw: str
) -> tuple[JPRevisionRecord, IRStatute, JPLawDocument]:
    revision = JPRevisionId.parse(revision_raw)
    history_locator = f"jp://law/{revision.law_id}/history.json"
    history_raw = archive.get(history_locator)
    if history_raw is None:
        raise FileNotFoundError(f"JAPAN_HISTORY_MISSING: {history_locator}")
    history = parse_law_history(history_raw, endpoint=history_locator)
    record = next(
        (item for item in history.revisions if item.revision_id.raw == revision_raw),
        None,
    )
    if record is None:
        raise ValueError(f"JAPAN_REVISION_NOT_IN_HISTORY: {revision_raw}")
    locator = revision_xml_locator(revision)
    raw_xml = archive.get(locator)
    if raw_xml is None:
        raise FileNotFoundError(f"JAPAN_REVISION_XML_MISSING: {locator}")
    document = parse_japanese_law_xml(
        raw_xml,
        law_id=revision.law_id,
        revision_id=revision,
        source_locator=locator,
    )
    statute = lower_japanese_law_document(document).value
    return record, statute, document


def _read_statute_for_revision(
    archive: JapanArchiveReader, revision: JPRevisionId
) -> tuple[IRStatute | None, tuple[str, ...]]:
    locator = revision_xml_locator(revision)
    raw_xml = archive.get(locator)
    if raw_xml is None:
        return None, ("japan_post_checkpoint_missing",)
    document = parse_japanese_law_xml(
        raw_xml,
        law_id=revision.law_id,
        revision_id=revision,
        source_locator=locator,
    )
    lowered = lower_japanese_law_document(document)
    return lowered.value, tuple(item.kind for item in lowered.residuals)


def _next_checkpoint_statute(
    archive: JapanArchiveReader, record: JPRevisionRecord
) -> tuple[str | None, IRStatute | None, tuple[str, ...]]:
    """Select a unique later observed date; same-date order remains unresolved."""

    history_locator = f"jp://law/{record.revision_id.law_id}/history.json"
    raw_history = archive.get(history_locator)
    if raw_history is None:
        return None, None, ("japan_post_history_missing",)
    history = parse_law_history(raw_history, endpoint=history_locator)
    later = tuple(
        item
        for item in history.revisions
        if item.revision_id.effective_date > record.revision_id.effective_date
    )
    if not later:
        return None, None, ("japan_post_checkpoint_not_available",)
    next_date = min(item.revision_id.effective_date for item in later)
    group = tuple(item for item in later if item.revision_id.effective_date == next_date)
    if len(group) != 1:
        return None, None, ("japan_post_same_date_order_unresolved",)
    revision = group[0].revision_id
    statute, residuals = _read_statute_for_revision(archive, revision)
    return revision.raw, statute, residuals


def _open_archive_for_cli(db_path: Path | None) -> _JapanCliArchive:
    if db_path is None:
        db_path, _rule = resolve_japan_farchive_path()
    if not db_path.exists():
        raise FileNotFoundError(f"JAPAN_FARCHIVE_MISSING: {db_path}")
    return open_japan_farchive(db_path, readonly=True)


def source_inspect_japan(
    db_path: Path | None, house_locator: str, old_text: str
) -> dict[str, object]:
    archive = _open_archive_for_cli(db_path)
    try:
        manifestation, parsed = _read_house_manifestation(archive, house_locator)
        candidates = _candidate_clauses(parsed, old_text)
        selection_residuals = (
            ("japan_clause_selection_unresolved",)
            if old_text and len(candidates) != 1
            else ()
        )
        return {
            "locator": house_locator,
            "artifact_id": manifestation.artifact_id,
            "encoding": manifestation.encoding,
            "digest": manifestation.digest,
            "character_count": len(manifestation.decoded_text),
            "byte_map_exact": manifestation.byte_char_map.exact,
            "byte_map_boundary_count": len(manifestation.byte_char_map.boundaries),
            "partition_account": manifestation.partition_account.as_dict(),
            "span_ledger": manifestation.span_ledger.as_dict(),
            "source_units": [unit.as_dict() for unit in manifestation.source_units],
            "residuals": [
                item.kind for item in manifestation.residuals
            ] + list(selection_residuals),
            "clauses": len(parsed.value.clauses),
            "selected": (
                candidates[0].surface_text
                if old_text and len(candidates) == 1
                else ""
            ),
            "selection_candidate_count": len(candidates) if old_text else None,
        }
    finally:
        archive.close()


def parse_amendment_japan(
    db_path: Path | None, house_locator: str, old_text: str
) -> dict[str, object]:
    archive = _open_archive_for_cli(db_path)
    try:
        manifestation, parsed = _read_house_manifestation(archive, house_locator)
        clauses = _candidate_clauses(parsed, old_text)
        selection_residuals = (
            ("japan_clause_selection_unresolved",)
            if old_text and len(clauses) != 1
            else ()
        )
        parser_parity = build_japanese_parser_parity_report(manifestation)
        parser_lifecycle = build_japanese_parser_lifecycle_report(parser_parity)
        family_matrix = build_japan_family_qualification_matrix(
            parsed.value,
            residual_kinds=tuple(item.kind for item in parsed.residuals),
        )
        return {
            "artifact_id": manifestation.artifact_id,
            "clauses": [
                {
                    "clause_id": item.clause_id,
                    "surface_text": item.surface_text,
                    "action": item.action,
                    "family": item.family,
                    "target_work": item.target_work.law_number if item.target_work else "",
                    "target_path": [
                        {
                            "level": ref.level,
                            "label": ref.label,
                            "root": ref.root,
                            "normalization_rule_id": ref.normalization_rule_id,
                        }
                        for ref in item.target_path
                    ],
                    "amending_provision": (
                        item.amending_provision.as_dict()
                        if item.amending_provision is not None
                        else None
                    ),
                    "old_text": item.old_text.text,
                    "new_text": item.new_text.text,
                    "source_span": [item.source_span.char_start, item.source_span.char_end],
                }
                for item in clauses
            ],
            "family_counts": [
                {"family": family, "count": count}
                for family, count in parsed.value.family_counts
            ],
            "family_qualification": family_matrix.as_dict(),
            "family_residual_counts": [
                {"family": family, "count": count}
                for family, count in parsed.value.family_residual_counts
            ],
            "residuals": [item.kind for item in parsed.residuals]
            + list(selection_residuals),
            "parser_lifecycle": parser_lifecycle.as_dict(),
            "selection_candidate_count": len(clauses) if old_text else None,
        }
    finally:
        archive.close()


def parse_supplementary_japan(
    db_path: Path | None, house_locator: str
) -> dict[str, object]:
    archive = _open_archive_for_cli(db_path)
    try:
        raw = archive.get(house_locator)
        if raw is None:
            raise FileNotFoundError(f"JAPAN_HOUSE_TEXT_MISSING: {house_locator}")
        manifestation = parse_house_manifestation(
            raw,
            locator=house_locator,
            artifact_id=house_locator,
        )
        parsed = parse_house_supplementary_effects(manifestation)
        return {
            "artifact_id": manifestation.artifact_id,
            "sentence_count": parsed.value.sentence_count,
            "effects": [
                {
                    "effect_id": effect.effect_id,
                    "kind": effect.kind,
                    "source_text": effect.source_text,
                    "source_span": [
                        effect.source_span.char_start,
                        effect.source_span.char_end,
                    ],
                    "projection_role": effect.projection_role,
                    "replay_authorized": effect.replay_authorized,
                    "savings_rule_id": (
                        effect.savings_rule.rule_id
                        if effect.savings_rule is not None
                        else ""
                    ),
                }
                for effect in parsed.value.effects
            ],
            "residuals": [item.kind for item in parsed.residuals],
        }
    finally:
        archive.close()


def parse_comparison_table_japan(
    db_path: Path | None, house_locator: str
) -> dict[str, object]:
    """Project observation-only House comparison-table candidates."""
    archive = _open_archive_for_cli(db_path)
    try:
        raw = archive.get(house_locator)
        if raw is None:
            raise FileNotFoundError(f"JAPAN_HOUSE_TEXT_MISSING: {house_locator}")
        manifestation = parse_house_manifestation(
            raw,
            locator=house_locator,
            artifact_id=house_locator,
        )
        parsed = parse_japanese_comparison_tables(manifestation)
        coverage = parsed.coverage
        return {
            "artifact_id": manifestation.artifact_id,
            "parse": parsed.value.as_dict(),
            "residuals": [item.kind for item in parsed.residuals],
            "coverage": {
                "unit": coverage.unit,
                "total": coverage.total,
                "owned": coverage.owned,
                "residual": coverage.residual,
                "violation": coverage.violation,
                "totality_claimed": coverage.totality_claimed,
                "is_partition": coverage.is_partition(),
            },
        }
    finally:
        archive.close()


def lower_japan(
    db_path: Path | None,
    house_locator: str,
    revision_raw: str,
    old_text: str,
) -> dict[str, object]:
    archive = _open_archive_for_cli(db_path)
    try:
        manifestation, parsed = _read_house_manifestation(archive, house_locator)
        candidates = _candidate_clauses(parsed, old_text)
        if len(candidates) != 1:
            return {
                "revision_id": revision_raw,
                "operation": None,
                "selection_candidate_count": len(candidates),
                "residuals": [
                    item.kind for item in parsed.residuals
                ] + ["japan_clause_selection_unresolved"],
            }
        clause = _select_clause(parsed, old_text)
        record, statute, _document = _read_revision_and_statute(archive, revision_raw)
        resolution = _resolve_japanese_clause_target(statute, clause)
        external_source_evidence_records = _read_act_46_external_evidence_records(
            archive, record, house_locator
        )
        source_temporal, temporal = _parse_japanese_temporal(manifestation, record)
        temporal_scope = assess_japan_temporal_scope(temporal.value, clause)
        scoped_temporal_residuals: tuple[Residual, ...] = ()
        if temporal_scope.value is not None:
            scoped_temporal = _admit_act_46_scoped_temporal_branch(
                archive,
                manifestation,
                clause,
                temporal.value,
                temporal_scope.value,
                (
                    external_source_evidence_records.value
                    if external_source_evidence_records.value is not None
                    else ()
                ),
            )
            scoped_temporal_residuals = scoped_temporal.residuals
            if scoped_temporal.value is not None:
                temporal = replace(temporal, value=scoped_temporal.value)
                temporal_scope = assess_japan_temporal_scope(temporal.value, clause)
        lowered = lower_japanese_clause(
            manifestation,
            clause,
            resolution.value,
            temporal.value,
            target_statute_id=statute.statute_id,
            amending_statute_id=record.amendment_law_id or record.revision_id.amendment_law_id,
            amending_title=record.amendment_law_title or "",
            source_statute=statute,
        )
        operation = lowered.value.operation
        execution_matrix = build_japan_execution_qualification_matrix(
            parsed.value,
            (
                observe_japan_clause_execution(clause, lowered),
            ),
        )
        return {
            "revision_id": revision_raw,
            "resolution": {
                "status": resolution.value.status,
                "target": str(resolution.value.target_address)
                if resolution.value.target_address
                else "",
                "occurrence_count": resolution.value.occurrence_count,
                "matched_text": resolution.value.matched_text or "",
                "match_rule_id": resolution.value.match_rule_id or "",
            },
            "temporal": {
                "kind": temporal.value.rule.kind,
                "admitted_for_replay": temporal.value.admitted_for_replay,
                "operation_admitted_for_replay": (
                    temporal_admitted_for_operation(temporal.value)
                ),
                "applicable_branch_ids": list(temporal.value.applicable_branch_ids),
                "effective_date": (
                    temporal.value.rule.effective_date.isoformat()
                    if temporal.value.rule.effective_date
                    else ""
                ),
            },
            "temporal_scope": (
                temporal_scope.value.as_dict()
                if temporal_scope.value is not None
                else None
            ),
            "operation": {
                "op_id": operation.op_id,
                "action": str(operation.action),
                "target": str(operation.target),
                "effective": operation.source.effective if operation.source else "",
                "destination": str(operation.destination)
                if operation.destination is not None
                else "",
                "range_migration": (
                    operation.range_migration.as_dict()
                    if operation.range_migration is not None
                    else None
                ),
                "old_text": operation.text_patch.selector.match_text
                if operation.text_patch
                else "",
                "new_text": operation.text_patch.replacement
                if operation.text_patch and operation.text_patch.replacement
                else "",
            }
            if operation
            else None,
            "range_expansion": (
                lowered.value.range_expansion.as_dict()
                if lowered.value.range_expansion is not None
                else None
            ),
            "temporal_event": (
                lowered.value.temporal_event.as_dict()
                if lowered.value.temporal_event is not None
                else None
            ),
            "execution_qualification": execution_matrix.as_dict(),
            "residuals": [
                item.kind
                for item in (
                    *parsed.residuals,
                    *source_temporal.residuals,
                    *resolution.residuals,
                    *temporal.residuals,
                    *temporal_scope.residuals,
                    *scoped_temporal_residuals,
                    *external_source_evidence_records.residuals,
                    *lowered.residuals,
                )
            ],
        }
    finally:
        archive.close()


def dossier_japan(
    db_path: Path | None,
    house_locator: str,
    revision_raw: str,
    old_text: str,
    clause_id: str = "",
    *,
    clause_ids: tuple[str, ...] = (),
    _house_cache: _JPHouseReplayCache | None = None,
) -> dict[str, object]:
    archive = _open_archive_for_cli(db_path)
    try:
        if _house_cache is None:
            manifestation, parsed = _read_house_manifestation(archive, house_locator)
            supplementary = parse_house_supplementary_effects(manifestation)
        else:
            cached = _house_cache.get(archive, house_locator)
            manifestation = cached.manifestation
            parsed = cached.parsed
            supplementary = cached.supplementary
        selected_clauses = (
            _select_clauses_by_ids(parsed, clause_ids)
            if clause_ids
            else tuple(_candidate_clauses(parsed, old_text, clause_id))
        )
        if not clause_ids and len(selected_clauses) != 1:
            execution_matrix = build_japan_execution_qualification_matrix(parsed.value)
            projection: dict[str, object] = {
                "edge_id": f"jp-edge:{revision_raw}",
                "source_locator": house_locator,
                "selection_candidate_count": len(selected_clauses),
                "execution_qualification": execution_matrix.as_dict(),
                "residuals": [
                    item.kind for item in parsed.residuals
                ] + ["japan_clause_selection_unresolved"],
            }
            return projection
        if not selected_clauses:
            raise ValueError("JAPAN_CLAUSE_GROUP_EMPTY")
        clause = selected_clauses[0]
        record, statute, _document = _read_revision_and_statute(archive, revision_raw)
        external_source_evidence = _read_act_46_external_evidence(
            archive, record, house_locator
        )
        external_source_evidence_records = _read_act_46_external_evidence_records(
            archive, record, house_locator
        )
        source_temporal, temporal = _parse_japanese_temporal(manifestation, record)
        temporal_scope = assess_japan_temporal_scope(temporal.value, clause)
        scoped_temporal_residuals: tuple[Residual, ...] = ()
        act70_temporal_admission: JPAct70TemporalAdmission | None = None
        if len(selected_clauses) == 1 and temporal_scope.value is not None:
            scoped_temporal = _admit_act_46_scoped_temporal_branch_record(
                archive,
                manifestation,
                clause,
                temporal.value,
                temporal_scope.value,
                (
                    external_source_evidence_records.value
                    if external_source_evidence_records.value is not None
                    else ()
                ),
            )
            scoped_temporal_residuals = scoped_temporal.residuals
            if scoped_temporal.value is not None:
                act70_temporal_admission = scoped_temporal.value.act70
                temporal = replace(
                    temporal,
                    value=scoped_temporal.value.assessment,
                )
                temporal_scope = assess_japan_temporal_scope(
                    temporal.value,
                    clause,
                )
        # Quote target resolution repeatedly walks the same immutable statute
        # surface for grouped clauses.  This cache is dossier-local evidence
        # plumbing only; it cannot carry identity or replay authority.
        surface_cache: dict[int, str] = {}
        resolutions = tuple(
            _resolve_japanese_clause_target(
                statute, item, surface_cache=surface_cache
            )
            for item in selected_clauses
        )
        lowereds = tuple(
            lower_japanese_clause(
                manifestation,
                item,
                resolution.value,
                temporal.value,
                target_statute_id=statute.statute_id,
                amending_statute_id=(
                    record.amendment_law_id or record.revision_id.amendment_law_id
                ),
                amending_title=record.amendment_law_title or "",
                source_statute=statute,
            )
            for item, resolution in zip(selected_clauses, resolutions, strict=True)
        )
        resolution = resolutions[0]
        lowered = lowereds[0]
        replay = None
        comparison = None
        post_revision_id, post_statute, post_residuals = _next_checkpoint_statute(
            archive, record
        )
        operations = tuple(
            operation
            for item in lowereds
            for operation in (
                (
                    item.value.operation,
                )
                if item.value.operation is not None
                else tuple(
                    member.operation
                    for member in (item.value.operation_group.members if item.value.operation_group is not None else ())
                )
            )
            if operation is not None
        )
        lower_residuals = tuple(
            residual
            for item in lowereds
            for residual in item.residuals
        )
        if len(operations) == 1:
            replay = replay_japanese_operation(
                statute,
                operations[0],
                authorize=False,
                strict=False,
                migration_events=lowered.value.migration_events,
            )
        elif len(operations) > 1:
            group_id = (
                f"jp-group:{record.revision_id.raw}:"
                f"{hashlib.sha256('|'.join(item.clause_id for item in selected_clauses).encode()).hexdigest()[:16]}"
            )
            grouped_operations = tuple(
                replace(operation, sequence=index, group_id=group_id)
                for index, operation in enumerate(operations)
            )
            operation_group = OperationGroup(
                group_id=group_id,
                members=tuple(
                    OperationGroupMember(operation=operation, ordinal=index)
                    for index, operation in enumerate(grouped_operations)
                ),
            )
            replay = replay_japanese_operation_group(
                statute,
                operation_group,
                strict=False,
                migration_events=tuple(
                    event
                    for item in lowereds
                    for event in item.value.migration_events
                ),
            )
        if replay is not None and replay.applied and post_statute is not None:
            if len(selected_clauses) == 1:
                comparison = compare_japanese_checkpoint(
                    replay.after,
                    post_statute,
                    target_path=resolution.value.text_path,
                )
            else:
                comparison = compare_japanese_checkpoint(replay.after, post_statute)
        execution_matrix = build_japan_execution_qualification_matrix(
            parsed.value,
            tuple(
                observe_japan_clause_execution(
                    item,
                    lowered_item,
                    replay
                    if (
                        lowered_item.value.operation is not None
                        or lowered_item.value.operation_group is not None
                    )
                    else None,
                )
                for item, lowered_item in zip(selected_clauses, lowereds, strict=True)
            ),
        )
        parse_residuals = (
            *parsed.residuals,
            *source_temporal.residuals,
            *supplementary.residuals,
        )
        external_evidence_residual_kinds = tuple(
            item.kind
            for item in (
                *external_source_evidence.residuals,
                *external_source_evidence_records.residuals,
            )
        )
        local_parse_residual_kinds = tuple(
            item.kind
            for item in parse_residuals
            if not item.source_unit_id
            or item.source_unit_id in {clause.source_unit_id for clause in selected_clauses}
        )
        dossier = build_quote_dossier(
            edge_id=f"jp-edge:{record.revision_id.raw}",
            manifestation=manifestation,
            clause=clause,
            resolution=resolution.value,
            temporal=temporal.value,
            lowered=lowered.value,
            resolution_residual_kinds=tuple(
                item.kind for result in resolutions for item in result.residuals
            ),
            temporal_residual_kinds=tuple(item.kind for item in temporal.residuals),
            temporal_scope=temporal_scope.value,
            temporal_scope_residual_kinds=tuple(
                item.kind
                for item in (
                    *temporal_scope.residuals,
                    *(
                        scoped_temporal_residuals
                        if temporal_scope.value is None
                        or temporal_scope.value.status != "selected_admitted"
                        else ()
                    ),
                )
            ),
            lower_residual_kinds=tuple(item.kind for item in lower_residuals),
            external_source_evidence=(
                external_source_evidence.value
                if external_source_evidence.value is not None
                else None
            ),
            external_source_evidence_records=(
                external_source_evidence_records.value
                if external_source_evidence_records.value is not None
                else ()
            ),
            external_source_evidence_residual_kinds=external_evidence_residual_kinds,
            supplementary=supplementary.value,
            parse_residual_kinds=tuple(item.kind for item in parse_residuals),
            local_parse_residual_kinds=local_parse_residual_kinds,
            source_search_attempts=(
                JPSourceSearchAttempt(
                    lane="egov_post_checkpoint",
                    query=post_revision_id or "next unique later revision",
                    disposition="candidate_found" if post_statute is not None else "publisher_not_found",
                    locator=(
                        revision_xml_locator(JPRevisionId.parse(post_revision_id))
                        if post_revision_id
                        else ""
                    ),
                    detail=(
                        "next unique observed checkpoint"
                        if post_statute is not None
                        else "; ".join(post_residuals)
                    ),
                ),
            ),
            replay=replay,
            comparison=comparison,
            clause_ids=tuple(item.clause_id for item in selected_clauses),
            act70_temporal_admission=act70_temporal_admission,
        )
        projection = dossier.as_dict()
        projection["post_revision_id"] = post_revision_id or ""
        projection["execution_qualification"] = execution_matrix.as_dict()
        return projection
    finally:
        archive.close()


class _ReplayJSONArrayWriter:
    """Write replay receipts as one JSON array without retaining rows."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._first = True
        self._closed = False
        stream.write("[")

    def write(self, value: object) -> None:
        if self._closed:
            raise ValueError("replay JSON array writer is already closed")
        if not self._first:
            self._stream.write(",")
        self._stream.write(
            json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        )
        self._first = False
        # The full replay is intentionally long-lived.  Flush each typed
        # receipt so an operator can observe monotone progress and a killed
        # scope leaves an honest staged prefix rather than an apparently empty
        # file hidden behind TextIO buffering.
        self._stream.flush()

    def close(self) -> None:
        if self._closed:
            return
        self._stream.write("]")
        self._stream.flush()
        self._closed = True


def _copy_replay_json_array(source_path: Path, destination: TextIO) -> None:
    with source_path.open("r", encoding="utf-8") as source:
        shutil.copyfileobj(source, destination, length=1024 * 1024)


def _write_replay_json_field(
    stream: TextIO,
    key: str,
    value: object,
    *,
    first: bool,
) -> bool:
    if not first:
        stream.write(",")
    stream.write(json.dumps(key, ensure_ascii=False, separators=(",", ":")))
    stream.write(":")
    stream.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    return False


def replay_corpus_japan_file(
    db_path: Path | None,
    manifest_path: Path,
    output_path: Path,
    *,
    max_cases: int | None = None,
    scope_label: str = "explicit_manifest",
    shard: JPReplayShard | None = None,
    cache_house_sources: bool = False,
) -> JPReplayCorpusFileWriteReport:
    """Replay a manifest and atomically stream every receipt to disk.

    The ordinary :func:`replay_corpus_japan` API remains the bounded/testing
    carrier.  This path is the production full-corpus seam: it retains only
    counters and a digest in memory while staging the receipt array on disk,
    so the farchive is a concurrent read-only input and never a second writer.
    """

    if max_cases is not None and max_cases <= 0:
        raise ValueError("max_cases must be positive when supplied")
    try:
        manifest_scan = scan_japan_replay_manifest_file(manifest_path)
    except ValueError as exc:
        raise ValueError(
            f"JAPAN_REPLAY_CORPUS_MANIFEST_READ_FAILED: {manifest_path}"
        ) from exc
    # Establish the archive boundary before the first case, as the in-memory
    # path does.  This is a read-only handle and may coexist with acquisition.
    archive = _open_archive_for_cli(db_path)
    archive.close()

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    house_cache = _JPHouseReplayCache() if cache_house_sources else None
    with tempfile.TemporaryDirectory(
        prefix=".japan-replay-corpus-", dir=str(output_path.parent)
    ) as staging_dir:
        staging_root = Path(staging_dir)
        receipts_path = staging_root / "receipts.json"
        status_counts: Counter[str] = Counter()
        residual_counts: Counter[str] = Counter()
        receipt_digest = hashlib.sha256()
        selected_count = 0
        manifest_ordinal = 0
        owned_case_count = 0
        clean_count = 0
        with receipts_path.open("w", encoding="utf-8") as receipts_stream:
            receipts_writer = _ReplayJSONArrayWriter(receipts_stream)
            try:
                try:
                    for case in iter_japan_replay_manifest_file(
                        manifest_path, validate_tail=False
                    ):
                        owns_case = (
                            shard is None
                            or shard.owns_case(case, manifest_ordinal)
                        )
                        manifest_ordinal += 1
                        owned_case_count += owns_case
                        if not owns_case:
                            continue
                        if max_cases is not None and selected_count >= max_cases:
                            break
                        receipt = _replay_case_receipt(
                            db_path, case, house_cache=house_cache
                        )
                        projected = receipt.as_dict()
                        receipts_writer.write(projected)
                        canonical = (
                            json.dumps(
                                projected,
                                ensure_ascii=False,
                                sort_keys=True,
                                separators=(",", ":"),
                            ).encode("utf-8")
                            + b"\n"
                        )
                        receipt_digest.update(canonical)
                        status_counts[receipt.status] += 1
                        residual_counts.update(receipt.residual_kinds)
                        clean_count += receipt.status == "clean"
                        selected_count += 1
                except ValueError as exc:
                    raise ValueError(
                        f"JAPAN_REPLAY_CORPUS_MANIFEST_READ_FAILED: {manifest_path}"
                    ) from exc
            finally:
                receipts_writer.close()
                if house_cache is not None:
                    house_cache.clear()

        expected_selected_count = owned_case_count
        if max_cases is None and selected_count != expected_selected_count:
            raise ValueError(
                "JAPAN_REPLAY_CORPUS_MANIFEST_CASE_ACCOUNT_MISMATCH: "
                f"scanned={expected_selected_count}; replayed={selected_count}"
            )
        omitted_case_count = (
            manifest_scan.omitted_case_count
            + manifest_scan.case_count
            - selected_count
        )
        scope_limit = max_cases if max_cases is not None else manifest_scan.scope_limit
        report = JPReplayCorpusFileWriteReport(
            output_path=output_path,
            scope_label=scope_label,
            total_case_count=manifest_scan.total_case_count,
            retained_case_count=selected_count,
            omitted_case_count=omitted_case_count,
            scope_limit=scope_limit,
            source_scope_complete=manifest_scan.source_scope_complete,
            status_counts=tuple(sorted(status_counts.items())),
            clean_count=clean_count,
            nonclean_count=selected_count - clean_count,
            residual_counts=tuple(sorted(residual_counts.items())),
            receipt_count=selected_count,
            receipt_sha256=receipt_digest.hexdigest(),
            manifest_residual_sha256=manifest_scan.residual_sha256,
            shard_index=shard.index if shard is not None else None,
            shard_count=shard.count if shard is not None else None,
            shard_partition=shard.partition if shard is not None else None,
        )

        temporary_output = staging_root / "replay.json"
        with temporary_output.open("w", encoding="utf-8") as output:
            output.write("{")
            first = True
            for key, value in report.as_dict().items():
                first = _write_replay_json_field(output, key, value, first=first)
            output.write(',"receipts":')
            _copy_replay_json_array(receipts_path, output)
            output.write("}\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_output, output_path)

    return report


def replay_corpus_japan(
    db_path: Path | None,
    manifest_path: Path,
    *,
    max_cases: int | None = None,
    scope_label: str = "explicit_manifest",
    shard: JPReplayShard | None = None,
) -> JPReplayCorpusReport:
    """Run the production dossier path over an explicit case manifest.

    The farchive is opened once before the sweep to establish a read-only
    storage boundary.  Farchive readers may coexist with the single leased
    acquisition writer; each case then uses :func:`dossier_japan`, which
    retains its own read-only close boundary.  Case-level exceptions are
    converted into a named error receipt so one malformed source cannot make
    the denominator disappear.
    """

    if max_cases is not None and max_cases <= 0:
        raise ValueError("max_cases must be positive when supplied")
    try:
        manifest_scan = scan_japan_replay_manifest_file(manifest_path)
    except ValueError as exc:
        raise ValueError(
            f"JAPAN_REPLAY_CORPUS_MANIFEST_READ_FAILED: {manifest_path}"
        ) from exc
    # This is intentionally before any case work: establish the archive reader
    # boundary for the whole corpus operation, not merely its first case.
    archive = _open_archive_for_cli(db_path)
    archive.close()

    receipts: list[JPReplayCaseReceipt] = []
    selected_count = 0
    manifest_ordinal = 0
    owned_case_count = 0
    case_iterator = iter_japan_replay_manifest_file(
        manifest_path, validate_tail=False
    )
    try:
        for case in case_iterator:
            owns_case = shard is None or shard.owns_case(case, manifest_ordinal)
            manifest_ordinal += 1
            owned_case_count += owns_case
            if not owns_case:
                continue
            if max_cases is not None and selected_count >= max_cases:
                break
            receipts.append(_replay_case_receipt(db_path, case))
            selected_count += 1
    except ValueError as exc:
        raise ValueError(
            f"JAPAN_REPLAY_CORPUS_MANIFEST_READ_FAILED: {manifest_path}"
        ) from exc
    expected_selected_count = owned_case_count
    if max_cases is None and selected_count != expected_selected_count:
        raise ValueError(
            "JAPAN_REPLAY_CORPUS_MANIFEST_CASE_ACCOUNT_MISMATCH: "
            f"scanned={expected_selected_count}; replayed={selected_count}"
        )
    return JPReplayCorpusReport(
        scope_label=scope_label,
        receipts=tuple(receipts),
        total_case_count=manifest_scan.total_case_count,
        omitted_case_count=(
            manifest_scan.omitted_case_count
            + manifest_scan.case_count
            - selected_count
        ),
        scope_limit=(
            max_cases if max_cases is not None else manifest_scan.scope_limit
        ),
        source_scope_complete=manifest_scan.source_scope_complete,
        shard_index=shard.index if shard is not None else None,
        shard_count=shard.count if shard is not None else None,
        shard_partition=shard.partition if shard is not None else None,
    )


def _replay_case_receipt(
    db_path: Path | None,
    case: JPCorpusReplayCase,
    *,
    house_cache: _JPHouseReplayCache | None = None,
) -> JPReplayCaseReceipt:
    """Run one case and retain all production projection residuals."""

    try:
        payload = _dossier_for_replay_case(db_path, case, house_cache=house_cache)
    except FileNotFoundError as exc:
        source_residual = _replay_source_absence_residual(exc)
        if source_residual is not None:
            return JPReplayCaseReceipt(
                case=case,
                status="blocked",
                residual_kinds=(source_residual,),
                detail=(
                    f"source_exception_type={type(exc).__name__}; "
                    f"message={str(exc)[:360]}"
                ),
            )
        return JPReplayCaseReceipt(
            case=case,
            status="error",
            residual_kinds=("japan_replay_corpus_case_error",),
            detail=(
                f"exception_type={type(exc).__name__}; "
                f"message={str(exc)[:360]}"
            ),
        )
    except Exception as exc:  # explicit per-case accounting boundary
        return JPReplayCaseReceipt(
            case=case,
            status="error",
            residual_kinds=("japan_replay_corpus_case_error",),
            detail=(
                f"exception_type={type(exc).__name__}; "
                f"message={str(exc)[:360]}"
            ),
        )


    # Dossier projections own their residual ledger under ``residual_kinds``;
    # keep the legacy ``residuals`` spelling for lower-level test/adaptor
    # payloads, but never silently discard the canonical projection field.
    raw_residuals = payload.get("local_residual_kinds")
    if raw_residuals is None:
        raw_residuals = payload.get("residual_kinds")
    if raw_residuals is None:
        raw_residuals = payload.get("residuals", ())
    residual_shape_invalid = False
    if isinstance(raw_residuals, (list, tuple)):
        residuals = tuple(item for item in raw_residuals if isinstance(item, str))
        residual_shape_invalid = len(residuals) != len(raw_residuals)
    else:
        residuals = ()
        residual_shape_invalid = raw_residuals not in (None, ())
    if residual_shape_invalid:
        residuals += ("japan_replay_corpus_projection_residual_shape",)
    replay_payload = payload.get("replay")
    replay_mapping = (
        cast(Mapping[str, object], replay_payload)
        if isinstance(replay_payload, Mapping)
        else None
    )
    replay_applied = (
        replay_mapping is not None and replay_mapping.get("applied") is True
    )
    source_replay_valid = payload.get("source_replay_valid") is True
    checkpoint_agreement = payload.get("checkpoint_agreement")
    if checkpoint_agreement is not None and type(checkpoint_agreement) is not bool:
        checkpoint_agreement = None
        residuals += ("japan_replay_corpus_projection_checkpoint_shape",)
    if case.expected_post_revision_id:
        observed_post = payload.get("post_revision_id")
        if observed_post != case.expected_post_revision_id:
            residuals += ("japan_replay_corpus_expected_checkpoint_mismatch",)
            return JPReplayCaseReceipt(
                case=case,
                status="checkpoint_mismatch",
                residual_kinds=residuals,
                detail=(
                    f"expected={case.expected_post_revision_id!r}; "
                    f"observed={observed_post!r}"
                ),
                replay_applied=replay_applied,
                source_replay_valid=source_replay_valid,
                checkpoint_agreement=False,
            )
    if checkpoint_agreement is False:
        status: Literal["checkpoint_mismatch", "partial", "blocked"] = (
            "checkpoint_mismatch"
        )
    elif source_replay_valid and replay_applied and not residuals:
        status = "clean"
    elif replay_applied:
        status = "partial"
    else:
        status = "blocked"
    return JPReplayCaseReceipt(
        case=case,
        status=status,
        residual_kinds=residuals,
        detail=str(payload.get("terminal_status", "")),
        replay_applied=replay_applied,
        source_replay_valid=source_replay_valid,
        checkpoint_agreement=checkpoint_agreement,
        )


def _replay_source_absence_residual(
    exc: FileNotFoundError,
) -> Literal[
    "japan_house_source_missing",
    "japan_history_missing",
    "japan_pre_checkpoint_missing",
] | None:
    """Classify only named source-absence failures at the replay boundary.

    Acquisition may legitimately leave a House manifestation, history, or
    pre-amendment checkpoint unavailable.  Those cases remain in the explicit
    denominator as blocked evidence; they must not look like implementation
    crashes.  Unknown ``FileNotFoundError`` values are re-raised so a path or
    packaging bug cannot silently become a legal-source residual.
    """

    message = str(exc)
    if message.startswith("JAPAN_HOUSE_TEXT_MISSING:"):
        return "japan_house_source_missing"
    if message.startswith("JAPAN_HISTORY_MISSING:"):
        return "japan_history_missing"
    if message.startswith("JAPAN_REVISION_XML_MISSING:"):
        return "japan_pre_checkpoint_missing"
    return None


def _dossier_for_replay_case(
    db_path: Path | None,
    case: JPCorpusReplayCase,
    *,
    house_cache: _JPHouseReplayCache | None,
) -> dict[str, object]:
    """Call the production dossier while preserving the test/adaptor seam."""

    if len(case.clause_ids) > 1:
        if house_cache is None:
            return dossier_japan(
                db_path,
                case.house_locator,
                case.revision_id,
                case.old_text,
                clause_ids=case.clause_ids,
            )
        return dossier_japan(
            db_path,
            case.house_locator,
            case.revision_id,
            case.old_text,
            clause_ids=case.clause_ids,
            _house_cache=house_cache,
        )
    if case.clause_id:
        if house_cache is None:
            return dossier_japan(
                db_path,
                case.house_locator,
                case.revision_id,
                case.old_text,
                case.clause_id,
            )
        return dossier_japan(
            db_path,
            case.house_locator,
            case.revision_id,
            case.old_text,
            case.clause_id,
            _house_cache=house_cache,
        )
    if house_cache is None:
        return dossier_japan(
            db_path,
            case.house_locator,
            case.revision_id,
            case.old_text,
        )
    return dossier_japan(
        db_path,
        case.house_locator,
        case.revision_id,
        case.old_text,
        _house_cache=house_cache,
    )


def profile_japan_dossier(
    db_path: Path | None,
    house_locator: str,
    revision_raw: str,
    old_text: str,
    *,
    output_path: Path | None,
    top: int,
) -> dict[str, object]:
    """Profile the production Japan dossier/replay path synchronously.

    The profiled region is exactly :func:`dossier_japan`, which performs the
    read-only source → parse → target resolution → lowering → replay and
    checkpoint comparison path.  CLI serialization and pstats reporting stay
    outside the measured region.  This command intentionally does not open a
    writable archive or alter replay authority; the pstats file is a
    measurement projection only.
    """

    if top < 0:
        raise ValueError("profile top must be non-negative")
    profiler = cProfile.Profile()
    profiler.enable()
    try:
        dossier = dossier_japan(db_path, house_locator, revision_raw, old_text)
    finally:
        profiler.disable()

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        pstats.Stats(profiler).dump_stats(str(output_path))

    if top:
        summary = StringIO()
        pstats.Stats(profiler, stream=summary).strip_dirs().sort_stats(
            "cumulative"
        ).print_stats(top)
        profile_summary = summary.getvalue()
    else:
        profile_summary = ""

    payload: dict[str, object] = dict(dossier)
    payload["profile"] = {
        "output_path": str(output_path) if output_path is not None else "",
        "top": top,
        "summary": profile_summary,
        "replay_authorized": False,
    }
    return payload


def replay_japan(
    db_path: Path | None,
    house_locator: str,
    revision_raw: str,
    old_text: str,
    *,
    authorize: bool,
    strict: bool,
) -> dict[str, object]:
    archive = _open_archive_for_cli(db_path)
    try:
        manifestation, parsed = _read_house_manifestation(archive, house_locator)
        candidates = _candidate_clauses(parsed, old_text)
        if len(candidates) != 1:
            projection: dict[str, object] = {
                "applied": False,
                "selection_candidate_count": len(candidates),
                "residuals": [
                    item.kind for item in parsed.residuals
                ] + ["japan_clause_selection_unresolved"],
            }
            if strict:
                projection["strict_blocked"] = True
            return projection
        clause = _select_clause(parsed, old_text)
        record, statute, _document = _read_revision_and_statute(archive, revision_raw)
        resolution = _resolve_japanese_clause_target(statute, clause)
        external_source_evidence_records = _read_act_46_external_evidence_records(
            archive, record, house_locator
        )
        source_temporal, temporal = _parse_japanese_temporal(manifestation, record)
        temporal_scope = assess_japan_temporal_scope(temporal.value, clause)
        scoped_temporal_residuals: tuple[Residual, ...] = ()
        if temporal_scope.value is not None:
            scoped_temporal = _admit_act_46_scoped_temporal_branch(
                archive,
                manifestation,
                clause,
                temporal.value,
                temporal_scope.value,
                (
                    external_source_evidence_records.value
                    if external_source_evidence_records.value is not None
                    else ()
                ),
            )
            scoped_temporal_residuals = scoped_temporal.residuals
            if scoped_temporal.value is not None:
                temporal = replace(temporal, value=scoped_temporal.value)
                temporal_scope = assess_japan_temporal_scope(temporal.value, clause)
        lowered = lower_japanese_clause(
            manifestation,
            clause,
            resolution.value,
            temporal.value,
            target_statute_id=statute.statute_id,
            amending_statute_id=record.amendment_law_id or record.revision_id.amendment_law_id,
            amending_title=record.amendment_law_title or "",
            source_statute=statute,
        )
        all_residuals = (
            *parsed.residuals,
            *source_temporal.residuals,
            *resolution.residuals,
            *temporal.residuals,
            *temporal_scope.residuals,
            *scoped_temporal_residuals,
            *external_source_evidence_records.residuals,
            *lowered.residuals,
        )
        if lowered.value.operation is None:
            execution_matrix = build_japan_execution_qualification_matrix(
                parsed.value,
                (observe_japan_clause_execution(clause, lowered),),
            )
            return {
                "applied": False,
                "execution_qualification": execution_matrix.as_dict(),
                "residuals": [item.kind for item in all_residuals],
            }
        # Strict mode owns the whole source-to-operation proof chain.  Looking
        # only at lowering residuals would let an unrelated source-unit parse
        # failure, commencement residual, or resolver observation disappear
        # once a candidate operation happened to be constructed.
        if strict and any(item.blocking for item in all_residuals):
            execution_matrix = build_japan_execution_qualification_matrix(
                parsed.value,
                (observe_japan_clause_execution(clause, lowered),),
            )
            return {
                "applied": False,
                "strict_blocked": True,
                "execution_qualification": execution_matrix.as_dict(),
                "residuals": [item.kind for item in all_residuals],
            }
        result = replay_japanese_operation(
            statute,
            lowered.value.operation,
            authorize=authorize,
            strict=strict,
            migration_events=lowered.value.migration_events,
        )
        execution_matrix = build_japan_execution_qualification_matrix(
            parsed.value,
            (observe_japan_clause_execution(clause, lowered, result),),
        )
        return {
            "applied": result.applied,
            "execution_qualification": execution_matrix.as_dict(),
            "op_id": result.operation.op_id,
            "receipt": result.receipt is not None,
            "findings": [str(item) for item in result.findings],
            "observations": [str(item) for item in result.observations],
            "migration_event_ids": [item.event_id for item in result.migration_events],
            "admission": result.admission.as_dict() if result.admission else None,
            "residuals": [item.kind for item in result.residuals],
            "temporal": temporal.value.rule.kind,
            "temporal_operation_admitted_for_replay": (
                temporal_admitted_for_operation(temporal.value)
            ),
            "temporal_applicable_branch_ids": list(
                temporal.value.applicable_branch_ids
            ),
            "operation_effective": (
                lowered.value.operation.source.effective
                if lowered.value.operation.source is not None
                else ""
            ),
            "lowering_residuals": [item.kind for item in all_residuals],
            "range_expansion": (
                lowered.value.range_expansion.as_dict()
                if lowered.value.range_expansion is not None
                else None
            ),
            "temporal_event": (
                lowered.value.temporal_event.as_dict()
                if lowered.value.temporal_event is not None
                else None
            ),
        }
    finally:
        archive.close()


def pit_japan(
    db_path: Path | None,
    law_id: str,
    as_of: date,
    *,
    precedence_witness_path: Path | None = None,
) -> dict[str, object]:
    archive = _open_archive_for_cli(db_path)
    try:
        precedence_witness = _load_precedence_witness(precedence_witness_path)
        timeline = build_observed_timeline(archive, law_id)
        selection = select_observed_checkpoint(
            timeline.value,
            as_of,
            precedence_witness=precedence_witness,
        )
        projection_audit = (
            audit_observed_projection(
                # The checkpoint retains the lowered statute but not the
                # parsed XML document; PIT is therefore explicit about the
                # audit being available only when its source XML is reread.
                parse_japanese_law_xml(
                    archive.get(selection.value.checkpoint.source_locator) or b"",
                    law_id=selection.value.checkpoint.statute.statute_id,
                    revision_id=JPRevisionId.parse(selection.value.checkpoint.revision_id),
                    source_locator=selection.value.checkpoint.source_locator,
                ),
                selection.value.checkpoint.statute,
            )
            if selection.value.checkpoint is not None
            and selection.value.checkpoint.statute is not None
            else None
        )
        return {
            "law_id": law_id,
            "as_of": as_of.isoformat(),
            "timeline": timeline.value.as_dict(),
            "selection": {
                "status": selection.value.status,
                "revision_id": (
                    selection.value.checkpoint.revision_id
                    if selection.value.checkpoint
                    else ""
                ),
                "precedence_witness": (
                    selection.value.precedence_witness.as_dict()
                    if selection.value.precedence_witness is not None
                    else None
                ),
                "coverage_interval": (
                    selection.value.coverage_interval.as_dict()
                    if selection.value.coverage_interval is not None
                    else None
                ),
                "projection_audit": (
                    projection_audit.value.as_dict()
                    if projection_audit is not None
                    else None
                ),
            },
            "residuals": [
                item.kind
                for item in (
                    *timeline.residuals,
                    *selection.residuals,
                    *(projection_audit.residuals if projection_audit is not None else ()),
                )
            ],
        }
    finally:
        archive.close()


def _load_precedence_witness(
    path: Path | None,
) -> JPObservedPrecedenceWitness | None:
    """Load a typed PIT precedence witness from an explicit JSON projection."""

    if path is None:
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"JAPAN_PRECEDENCE_WITNESS_READ_FAILED: {path}"
        ) from exc
    if not isinstance(raw, dict):
        raise ValueError("JAPAN_PRECEDENCE_WITNESS_SHAPE_INVALID")
    return JPObservedPrecedenceWitness.from_mapping(raw)


def _strict_payload(
    payload: dict[str, object], *, strict: bool
) -> dict[str, object]:
    """Attach the Japan strict-profile assessment to one CLI projection."""

    projected = dict(payload)
    if not strict:
        return projected
    residuals = projected.get("residuals")
    residual_kinds = projected.get("residual_kinds")
    blocking = bool(
        (isinstance(residuals, (list, tuple)) and residuals)
        or (isinstance(residual_kinds, (list, tuple)) and residual_kinds)
        or projected.get("complete") is False
    )
    projected["strict_profile"] = "japan.strict.v1"
    projected["strict_blocked"] = blocking
    return projected


def _print_japan_payload(
    payload: dict[str, object], *, strict: bool
) -> None:
    """Print a JSON projection and enforce its optional strict exit gate."""

    projected = _strict_payload(payload, strict=strict)
    print(json.dumps(projected, ensure_ascii=False, indent=2))
    if strict and projected["strict_blocked"] is True:
        raise SystemExit(1)


def _document_summary(document: JPLawDocument) -> dict[str, object]:
    article_count = (
        len(document.main_provision.descendants("article"))
        if document.main_provision is not None
        else 0
    )
    return {
        "law_id": document.law_id,
        "revision_id": document.revision_id.raw,
        "effective_date": document.revision_id.effective_date.isoformat(),
        "law_type": document.law_type,
        "language": document.language,
        "law_num": document.law_num,
        "title": document.title,
        "article_count": article_count,
        "supplement_count": len(document.supplements),
        "observation_count": len(document.observations),
        "source_locator": document.source_locator,
        "source_sha256": document.source_sha256,
    }


def _path_arg(args: Namespace, name: str) -> Path | None:
    value = getattr(args, name, None)
    return Path(value) if value else None


def _optional_int(args: Namespace, name: str) -> int | None:
    value = getattr(args, name, None)
    return int(value) if value is not None else None


def _replay_shard(args: Namespace) -> JPReplayShard | None:
    """Build the optional CLI shard carrier without a dynamic semantic shape."""

    index = _optional_int(args, "shard_index")
    count = _optional_int(args, "shard_count")
    partition = getattr(args, "shard_partition", None)
    if index is None and count is None:
        if partition is not None:
            raise ValueError("--shard-partition requires --shard-index and --shard-count")
        return None
    if index is None or count is None or partition is None:
        raise ValueError(
            "--shard-index, --shard-count and --shard-partition must be supplied together"
        )
    if partition not in {"ordinal", "house_locator"}:
        raise ValueError("--shard-partition must be ordinal or house_locator")
    return JPReplayShard(
        index=index,
        count=count,
        partition=cast(Literal["ordinal", "house_locator"], partition),
    )
