"""Edge-qualified transition census for the Japanese frontend.

The original Japan census classified one e-Gov revision row at a time.  That
is useful for acquisition triage, but it is not a replay edge: replay needs an
admitted predecessor, an effective-date ordering account, source-lane receipts,
and (when available) a post-state checkpoint.  This module builds that edge
account without choosing an order inside a same-date revision group.

This is still a source/PIT census.  No row produced here authorizes replay.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Literal, cast

from lawvm.core.stage_result import Residual
from lawvm.japan.models import (
    JPRevisionRecord,
    JPWorkAlias,
    JPWorkCrosswalk,
    JPWorkIdentity,
    JapanApiPayloadError,
    JapanRevisionIdError,
    content_digest,
    law_history_locator,
    parse_law_history,
    revision_attachment_locator,
    revision_xml_locator,
)
from lawvm.japan.sources import JapanArchiveReader
from lawvm.japan.source_bundle import (
    JPSourceBundle,
    JPSourceCorrectionReceipt,
    JPSourceManifestation,
    JPSourceSearchAttempt,
    JPSourceSearchLedger,
)


SourceLane = Literal[
    "egov_pre_checkpoint",
    "egov_post_checkpoint",
    "egov_amender_history",
    "house_enacted_act",
    "attachments",
]
SourceLaneStatus = Literal[
    "available",
    "missing",
    "indexed_only",
    "not_applicable",
    "ambiguous",
]
HistoryOrderStatus = Literal["newest_first", "single_group", "unresolved"]
CheckpointStatus = Literal["available", "missing"]


@dataclass(frozen=True, slots=True)
class JPSourceLaneReceipt:
    """One source-lane result attached to a qualified edge."""

    lane: SourceLane
    status: SourceLaneStatus
    locator: str = ""
    digest: str = ""
    detail: str = ""

    def __post_init__(self) -> None:
        if self.lane not in {
            "egov_pre_checkpoint",
            "egov_post_checkpoint",
            "egov_amender_history",
            "house_enacted_act",
            "attachments",
        }:
            raise ValueError(f"unknown Japan source lane: {self.lane!r}")
        if self.status not in {
            "available",
            "missing",
            "indexed_only",
            "not_applicable",
            "ambiguous",
        }:
            raise ValueError(f"unknown Japan source lane status: {self.status!r}")
        if not isinstance(self.locator, str):
            raise TypeError("JPSourceLaneReceipt.locator must be a string")
        if not isinstance(self.digest, str):
            raise TypeError("JPSourceLaneReceipt.digest must be a string")
        if not isinstance(self.detail, str):
            raise TypeError("JPSourceLaneReceipt.detail must be a string")

    def as_dict(self) -> dict[str, object]:
        return {
            "lane": self.lane,
            "status": self.status,
            "locator": self.locator,
            "digest": self.digest,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class JPTransitionEdge:
    """One revision row plus its explicitly accounted predecessor candidate."""

    edge_id: str
    target_law_id: str
    target_law_num: str
    target_title: str
    post_revision_id: str
    post_effective_date: str
    pre_revision_id: str | None
    pre_effective_date: str | None
    post_date_group_revision_ids: tuple[str, ...]
    pre_date_group_revision_ids: tuple[str, ...]
    history_order_status: HistoryOrderStatus
    initial_state_kind: str
    amendment_law_id: str | None
    amendment_law_num: str | None
    amendment_law_title: str | None
    amendment_history_available: bool
    pre_checkpoint_status: CheckpointStatus
    post_checkpoint_status: CheckpointStatus
    pre_checkpoint_locator: str
    post_checkpoint_locator: str
    pre_checkpoint_digest: str
    post_checkpoint_digest: str
    house_enacted_text_available: bool
    attachment_zip_available: bool
    attachment_member_count: int
    temporal_status: str
    source_disposition: str
    qualification_disposition: str
    source_lanes: tuple[JPSourceLaneReceipt, ...]
    source_search: JPSourceSearchLedger
    source_bundle: JPSourceBundle
    target_work_identity: JPWorkIdentity | None = None
    amendment_work_crosswalk: JPWorkCrosswalk | None = None
    replay_qualification: str = "not_qualified"

    def __post_init__(self) -> None:
        for field_name in (
            "edge_id",
            "target_law_id",
            "target_law_num",
            "target_title",
            "post_revision_id",
            "post_effective_date",
            "initial_state_kind",
            "source_disposition",
            "qualification_disposition",
            "temporal_status",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPTransitionEdge.{field_name} must be non-empty text")
        if self.pre_revision_id is not None and not self.pre_revision_id.strip():
            raise ValueError("JPTransitionEdge.pre_revision_id cannot be blank")
        if self.pre_effective_date is not None and not self.pre_effective_date.strip():
            raise ValueError("JPTransitionEdge.pre_effective_date cannot be blank")
        if self.history_order_status not in {"newest_first", "single_group", "unresolved"}:
            raise ValueError("JPTransitionEdge.history_order_status is invalid")
        if self.pre_checkpoint_status not in {"available", "missing"}:
            raise ValueError("JPTransitionEdge.pre_checkpoint_status is invalid")
        if self.post_checkpoint_status not in {"available", "missing"}:
            raise ValueError("JPTransitionEdge.post_checkpoint_status is invalid")
        if self.attachment_member_count < 0:
            raise ValueError("JPTransitionEdge.attachment_member_count must be non-negative")
        object.__setattr__(self, "post_date_group_revision_ids", tuple(self.post_date_group_revision_ids))
        object.__setattr__(self, "pre_date_group_revision_ids", tuple(self.pre_date_group_revision_ids))
        object.__setattr__(self, "source_lanes", tuple(self.source_lanes))
        if not all(isinstance(item, JPSourceLaneReceipt) for item in self.source_lanes):
            raise TypeError("JPTransitionEdge.source_lanes must contain source receipts")
        if not isinstance(self.source_search, JPSourceSearchLedger):
            raise TypeError("JPTransitionEdge.source_search must be a search ledger")
        if not isinstance(self.source_bundle, JPSourceBundle):
            raise TypeError("JPTransitionEdge.source_bundle must be a source bundle")
        if self.source_bundle.edge_id != self.edge_id:
            raise ValueError(
                "JPTransitionEdge.source_bundle.edge_id must match edge_id"
            )
        if self.target_work_identity is None:
            object.__setattr__(
                self,
                "target_work_identity",
                JPWorkIdentity(
                    canonical_id=f"jp:egov:{self.target_law_id}",
                    work_kind="unresolved",
                    source_id=self.target_law_id,
                ),
            )
        elif not isinstance(self.target_work_identity, JPWorkIdentity):
            raise TypeError("target_work_identity must be JPWorkIdentity")
        if self.amendment_work_crosswalk is not None and not isinstance(
            self.amendment_work_crosswalk, JPWorkCrosswalk
        ):
            raise TypeError("amendment_work_crosswalk must be JPWorkCrosswalk")
        if self.replay_qualification not in {
            "not_qualified",
            "blocked_same_date_order",
            "blocked_checkpoint",
            "blocked_temporal_proof",
            "candidate_only_source_profile",
        }:
            raise ValueError("JPTransitionEdge.replay_qualification is invalid")

    @property
    def has_adjacent_checkpoint_pair(self) -> bool:
        """Whether this edge has unique-date pre/post e-Gov XML footing."""

        return (
            self.pre_revision_id is not None
            and self.pre_checkpoint_status == "available"
            and self.post_checkpoint_status == "available"
            and len(self.post_date_group_revision_ids) == 1
            and len(self.pre_date_group_revision_ids) == 1
        )

    @property
    def replay_authorized(self) -> bool:
        """Census rows never authorize replay; this is an explicit projection."""

        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "edge_id": self.edge_id,
            "target_law_id": self.target_law_id,
            "target_law_num": self.target_law_num,
            "target_title": self.target_title,
            "post_revision_id": self.post_revision_id,
            "post_effective_date": self.post_effective_date,
            "pre_revision_id": self.pre_revision_id,
            "pre_effective_date": self.pre_effective_date,
            "post_date_group_revision_ids": list(self.post_date_group_revision_ids),
            "pre_date_group_revision_ids": list(self.pre_date_group_revision_ids),
            "history_order_status": self.history_order_status,
            "initial_state_kind": self.initial_state_kind,
            "amendment_law_id": self.amendment_law_id,
            "amendment_law_num": self.amendment_law_num,
            "amendment_law_title": self.amendment_law_title,
            "amendment_history_available": self.amendment_history_available,
            "pre_checkpoint_status": self.pre_checkpoint_status,
            "post_checkpoint_status": self.post_checkpoint_status,
            "pre_checkpoint_locator": self.pre_checkpoint_locator,
            "post_checkpoint_locator": self.post_checkpoint_locator,
            "pre_checkpoint_digest": self.pre_checkpoint_digest,
            "post_checkpoint_digest": self.post_checkpoint_digest,
            "house_enacted_text_available": self.house_enacted_text_available,
            "attachment_zip_available": self.attachment_zip_available,
            "attachment_member_count": self.attachment_member_count,
            "temporal_status": self.temporal_status,
            "source_disposition": self.source_disposition,
            "qualification_disposition": self.qualification_disposition,
            "replay_qualification": self.replay_qualification,
            "replay_authorized": self.replay_authorized,
            "source_lanes": [receipt.as_dict() for receipt in self.source_lanes],
            "source_search": self.source_search.as_dict(),
            "source_bundle": self.source_bundle.as_dict(),
            "target_work_identity": self.target_work_identity.as_dict()
            if self.target_work_identity is not None
            else None,
            "amendment_work_crosswalk": self.amendment_work_crosswalk.as_dict()
            if self.amendment_work_crosswalk is not None
            else None,
        }


@dataclass(frozen=True, slots=True)
class JPEdgeCensusSummary:
    """Total edge account produced by :func:`build_japan_transition_census`."""

    edges: tuple[JPTransitionEdge, ...]
    history_count: int
    revision_row_count: int
    malformed_history_count: int
    malformed_house_record_count: int
    scope_cap: int | None = None
    total_edge_count: int = 0
    omitted_edge_count: int = 0
    residuals: tuple[Residual, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "edges", tuple(self.edges))
        if not all(isinstance(edge, JPTransitionEdge) for edge in self.edges):
            raise TypeError("JPEdgeCensusSummary.edges must contain JPTransitionEdge records")
        for field_name in (
            "history_count",
            "revision_row_count",
            "malformed_history_count",
            "malformed_house_record_count",
            "total_edge_count",
            "omitted_edge_count",
        ):
            value = getattr(self, field_name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"JPEdgeCensusSummary.{field_name} must be non-negative")
        if self.scope_cap is not None and (
            not isinstance(self.scope_cap, int)
            or isinstance(self.scope_cap, bool)
            or self.scope_cap <= 0
        ):
            raise ValueError("JPEdgeCensusSummary.scope_cap must be positive when supplied")
        if self.total_edge_count < len(self.edges):
            raise ValueError("total_edge_count cannot be smaller than retained edges")
        if self.omitted_edge_count != self.total_edge_count - len(self.edges):
            raise ValueError("omitted_edge_count must account for every scoped edge")
        object.__setattr__(self, "residuals", tuple(self.residuals))

    @property
    def qualification_counts(self) -> dict[str, int]:
        return dict(Counter(edge.qualification_disposition for edge in self.edges))

    @property
    def source_disposition_counts(self) -> dict[str, int]:
        return dict(Counter(edge.source_disposition for edge in self.edges))

    @property
    def replay_qualification_counts(self) -> dict[str, int]:
        return dict(Counter(edge.replay_qualification for edge in self.edges))

    def as_dict(self) -> dict[str, object]:
        return {
            "edge_count": len(self.edges),
            "history_count": self.history_count,
            "revision_row_count": self.revision_row_count,
            "malformed_history_count": self.malformed_history_count,
            "malformed_house_record_count": self.malformed_house_record_count,
            "scope_cap": self.scope_cap,
            "total_edge_count": self.total_edge_count,
            "omitted_edge_count": self.omitted_edge_count,
            "scope_cap_receipt": (
                "not_capped"
                if self.omitted_edge_count == 0
                else "retained_prefix_with_omitted_edges"
            ),
            "qualification_counts": self.qualification_counts,
            "source_disposition_counts": self.source_disposition_counts,
            "replay_qualification_counts": self.replay_qualification_counts,
            "residual_count": len(self.residuals),
            "residuals": [
                {
                    "kind": residual.kind,
                    "scope": residual.scope,
                    "reason": residual.reason,
                    "source_unit_id": residual.source_unit_id,
                    "text": residual.text,
                    "blocking": residual.blocking,
                }
                for residual in self.residuals
            ],
            "history_account_status": (
                "complete" if not self.residuals else "residuals_present"
            ),
        }


@dataclass(frozen=True, slots=True)
class JPTransitionCensusStreamSummary:
    """Account returned by the callback-based edge census walker.

    ``stream_japan_transition_census`` emits retained edge rows one at a time
    and deliberately does not retain them in the returned value.  This keeps
    the source census usable for full-corpus manifest construction while
    preserving the same total/omitted-edge accounting as
    :class:`JPEdgeCensusSummary`.
    """

    history_count: int
    revision_row_count: int
    malformed_history_count: int
    malformed_house_record_count: int
    scope_cap: int | None
    emitted_edge_count: int
    total_edge_count: int
    omitted_edge_count: int
    residuals: tuple[Residual, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "history_count",
            "revision_row_count",
            "malformed_history_count",
            "malformed_house_record_count",
            "emitted_edge_count",
            "total_edge_count",
            "omitted_edge_count",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.scope_cap is not None and (
            type(self.scope_cap) is not int or self.scope_cap <= 0
        ):
            raise ValueError("scope_cap must be positive when supplied")
        if self.emitted_edge_count > self.total_edge_count:
            raise ValueError("emitted edge count exceeds total edge count")
        if self.omitted_edge_count != self.total_edge_count - self.emitted_edge_count:
            raise ValueError("omitted edge count does not conserve the stream")
        if self.scope_cap is not None and self.emitted_edge_count > self.scope_cap:
            raise ValueError("stream emitted more edges than its scope cap")
        object.__setattr__(self, "residuals", tuple(self.residuals))
        if not all(isinstance(item, Residual) for item in self.residuals):
            raise TypeError("stream residuals must contain Residual values")

    @property
    def history_account_status(self) -> str:
        return "complete" if not self.residuals else "residuals_present"


@dataclass(frozen=True, slots=True)
class JPQualificationMatrix:
    """Deterministic review slice retaining the full typed edge witnesses.

    This is a projection for human qualification, not a replay authority.  A
    row is the original :class:`JPTransitionEdge`, so source-lane attempts,
    dates, identities and residual dispositions remain inspectable rather than
    being reduced to a ranking score.
    """

    rows: tuple[JPTransitionEdge, ...]
    total_edge_count: int
    omitted_edge_count: int
    limit: int
    strata_counts: tuple[tuple[str, int], ...]
    selection_rule: str = "japan_qualification_round_robin_v1"

    def __post_init__(self) -> None:
        object.__setattr__(self, "rows", tuple(self.rows))
        if not all(isinstance(row, JPTransitionEdge) for row in self.rows):
            raise TypeError("JPQualificationMatrix.rows must contain JPTransitionEdge")
        if self.limit <= 0:
            raise ValueError("JPQualificationMatrix.limit must be positive")
        if len(self.rows) > self.limit:
            raise ValueError("JPQualificationMatrix.rows cannot exceed its limit")
        if len({row.edge_id for row in self.rows}) != len(self.rows):
            raise ValueError("JPQualificationMatrix.rows must have unique edge IDs")
        if self.total_edge_count < len(self.rows):
            raise ValueError("total_edge_count cannot be smaller than retained rows")
        if self.omitted_edge_count != self.total_edge_count - len(self.rows):
            raise ValueError("omitted_edge_count must account for retained rows")
        object.__setattr__(self, "strata_counts", tuple(self.strata_counts))
        if any(
            type(count) is not int or count < 0
            for _key, count in self.strata_counts
        ):
            raise ValueError("JPQualificationMatrix.strata_counts must be non-negative")
        if any(type(key) is not str or not key.strip() for key, _count in self.strata_counts):
            raise ValueError("JPQualificationMatrix.strata_counts keys must be non-empty text")
        if len({key for key, _count in self.strata_counts}) != len(self.strata_counts):
            raise ValueError("JPQualificationMatrix.strata_counts keys must be unique")
        if sum(count for _key, count in self.strata_counts) != len(self.rows):
            raise ValueError("JPQualificationMatrix.strata_counts must account for every row")

    @property
    def replay_authorized(self) -> bool:
        """Qualification review never authorizes an operation."""

        return False

    def as_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "schema_version": "lawvm.japan.qualification_matrix.v1",
            "selection_rule": self.selection_rule,
            "limit": self.limit,
            "row_count": len(self.rows),
            "total_edge_count": self.total_edge_count,
            "omitted_edge_count": self.omitted_edge_count,
            "strata_counts": {key: count for key, count in self.strata_counts},
            "rows": [row.as_dict() for row in self.rows],
            "replay_authorized": self.replay_authorized,
        }
        payload["projection_hash"] = _projection_hash(payload)
        return payload


@dataclass(frozen=True, slots=True)
class JPQualificationMatrixExport:
    """Receipt for a deterministic, non-authorizing matrix projection file."""

    output_path: str
    schema_version: str
    projection_hash: str
    content_digest: str
    byte_count: int
    row_count: int
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for field_name in (
            "output_path",
            "schema_version",
            "projection_hash",
            "content_digest",
        ):
            value = getattr(self, field_name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPQualificationMatrixExport.{field_name} must be non-empty text")
        if type(self.byte_count) is not int or self.byte_count < 0:
            raise ValueError("JPQualificationMatrixExport.byte_count must be non-negative")
        if type(self.row_count) is not int or self.row_count < 0:
            raise ValueError("JPQualificationMatrixExport.row_count must be non-negative")
        if self.schema_version != "lawvm.japan.qualification_matrix.v1":
            raise ValueError("JPQualificationMatrixExport.schema_version is unsupported")
        if not self.projection_hash.startswith("sha256:"):
            raise ValueError("JPQualificationMatrixExport.projection_hash must be sha256-prefixed")
        if self.replay_authorized:
            raise ValueError("qualification matrix exports are projections, not replay authority")

    def as_dict(self) -> dict[str, object]:
        return {
            "output_path": self.output_path,
            "schema_version": self.schema_version,
            "projection_hash": self.projection_hash,
            "content_digest": self.content_digest,
            "byte_count": self.byte_count,
            "row_count": self.row_count,
            "replay_authorized": self.replay_authorized,
        }


def write_japan_qualification_matrix(
    matrix: JPQualificationMatrix, output_path: Path
) -> JPQualificationMatrixExport:
    """Write one canonical matrix projection and return its source-plane receipt.

    The file is a deterministic UTF-8 JSON projection with a trailing newline.
    Its content digest is a receipt for the bytes written; neither digest nor
    the matrix projection grants replay authority.
    """

    if not isinstance(matrix, JPQualificationMatrix):
        raise TypeError("write_japan_qualification_matrix requires JPQualificationMatrix")
    payload = matrix.as_dict()
    encoded = _canonical_projection_bytes(payload) + b"\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(encoded)
    return JPQualificationMatrixExport(
        output_path=str(output_path),
        schema_version=str(payload["schema_version"]),
        projection_hash=str(payload["projection_hash"]),
        content_digest=content_digest(encoded),
        byte_count=len(encoded),
        row_count=len(matrix.rows),
    )


def build_japan_qualification_matrix(
    summary: JPEdgeCensusSummary, *, limit: int = 200
) -> JPQualificationMatrix:
    """Select a deterministic, stratum-balanced review matrix.

    Round-robin selection prevents a large lexical run of one easy outcome
    from consuming the review budget.  The stratum key is evidence metadata,
    never a legal precedence rule; every retained row still carries its full
    typed source-search ledger.
    """

    if limit <= 0:
        raise ValueError("qualification matrix limit must be positive")
    grouped: dict[str, list[JPTransitionEdge]] = defaultdict(list)
    for edge in sorted(summary.edges, key=lambda item: item.edge_id):
        key = _qualification_stratum(edge)
        grouped[key].append(edge)
    keys = sorted(grouped)
    retained: list[JPTransitionEdge] = []
    index = 0
    while len(retained) < min(limit, summary.total_edge_count) and keys:
        progressed = False
        for key in keys:
            bucket = grouped[key]
            if index < len(bucket) and len(retained) < limit:
                retained.append(bucket[index])
                progressed = True
        if not progressed:
            break
        index += 1
    strata_counts = tuple(
        (key, sum(1 for edge in retained if _qualification_stratum(edge) == key))
        for key in keys
        if any(_qualification_stratum(edge) == key for edge in retained)
    )
    return JPQualificationMatrix(
        rows=tuple(retained),
        total_edge_count=summary.total_edge_count,
        omitted_edge_count=summary.total_edge_count - len(retained),
        limit=limit,
        strata_counts=strata_counts,
    )


def _projection_hash(payload: Mapping[str, object]) -> str:
    """Return a stable digest for a committed, non-authorizing matrix view."""

    return "sha256:" + hashlib.sha256(_canonical_projection_bytes(payload)).hexdigest()


def _canonical_projection_bytes(payload: Mapping[str, object]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _qualification_stratum(edge: JPTransitionEdge) -> str:
    return "|".join(
        (
            edge.qualification_disposition,
            edge.source_disposition,
            edge.temporal_status,
            edge.initial_state_kind,
        )
    )


@dataclass(frozen=True, slots=True)
class _HouseSourceRecord:
    law_number: str
    record_locator: str
    text_locator: str | None
    text_digest: str


def build_japan_transition_census(
    archive: JapanArchiveReader, *, max_edges: int | None = None
) -> JPEdgeCensusSummary:
    """Build one conserved edge row for every archived history revision row.

    e-Gov history payloads are documented newest-first.  The implementation
    uses that order only to relate distinct effective-date groups.  It refuses
    to select a member inside a same-date group and emits an unresolved
    qualification instead.
    """

    edges: list[JPTransitionEdge] = []
    stream = stream_japan_transition_census(
        archive,
        max_edges=max_edges,
        emit_edge=edges.append,
    )
    return JPEdgeCensusSummary(
        edges=tuple(edges),
        history_count=stream.history_count,
        revision_row_count=stream.revision_row_count,
        malformed_history_count=stream.malformed_history_count,
        malformed_house_record_count=stream.malformed_house_record_count,
        scope_cap=max_edges,
        total_edge_count=stream.total_edge_count,
        omitted_edge_count=stream.omitted_edge_count,
        residuals=stream.residuals,
    )


def stream_japan_transition_census(
    archive: JapanArchiveReader,
    *,
    emit_edge: Callable[[JPTransitionEdge], None],
    max_edges: int | None = None,
) -> JPTransitionCensusStreamSummary:
    """Walk the edge census and emit the retained prefix one row at a time.

    The source locator indexes and typed House records remain bounded setup
    state, but the potentially large ``JPTransitionEdge`` collection never
    accumulates.  A scope cap limits emitted rows while the returned account
    still counts every edge in the census, matching
    :func:`build_japan_transition_census`.
    """

    if max_edges is not None and max_edges <= 0:
        raise ValueError("max_edges must be positive when supplied")
    if not callable(emit_edge):
        raise TypeError("emit_edge must be callable")
    history_locator_values = tuple(sorted(archive.locators("jp://law/%/history.json")))
    history_locators = set(history_locator_values)
    checkpoint_locators = set(archive.locators("jp://law/%/revision/%.xml"))
    attachment_zip_locators = set(
        archive.locators("jp://law/%/revision/%/attachments.zip")
    )
    attachment_member_counts = _attachment_member_counts(
        archive.locators("jp://law/%/revision/%/attachment/%")
    )
    house_records, malformed_house_records = _house_source_records(archive)
    malformed_histories = 0
    revision_row_count = 0
    residuals: list[Residual] = []
    emitted_edge_count = 0
    total_edge_count = 0
    for history_locator_value in history_locator_values:
        raw_history = archive.get(history_locator_value)
        if raw_history is None:
            malformed_histories += 1
            residuals.append(
                Residual(
                    kind="japan_edge_history_source_missing",
                    reason=(
                        "history locator was listed in the archive index but its "
                        "immutable bytes were not readable"
                    ),
                    scope=history_locator_value,
                    source_unit_id=history_locator_value,
                    blocking=True,
                )
            )
            continue
        try:
            history = parse_law_history(raw_history, endpoint=history_locator_value)
        except (JapanApiPayloadError, JapanRevisionIdError) as exc:
            malformed_histories += 1
            residuals.append(
                Residual(
                    kind="japan_edge_history_parse_unresolved",
                    reason=str(exc),
                    scope=history_locator_value,
                    source_unit_id=history_locator_value,
                    text=(
                        exc.payload_excerpt
                        if isinstance(exc, JapanApiPayloadError)
                        else str(exc)
                    )[:400],
                    blocking=True,
                )
            )
            continue
        grouped, history_order_status = _group_history(history.revisions)
        revision_row_count += len(history.revisions)
        for group_index, (_post_date, post_group) in enumerate(grouped):
            pre_group: tuple[JPRevisionRecord, ...] = ()
            if group_index + 1 < len(grouped):
                pre_group = grouped[group_index + 1][1]
            for post in post_group:
                total_edge_count += 1
                if max_edges is not None and emitted_edge_count >= max_edges:
                    continue
                edge = _edge_for_revision(
                    archive,
                    history_law_num=history.law.law_num,
                    history_promulgation_date=history.law.promulgation_date,
                    history_locators=history_locators,
                    checkpoint_locators=checkpoint_locators,
                    attachment_zip_locators=attachment_zip_locators,
                    attachment_member_counts=attachment_member_counts,
                    house_records=house_records,
                    post=post,
                    post_group=post_group,
                    pre_group=pre_group,
                    history_order_status=history_order_status,
                )
                emit_edge(edge)
                emitted_edge_count += 1
    return JPTransitionCensusStreamSummary(
        history_count=len(history_locator_values),
        revision_row_count=revision_row_count,
        malformed_history_count=malformed_histories,
        malformed_house_record_count=malformed_house_records,
        scope_cap=max_edges,
        emitted_edge_count=emitted_edge_count,
        total_edge_count=total_edge_count,
        omitted_edge_count=total_edge_count - emitted_edge_count,
        residuals=tuple(residuals),
    )


def _group_history(
    revisions: Sequence[JPRevisionRecord],
) -> tuple[tuple[tuple[str, tuple[JPRevisionRecord, ...]], ...], HistoryOrderStatus]:
    grouped: dict[str, list[JPRevisionRecord]] = defaultdict(list)
    order: list[str] = []
    for revision in revisions:
        date_key = revision.revision_id.effective_date.isoformat()
        if date_key not in grouped:
            order.append(date_key)
        grouped[date_key].append(revision)
    result = tuple((key, tuple(grouped[key])) for key in order)
    if len(result) <= 1:
        return result, "single_group"
    if all(result[index][0] > result[index + 1][0] for index in range(len(result) - 1)):
        return result, "newest_first"
    return result, "unresolved"


def _edge_for_revision(
    archive: JapanArchiveReader,
    *,
    history_law_num: str,
    history_promulgation_date: str | None,
    history_locators: set[str],
    checkpoint_locators: set[str],
    attachment_zip_locators: set[str],
    attachment_member_counts: Mapping[str, int],
    house_records: Mapping[str, tuple[_HouseSourceRecord, ...]],
    post: JPRevisionRecord,
    post_group: tuple[JPRevisionRecord, ...],
    pre_group: tuple[JPRevisionRecord, ...],
    history_order_status: HistoryOrderStatus,
) -> JPTransitionEdge:
    post_id = post.revision_id
    pre = pre_group[0] if len(pre_group) == 1 else None
    pre_id = pre.revision_id if pre is not None else None
    post_locator = revision_xml_locator(post_id)
    pre_locator = revision_xml_locator(pre_id) if pre_id is not None else ""
    post_raw = archive.get(post_locator) if post_locator in checkpoint_locators else None
    pre_raw = archive.get(pre_locator) if pre_id is not None and pre_locator in checkpoint_locators else None

    amending_id = post.amendment_law_id
    amending_history_available = bool(
        amending_id
        and amending_id != "000000000000000"
        and law_history_locator(amending_id) in history_locators
    )
    house_key = _normalize_law_number(post.amendment_law_num or history_law_num)
    house_candidates = house_records.get(house_key, ())
    house_status, house_locator, house_digest, house_detail = _house_status(house_candidates)
    attachment_zip = revision_attachment_locator(post_id)
    attachment_members_prefix = attachment_zip.removesuffix("/attachments.zip") + "/attachment/"
    attachment_member_count = attachment_member_counts.get(attachment_members_prefix, 0)
    temporal_status = _temporal_status(post)
    initial_state_kind = _initial_state_kind(post, history_promulgation_date, pre_group)
    qualification, source_disposition = _qualification(
        history_order_status=history_order_status,
        post_group=post_group,
        pre_group=pre_group,
        pre=pre,
        post_checkpoint_available=post_raw is not None,
        pre_checkpoint_available=pre_raw is not None,
        house_status=house_status,
        temporal_status=temporal_status,
        initial_state_kind=initial_state_kind,
    )
    replay_qualification = _replay_qualification(
        qualification=qualification,
        pre_checkpoint_available=pre_raw is not None,
        post_checkpoint_available=post_raw is not None,
        temporal_status=temporal_status,
        source_disposition=source_disposition,
    )
    source_lanes = (
        JPSourceLaneReceipt(
            lane="egov_pre_checkpoint",
            status="available" if pre_raw is not None else "missing",
            locator=pre_locator,
            digest=content_digest(pre_raw) if pre_raw is not None else "",
        ),
        JPSourceLaneReceipt(
            lane="egov_post_checkpoint",
            status="available" if post_raw is not None else "missing",
            locator=post_locator,
            digest=content_digest(post_raw) if post_raw is not None else "",
        ),
        JPSourceLaneReceipt(
            lane="egov_amender_history",
            status="available"
            if amending_history_available
            else "missing"
            if amending_id and amending_id != "000000000000000"
            else "not_applicable",
            locator=law_history_locator(amending_id) if amending_id else "",
        ),
        JPSourceLaneReceipt(
            lane="house_enacted_act",
            status=house_status,
            locator=house_locator,
            digest=house_digest,
            detail=house_detail,
        ),
        JPSourceLaneReceipt(
            lane="attachments",
            status="available" if attachment_zip in attachment_zip_locators else "missing",
            locator=attachment_zip,
            detail=f"members={attachment_member_count}",
        ),
    )
    source_search = _source_search_ledger(
        post=post,
        pre=pre,
        pre_raw=pre_raw,
        post_raw=post_raw,
        amending_id=amending_id,
        amending_history_available=amending_history_available,
        house_status=house_status,
        house_detail=house_detail,
        attachment_zip=attachment_zip,
        attachment_zip_available=attachment_zip in attachment_zip_locators,
        source_disposition=source_disposition,
    )
    edge_id = (
        f"jp-edge:{post_id.law_id}:"
        f"{pre_id.raw if pre_id is not None else 'initial'}->{post_id.raw}"
    )
    source_bundle = _source_bundle_for_edge(
        archive,
        edge_id=edge_id,
        post=post,
        pre=pre,
        pre_raw=pre_raw,
        post_raw=post_raw,
        amending_id=amending_id,
        amending_history_available=amending_history_available,
        house_candidates=house_candidates,
        attachment_zip=attachment_zip,
        attachment_zip_available=attachment_zip in attachment_zip_locators,
        attachment_member_count=attachment_member_count,
        source_search=source_search,
    )
    target_identity = JPWorkIdentity(
        canonical_id=f"jp:egov:{post_id.law_id}",
        work_kind=post.law_type,
        source_id=post_id.law_id,
    )
    amendment_crosswalk = _amendment_crosswalk(
        post=post,
        amending_history_available=amending_history_available,
        house_candidates=house_candidates,
    )
    return JPTransitionEdge(
        edge_id=edge_id,
        target_law_id=post_id.law_id,
        target_law_num=history_law_num,
        target_title=post.title,
        post_revision_id=post_id.raw,
        post_effective_date=post_id.effective_date.isoformat(),
        pre_revision_id=pre_id.raw if pre_id is not None else None,
        pre_effective_date=pre_id.effective_date.isoformat() if pre_id is not None else None,
        post_date_group_revision_ids=tuple(item.revision_id.raw for item in post_group),
        pre_date_group_revision_ids=tuple(item.revision_id.raw for item in pre_group),
        history_order_status=history_order_status,
        initial_state_kind=initial_state_kind,
        amendment_law_id=amending_id,
        amendment_law_num=post.amendment_law_num,
        amendment_law_title=post.amendment_law_title,
        amendment_history_available=amending_history_available,
        pre_checkpoint_status="available" if pre_raw is not None else "missing",
        post_checkpoint_status="available" if post_raw is not None else "missing",
        pre_checkpoint_locator=pre_locator,
        post_checkpoint_locator=post_locator,
        pre_checkpoint_digest=content_digest(pre_raw) if pre_raw is not None else "",
        post_checkpoint_digest=content_digest(post_raw) if post_raw is not None else "",
        house_enacted_text_available=house_status == "available",
        attachment_zip_available=attachment_zip in attachment_zip_locators,
        attachment_member_count=attachment_member_count,
        temporal_status=temporal_status,
        source_disposition=source_disposition,
        qualification_disposition=qualification,
        source_lanes=source_lanes,
        source_search=source_search,
        source_bundle=source_bundle,
        target_work_identity=target_identity,
        amendment_work_crosswalk=amendment_crosswalk,
        replay_qualification=replay_qualification,
    )


def _amendment_crosswalk(
    *,
    post: JPRevisionRecord,
    amending_history_available: bool,
    house_candidates: tuple[_HouseSourceRecord, ...],
) -> JPWorkCrosswalk | None:
    """Build a non-merging amender crosswalk from observed provider aliases."""
    amending_id = post.amendment_law_id
    if not amending_id or amending_id == "000000000000000":
        return None
    canonical = JPWorkIdentity(
        canonical_id=f"jp:egov:{amending_id}",
        work_kind="amending_act",
        source_id=amending_id,
    )
    aliases: list[JPWorkAlias] = [
        JPWorkAlias(
            provider="egov.law_id",
            value=amending_id,
            locator=law_history_locator(amending_id),
            relation="canonical_source_id",
        )
    ]
    if post.amendment_law_num:
        aliases.append(
            JPWorkAlias(
                provider="egov.law_num",
                value=post.amendment_law_num,
                locator=law_history_locator(amending_id),
            )
        )
    for candidate in house_candidates:
        aliases.append(
            JPWorkAlias(
                provider="house.law_num",
                value=candidate.law_number,
                locator=candidate.record_locator,
            )
        )
        if candidate.text_locator:
            aliases.append(
                JPWorkAlias(
                    provider="house.text",
                    value=candidate.text_locator,
                    locator=candidate.text_locator,
                    relation="manifestation",
                )
            )
    findings: list[str] = []
    status = "consistent"
    if not amending_history_available:
        status = "incomplete"
        findings.append("japan_amender_history_not_acquired")
    if not house_candidates:
        status = "incomplete"
        findings.append("japan_amender_house_crosswalk_not_found")
    if len({candidate.law_number for candidate in house_candidates}) > 1:
        status = "conflict"
        findings.append("japan_amender_house_alias_conflict")
    return JPWorkCrosswalk(
        canonical=canonical,
        aliases=tuple(aliases),
        status=status,
        findings=tuple(findings),
    )


def _source_bundle_for_edge(
    archive: JapanArchiveReader,
    *,
    edge_id: str,
    post: JPRevisionRecord,
    pre: JPRevisionRecord | None,
    pre_raw: bytes | None,
    post_raw: bytes | None,
    amending_id: str | None,
    amending_history_available: bool,
    house_candidates: tuple[_HouseSourceRecord, ...],
    attachment_zip: str,
    attachment_zip_available: bool,
    attachment_member_count: int,
    source_search: JPSourceSearchLedger,
) -> JPSourceBundle:
    """Attach concrete source manifestations to one census edge.

    The edge census previously carried only lane booleans and digests.  That
    was enough for triage but not enough to hand a reviewer the exact source
    account.  This helper deliberately emits observation-only manifestations:
    a checkpoint, House text, amender history, or attachment ZIP is evidence
    and never an admitted replay source.  Missing bytes are left out while
    the search ledger retains the corresponding missing/unqueried receipt.
    """

    manifestations: list[JPSourceManifestation] = []

    def add(
        *,
        role: str,
        lane: str,
        locator: str,
        raw: bytes | None = None,
        digest: str = "",
        artifact_id: str,
        reason: str,
        source_unit_ids: tuple[str, ...] = (),
    ) -> None:
        resolved_digest = digest or (content_digest(raw) if raw is not None else "")
        if not resolved_digest:
            # The source bundle is a concrete-manifestation account.  Do not
            # invent a digest for an indexed-only or missing artifact; its
            # typed search receipt remains the owner of that absence.
            return
        manifestations.append(
            JPSourceManifestation(
                role=role,
                lane=lane,
                locator=locator,
                digest=resolved_digest,
                artifact_id=artifact_id,
                source_unit_ids=source_unit_ids,
                admitted=False,
                rejection_reason=reason,
            )
        )

    if pre is not None and pre_raw is not None:
        add(
            role="egov_pre_checkpoint",
            lane="egov_revision_xml",
            locator=revision_xml_locator(pre.revision_id),
            raw=pre_raw,
            artifact_id=f"jp:egov:revision:{pre.revision_id.raw}",
            reason="observed checkpoint; source-replay admission is separate",
        )
    if post_raw is not None:
        add(
            role="egov_post_checkpoint",
            lane="egov_revision_xml",
            locator=revision_xml_locator(post.revision_id),
            raw=post_raw,
            artifact_id=f"jp:egov:revision:{post.revision_id.raw}",
            reason="observed checkpoint; source-replay admission is separate",
        )

    if amending_id and amending_history_available:
        history_locator = law_history_locator(amending_id)
        history_raw = archive.get(history_locator)
        if history_raw is not None:
            add(
                role="egov_amender_history",
                lane="egov_revision_history",
                locator=history_locator,
                raw=history_raw,
                artifact_id=f"jp:egov:history:{amending_id}",
                reason="provider history; enacted source manifestation is separate",
            )

    # Keep every distinct House candidate.  Choosing one here would turn a
    # crosswalk ambiguity into an accidental source-policy decision.
    for candidate in house_candidates:
        record_raw = archive.get(candidate.record_locator)
        add(
            role="house_enacted_act_record",
            lane="house",
            locator=candidate.record_locator,
            raw=record_raw,
            artifact_id=f"jp:house:record:{candidate.record_locator}",
            reason="House index record; text manifestation must be qualified",
        )
        if candidate.text_locator is not None:
            text_raw = archive.get(candidate.text_locator)
            add(
                role="house_enacted_act_text",
                lane="house",
                locator=candidate.text_locator,
                raw=text_raw,
                digest=candidate.text_digest,
                artifact_id=f"jp:house:text:{candidate.text_locator}",
                reason="enacted text candidate; source-policy admission is separate",
            )

    if attachment_zip_available:
        attachment_raw = archive.get(attachment_zip)
        add(
            role="egov_attachment_zip",
            lane="egov_attachment",
            locator=attachment_zip,
            raw=attachment_raw,
            artifact_id=f"jp:egov:attachment:{post.revision_id.raw}",
            reason="publisher delivery container; member interpretation is separate",
        )

    return JPSourceBundle(
        edge_id=edge_id,
        manifestations=tuple(manifestations),
        search=source_search,
        correction_count=0,
        attachment_count=attachment_member_count,
        correction_receipts=(
            JPSourceCorrectionReceipt(
                lane="gazette_correction",
                query=post.amendment_law_num or post.revision_id.raw,
                disposition="not_queried",
                detail=(
                    "official Gazette correction/正誤 lane is separate from "
                    "e-Gov, House and attachment observations"
                ),
            ),
        ),
    )


def _attachment_member_counts(locators: Sequence[str]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for locator in locators:
        marker = "/attachment/"
        if marker not in locator:
            continue
        prefix = locator.split(marker, 1)[0] + marker
        counts[prefix] += 1
    return dict(counts)


def _source_search_ledger(
    *,
    post: JPRevisionRecord,
    pre: JPRevisionRecord | None,
    pre_raw: bytes | None,
    post_raw: bytes | None,
    amending_id: str | None,
    amending_history_available: bool,
    house_status: SourceLaneStatus,
    house_detail: str,
    attachment_zip: str,
    attachment_zip_available: bool,
    source_disposition: str,
) -> JPSourceSearchLedger:
    attempts = [
        _search_attempt(
            lane="egov_post_checkpoint",
            query=post.revision_id.raw,
            status="available" if post_raw is not None else "missing",
            detail="immutable revision XML checkpoint",
        ),
        _search_attempt(
            lane="egov_pre_checkpoint",
            query=pre.revision_id.raw if pre is not None else "no predecessor group",
            status=(
                "available"
                if pre_raw is not None
                else "missing"
                if pre is not None
                else "not_applicable"
            ),
            detail="adjacent predecessor checkpoint",
        ),
        _search_attempt(
            lane="egov_amender_history",
            query=amending_id or "no amending-law identity",
            status=(
                "available"
                if amending_history_available
                else "missing"
                if amending_id and amending_id != "000000000000000"
                else "not_applicable"
            ),
            detail="amending work history locator",
        ),
        _search_attempt(
            lane="house_enacted_act",
            query=post.amendment_law_num or "missing amendment law number",
            status=house_status,
            detail=house_detail,
        ),
        _search_attempt(
            lane="attachments",
            query=attachment_zip,
            status="available" if attachment_zip_available else "missing",
            detail="revision attachment ZIP locator",
        ),
        _unqueried_attempt(
            lane="gazette",
            query=post.amendment_law_num or "amending law number unresolved",
            detail="targeted Gazette acquisition is a later source profile",
        ),
        _unqueried_attempt(
            lane="ndl",
            query=post.amendment_law_num or "amending law number unresolved",
            detail="NDL resolver acquisition is a later source profile",
        ),
        _unqueried_attempt(
            lane="archives",
            query=post.amendment_law_num or "amending law number unresolved",
            detail="National Archives acquisition is a later source profile",
        ),
        _unqueried_attempt(
            lane="issuing_authority",
            query=post.amendment_law_num or "amending law number unresolved",
            detail="issuing-authority source lane is not yet applicable/queried",
        ),
    ]
    return JPSourceSearchLedger(
        attempts=tuple(attempts),
        terminal_disposition=f"preview_source_profile:{source_disposition}",
        source_profile="egov_house_attachment_preview",
        declared_lanes=(
            "egov_post_checkpoint",
            "egov_pre_checkpoint",
            "egov_amender_history",
            "house_enacted_act",
            "attachments",
            "gazette",
            "ndl",
            "archives",
            "issuing_authority",
        ),
    )


def _search_attempt(
    *, lane: str, query: str, status: SourceLaneStatus, detail: str
) -> JPSourceSearchAttempt:
    disposition = {
        "available": "candidate_found",
        "indexed_only": "candidate_found",
        # An absent immutable locator is an acquisition-coverage fact, not a
        # proof that the publisher has no source.  The acquisition failure
        # ledger owns validated 404/not-found evidence; the edge census must
        # keep an unqueried lane visibly pending.
        "missing": "not_queried",
        "not_applicable": "not_applicable",
        "ambiguous": "rejected",
    }[status]
    return JPSourceSearchAttempt(
        lane=lane,
        query=query,
        disposition=cast(
            Literal[
                "not_queried",
                "not_applicable",
                "publisher_not_found",
                "transport_failed",
                "malformed_response",
                "candidate_found",
                "admitted",
                "rejected",
            ],
            disposition,
        ),
        detail=detail,
    )


def _unqueried_attempt(
    *, lane: str, query: str, detail: str
) -> JPSourceSearchAttempt:
    return JPSourceSearchAttempt(
        lane=lane,
        query=query,
        disposition="not_queried",
        detail=detail,
    )


def _house_source_records(
    archive: JapanArchiveReader,
) -> tuple[dict[str, tuple[_HouseSourceRecord, ...]], int]:
    grouped: dict[str, list[_HouseSourceRecord]] = defaultdict(list)
    malformed = 0
    for record_locator in sorted(archive.locators("jp://source/house/act/%/record.json")):
        raw = archive.get(record_locator)
        if raw is None:
            malformed += 1
            continue
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            malformed += 1
            continue
        if not isinstance(payload, Mapping):
            malformed += 1
            continue
        law_number = payload.get("law_number")
        text_locator_value = payload.get("text_locator")
        if not isinstance(law_number, str) or not law_number.strip():
            malformed += 1
            continue
        if text_locator_value is not None and not isinstance(text_locator_value, str):
            malformed += 1
            continue
        text_locator = text_locator_value if isinstance(text_locator_value, str) else None
        text_raw = archive.get(text_locator) if text_locator else None
        grouped[_normalize_law_number(law_number)].append(
            _HouseSourceRecord(
                law_number=law_number,
                record_locator=record_locator,
                text_locator=text_locator if text_raw is not None else None,
                text_digest=content_digest(text_raw) if text_raw is not None else "",
            )
        )
    return {key: tuple(value) for key, value in grouped.items()}, malformed


def _house_status(
    candidates: tuple[_HouseSourceRecord, ...],
) -> tuple[SourceLaneStatus, str, str, str]:
    if not candidates:
        return "missing", "", "", "no House Act record for the normalized law number"
    text_candidates = tuple(item for item in candidates if item.text_locator is not None)
    if len(text_candidates) > 1:
        distinct = {item.text_locator for item in text_candidates}
        if len(distinct) > 1:
            return "ambiguous", "", "", "multiple House text manifestations for one normalized law number"
    if text_candidates:
        item = text_candidates[0]
        return "available", item.text_locator or "", item.text_digest, item.record_locator
    return "indexed_only", candidates[0].record_locator, "", "House Act indexed but enacted text is not archived"


def _initial_state_kind(
    revision: JPRevisionRecord,
    promulgation_date: str | None,
    pre_group: tuple[JPRevisionRecord, ...],
) -> str:
    if pre_group:
        return "not_initial"
    if not revision.revision_id.is_baseline:
        return "history_prefix_unresolved"
    if (
        revision.amendment_type == "1"
        and revision.mission == "New"
        and promulgation_date is not None
        and revision.amendment_promulgate_date == promulgation_date
    ):
        return "original_enactment"
    return "unresolved_initial_state"


def _temporal_status(revision: JPRevisionRecord) -> str:
    """Classify metadata conservatively; this is not a temporal parser."""

    if revision.amendment_enforcement_comment:
        return "comment_present"
    if revision.amendment_enforcement_date:
        return "enforcement_date_present"
    if revision.amendment_scheduled_enforcement_date:
        return "scheduled_date_present"
    return "revision_date_only"


def _qualification(
    *,
    history_order_status: HistoryOrderStatus,
    post_group: tuple[JPRevisionRecord, ...],
    pre_group: tuple[JPRevisionRecord, ...],
    pre: JPRevisionRecord | None,
    post_checkpoint_available: bool,
    pre_checkpoint_available: bool,
    house_status: SourceLaneStatus,
    temporal_status: str,
    initial_state_kind: str,
) -> tuple[str, str]:
    if history_order_status == "unresolved":
        return "history_order_unresolved", "observed_checkpoint_pair" if post_checkpoint_available else "observed_checkpoint_missing"
    if len(post_group) != 1 or len(pre_group) > 1:
        return "same_date_order_unresolved", "observed_checkpoint_pair" if post_checkpoint_available else "observed_checkpoint_missing"
    if pre is None:
        if initial_state_kind == "original_enactment":
            return "initial_state_original", "house_enacted_act_text" if house_status == "available" else "source_missing_after_declared_search"
        if initial_state_kind == "unresolved_initial_state":
            return "initial_state_unresolved", "source_missing_after_declared_search"
        return "predecessor_missing", "observed_checkpoint_only" if post_checkpoint_available else "source_missing_after_declared_search"
    if not post_checkpoint_available:
        return "post_checkpoint_missing", "house_enacted_act_text" if house_status == "available" else "source_missing_after_declared_search"
    if not pre_checkpoint_available:
        return "pre_checkpoint_missing", "house_enacted_act_text" if house_status == "available" else "observed_checkpoint_only"
    if temporal_status == "comment_present":
        return "temporal_rule_unresolved", "house_enacted_act_text" if house_status == "available" else "observed_checkpoint_pair"
    if house_status == "available":
        return "source_backed_candidate", "house_enacted_act_text"
    if house_status == "ambiguous":
        return "source_ambiguous", "source_ambiguous_house_records"
    return "observed_checkpoint_pair", "observed_checkpoint_only"


def _replay_qualification(
    *,
    qualification: str,
    pre_checkpoint_available: bool,
    post_checkpoint_available: bool,
    temporal_status: str,
    source_disposition: str,
) -> str:
    """Make the census's non-authority boundary explicit.

    ``qualification_disposition`` describes an evidence stratum.  It must not
    be mistaken for executable replay admission: metadata dates, an observed
    checkpoint pair, or a House index are not typed source/temporal proofs.
    """

    if qualification == "same_date_order_unresolved":
        return "blocked_same_date_order"
    if qualification in {"pre_checkpoint_missing", "post_checkpoint_missing"}:
        return "blocked_checkpoint"
    if qualification == "source_backed_candidate":
        if temporal_status != "source_proven":
            return "blocked_temporal_proof"
        if source_disposition != "source_profile_complete":
            return "candidate_only_source_profile"
        if not pre_checkpoint_available or not post_checkpoint_available:
            return "blocked_checkpoint"
    return "not_qualified"


def _normalize_law_number(value: str) -> str:
    return "".join(value.split()).replace("　", "")
