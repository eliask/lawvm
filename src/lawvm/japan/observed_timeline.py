"""Observed e-Gov checkpoint sequence.

A checkpoint is a publisher oracle. Point-in-time lookup returns the eligible
set and its residuals; it does not choose an in-force revision.
"""

from dataclasses import dataclass
from datetime import date
import hashlib
from collections.abc import Mapping
from typing import ClassVar, Literal, Protocol

from lawvm.core.ir import IRStatute
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.japan.law_xml import JapanXmlParseError, parse_japanese_law_xml
from lawvm.japan.models import (
    JapanApiPayloadError,
    JapanRevisionIdError,
    parse_law_history,
    revision_xml_locator,
)
from lawvm.japan.observed_lowering import lower_japanese_law_document

class ObservedArchive(Protocol):
    def get(self, locator: str) -> bytes | None: ...


JP_OBSERVED_PRECEDENCE_RULE_ID = (
    "japan.observed.same_date_precedence.source_witness.v1"
)
JP_OBSERVED_COVERAGE_INTERVAL_RULE_ID = "japan.observed.coverage_interval.v1"

JPObservedCoverageStatus = Literal[
    "pre_checkpoint_gap",
    "observed_checkpoint_window",
    "same_date_unresolved",
]
JPObservedSelectionStatus = Literal[
    "before_first_checkpoint",
    "publisher_oracle",
]


@dataclass(frozen=True, slots=True)
class JPObservedCoverageInterval:
    """One explicit observed-PIT coverage window.

    The interval is a projection of keeper checkpoints, not a claim that no
    enacted law existed in a date range.  ``start_date`` is inclusive and
    ``end_date_exclusive`` is exclusive.  The first interval is an explicit
    pre-checkpoint gap; subsequent intervals identify the checkpoint group
    that was observed for that window.  Same-date groups remain unresolved
    instead of being ordered by Python/container order.
    """

    interval_id: str
    law_id: str
    start_date: date | None
    end_date_exclusive: date | None
    checkpoint_ids: tuple[str, ...]
    status: JPObservedCoverageStatus
    rule_id: str = JP_OBSERVED_COVERAGE_INTERVAL_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name, value in (
            ("interval_id", self.interval_id),
            ("law_id", self.law_id),
            ("rule_id", self.rule_id),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPObservedCoverageInterval.{name} must be non-empty text"
                )
        for name, value in (
            ("start_date", self.start_date),
            ("end_date_exclusive", self.end_date_exclusive),
        ):
            if value is not None and type(value) is not date:
                raise TypeError(
                    f"JPObservedCoverageInterval.{name} must be date or None"
                )
        if self.start_date is not None and self.end_date_exclusive is not None:
            if self.end_date_exclusive <= self.start_date:
                raise ValueError(
                    "JPObservedCoverageInterval.end_date_exclusive must be after start_date"
                )
        if self.status not in {
            "pre_checkpoint_gap",
            "observed_checkpoint_window",
            "same_date_unresolved",
        }:
            raise ValueError("JPObservedCoverageInterval.status is invalid")
        object.__setattr__(self, "checkpoint_ids", tuple(self.checkpoint_ids))
        if any(type(item) is not str or not item.strip() for item in self.checkpoint_ids):
            raise ValueError(
                "JPObservedCoverageInterval.checkpoint_ids must contain non-empty text"
            )
        if len(set(self.checkpoint_ids)) != len(self.checkpoint_ids):
            raise ValueError(
                "JPObservedCoverageInterval.checkpoint_ids must be unique"
            )
        if self.status == "pre_checkpoint_gap":
            if self.start_date is not None or self.end_date_exclusive is None:
                raise ValueError(
                    "pre_checkpoint_gap must end at the first checkpoint date"
                )
            if self.checkpoint_ids:
                raise ValueError("pre_checkpoint_gap cannot name a checkpoint")
        elif self.start_date is None or not self.checkpoint_ids:
            raise ValueError(
                "observed checkpoint windows require a start date and checkpoint"
            )
        if self.status == "same_date_unresolved" and len(self.checkpoint_ids) < 2:
            raise ValueError(
                "same_date_unresolved requires a competing checkpoint group"
            )

    def contains(self, as_of: date) -> bool:
        if type(as_of) is not date:
            raise TypeError("as_of must be a datetime.date")
        if self.start_date is not None and as_of < self.start_date:
            return False
        if self.end_date_exclusive is not None and as_of >= self.end_date_exclusive:
            return False
        return True

    def as_dict(self) -> dict[str, object]:
        return {
            "interval_id": self.interval_id,
            "law_id": self.law_id,
            "start_date": self.start_date.isoformat() if self.start_date else "",
            "end_date_exclusive": (
                self.end_date_exclusive.isoformat()
                if self.end_date_exclusive
                else ""
            ),
            "checkpoint_ids": list(self.checkpoint_ids),
            "status": self.status,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPObservedCheckpoint:
    revision_id: str
    effective_date: date
    source_locator: str
    statute: IRStatute | None
    residuals: tuple[Residual, ...] = ()
    source_digest: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "revision_id": self.revision_id,
            "effective_date": self.effective_date.isoformat(),
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "has_statute": self.statute is not None,
            "residuals": [residual.kind for residual in self.residuals],
        }


@dataclass(frozen=True, slots=True)
class JPObservedTimeline:
    law_id: str
    checkpoints: tuple[JPObservedCheckpoint, ...]
    same_date_groups: tuple[tuple[str, ...], ...]
    temporal_branches: tuple[JPObservedBranch, ...] = ()
    coverage_intervals: tuple[JPObservedCoverageInterval, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "law_id": self.law_id,
            "checkpoints": [item.as_dict() for item in self.checkpoints],
            "same_date_groups": [list(group) for group in self.same_date_groups],
            "temporal_branches": [branch.as_dict() for branch in self.temporal_branches],
            "coverage_intervals": [
                interval.as_dict() for interval in self.coverage_intervals
            ],
        }


@dataclass(frozen=True, slots=True)
class JPObservedSelection:
    """Eligible e-Gov checkpoints at one date. Not an in-force answer.

    ``eligible_checkpoints`` are publisher oracles whose effective dates are
    on or before ``as_of``. The carrier has no selected revision. A precedence
    witness, when retained, does not order those checkpoints into law.
    """

    as_of: date
    eligible_checkpoints: tuple[JPObservedCheckpoint, ...]
    status: JPObservedSelectionStatus
    branches: tuple[JPObservedBranch, ...] = ()
    precedence_witness: JPObservedPrecedenceWitness | None = None
    coverage_interval: JPObservedCoverageInterval | None = None
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.as_of) is not date:
            raise TypeError("JPObservedSelection.as_of must be date")
        if self.status not in {"before_first_checkpoint", "publisher_oracle"}:
            raise ValueError("JPObservedSelection.status is invalid")
        object.__setattr__(
            self, "eligible_checkpoints", tuple(self.eligible_checkpoints)
        )
        if any(
            type(item) is not JPObservedCheckpoint for item in self.eligible_checkpoints
        ):
            raise TypeError(
                "JPObservedSelection.eligible_checkpoints must contain checkpoints"
            )
        revision_ids = tuple(item.revision_id for item in self.eligible_checkpoints)
        if any(type(item) is not str or not item.strip() for item in revision_ids):
            raise ValueError(
                "JPObservedSelection.eligible_checkpoints require revision ids"
            )
        if len(set(revision_ids)) != len(revision_ids):
            raise ValueError("JPObservedSelection.eligible_checkpoints must be unique")
        if any(item.effective_date > self.as_of for item in self.eligible_checkpoints):
            raise ValueError(
                "eligible checkpoints must be effective on or before as_of"
            )
        if self.status == "before_first_checkpoint" and self.eligible_checkpoints:
            raise ValueError("before_first_checkpoint cannot name a checkpoint")
        if self.status == "publisher_oracle" and not self.eligible_checkpoints:
            raise ValueError("publisher_oracle requires the eligible checkpoint set")
        object.__setattr__(self, "branches", tuple(self.branches))

    def as_dict(self) -> dict[str, object]:
        return {
            "as_of": self.as_of.isoformat(),
            "status": self.status,
            "eligible_checkpoints": [
                item.as_dict() for item in self.eligible_checkpoints
            ],
            "pit_answer": None,
            "branches": [branch.as_dict() for branch in self.branches],
            "precedence_witness": (
                self.precedence_witness.as_dict()
                if self.precedence_witness is not None
                else None
            ),
            "coverage_interval": (
                self.coverage_interval.as_dict()
                if self.coverage_interval is not None
                else None
            ),
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPObservedBranch:
    """A date-scoped observed alternative; never a replay authorization."""

    branch_id: str
    effective_date: date
    checkpoint_ids: tuple[str, ...]
    status: str

    def as_dict(self) -> dict[str, object]:
        return {
            "branch_id": self.branch_id,
            "effective_date": self.effective_date.isoformat(),
            "checkpoint_ids": list(self.checkpoint_ids),
            "status": self.status,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPObservedPrecedenceWitness:
    """Exact source footing for one same-date observed ordering.

    ``checkpoint_ids`` records a source order within one effective-date group.
    That order is evidence only. It does not choose a point-in-time revision,
    and the last identifier is not in-force law. An exact source ordering does
    not authorize a legal operation or commencement.
    """

    law_id: str
    effective_date: date
    checkpoint_ids: tuple[str, ...]
    source_locator: str
    source_digest: str
    rule_id: str = JP_OBSERVED_PRECEDENCE_RULE_ID

    @classmethod
    def from_mapping(cls, payload: Mapping[str, object]) -> JPObservedPrecedenceWitness:
        """Decode one JSON/projection witness at the CLI boundary.

        The mapping is only transport input.  The returned typed witness is
        still admitted by exact law/date/checkpoint matching in the PIT
        selector; a serialized mapping never grants replay authority.
        """

        if not isinstance(payload, Mapping):
            raise TypeError("Japan precedence witness must be a JSON object")
        law_id = payload.get("law_id")
        effective_date = payload.get("effective_date")
        checkpoint_ids = payload.get("checkpoint_ids")
        source_locator = payload.get("source_locator")
        source_digest = payload.get("source_digest")
        rule_id = payload.get("rule_id", JP_OBSERVED_PRECEDENCE_RULE_ID)
        if type(law_id) is not str:
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_LAW_ID_MISSING")
        if type(effective_date) is not str:
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_DATE_MISSING")
        try:
            parsed_date = date.fromisoformat(effective_date)
        except ValueError as exc:
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_DATE_INVALID") from exc
        if not isinstance(checkpoint_ids, (list, tuple)):
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_CHECKPOINTS_MISSING")
        typed_checkpoint_ids: tuple[str, ...] = tuple(
            item for item in checkpoint_ids if type(item) is str
        )
        if len(typed_checkpoint_ids) != len(checkpoint_ids):
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_CHECKPOINTS_INVALID")
        if type(source_locator) is not str:
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_LOCATOR_MISSING")
        if type(source_digest) is not str:
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_DIGEST_MISSING")
        if type(rule_id) is not str:
            raise ValueError("JAPAN_PRECEDENCE_WITNESS_RULE_INVALID")
        return cls(
            law_id=law_id,
            effective_date=parsed_date,
            checkpoint_ids=typed_checkpoint_ids,
            source_locator=source_locator,
            source_digest=source_digest,
            rule_id=rule_id,
        )

    def __post_init__(self) -> None:
        for field_name, value in (
            ("law_id", self.law_id),
            ("source_locator", self.source_locator),
            ("source_digest", self.source_digest),
            ("rule_id", self.rule_id),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPObservedPrecedenceWitness.{field_name} must be non-empty text"
                )
        if type(self.effective_date) is not date:
            raise TypeError("JPObservedPrecedenceWitness.effective_date must be date")
        object.__setattr__(self, "checkpoint_ids", tuple(self.checkpoint_ids))
        if len(self.checkpoint_ids) < 2:
            raise ValueError(
                "JPObservedPrecedenceWitness.checkpoint_ids requires a same-date group"
            )
        if any(
            type(item) is not str or not item.strip()
            for item in self.checkpoint_ids
        ):
            raise ValueError(
                "JPObservedPrecedenceWitness.checkpoint_ids must contain non-empty text"
            )
        if len(set(self.checkpoint_ids)) != len(self.checkpoint_ids):
            raise ValueError(
                "JPObservedPrecedenceWitness.checkpoint_ids must be unique"
            )

    def matches(
        self,
        timeline: JPObservedTimeline,
        effective_date: date,
        checkpoint_ids: tuple[str, ...],
    ) -> bool:
        """Require exact law/date/group identity. A match does not select a revision."""

        return (
            self.law_id == timeline.law_id
            and self.effective_date == effective_date
            and set(self.checkpoint_ids) == set(checkpoint_ids)
            and len(self.checkpoint_ids) == len(checkpoint_ids)
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "law_id": self.law_id,
            "effective_date": self.effective_date.isoformat(),
            "checkpoint_ids": list(self.checkpoint_ids),
            "source_locator": self.source_locator,
            "source_digest": self.source_digest,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


def build_observed_timeline(
    archive: ObservedArchive,
    law_id: str,
) -> StageResult[JPObservedTimeline]:
    history_locator = f"jp://law/{law_id}/history.json"
    raw_history = archive.get(history_locator)
    if raw_history is None:
        residual = Residual(
            kind="japan_observed_history_missing",
            reason="no archived e-Gov history is available for the requested work",
            scope=law_id,
            source_unit_id=history_locator,
            blocking=True,
        )
        return StageResult(
            value=JPObservedTimeline(law_id=law_id, checkpoints=(), same_date_groups=()),
            residuals=(residual,),
            coverage=CoverageCertificate(
                unit="japan_observed_revisions", total=1, residual=1
            ),
        )
    try:
        history = parse_law_history(raw_history, endpoint=history_locator)
    except (JapanApiPayloadError, JapanRevisionIdError) as exc:
        residual = Residual(
            kind="japan_observed_history_unresolved",
            reason=str(exc),
            scope=law_id,
            source_unit_id=history_locator,
            text=(
                exc.payload_excerpt
                if isinstance(exc, JapanApiPayloadError)
                else str(exc)
            ),
            blocking=True,
        )
        return StageResult(
            value=JPObservedTimeline(law_id=law_id, checkpoints=(), same_date_groups=()),
            residuals=(residual,),
            coverage=CoverageCertificate(
                unit="japan_observed_revisions", total=1, residual=1
            ),
        )

    if history.law.law_id != law_id:
        residual = Residual(
            kind="japan_observed_history_identity_mismatch",
            reason=(
                "the history payload was read from the requested law locator "
                "but its typed law_info.law_id names a different work"
            ),
            scope=law_id,
            source_unit_id=history_locator,
            text=(
                f"requested={law_id}; response={history.law.law_id}; "
                f"law_num={history.law.law_num}"
            )[:400],
            blocking=True,
        )
        return StageResult(
            value=JPObservedTimeline(law_id=law_id, checkpoints=(), same_date_groups=()),
            residuals=(residual,),
            coverage=CoverageCertificate(
                unit="japan_observed_revisions", total=1, residual=1
            ),
        )

    checkpoints: list[JPObservedCheckpoint] = []
    residuals: list[Residual] = []
    for revision in history.revisions:
        source_locator = revision_xml_locator(revision.revision_id)
        raw_xml = archive.get(source_locator)
        if raw_xml is None:
            residuals.append(
                Residual(
                    kind="japan_observed_checkpoint_missing",
                    reason="revision metadata has no archived XML checkpoint",
                    scope=revision.revision_id.raw,
                    source_unit_id=source_locator,
                    blocking=True,
                )
            )
            checkpoints.append(
                JPObservedCheckpoint(
                    revision_id=revision.revision_id.raw,
                    effective_date=revision.revision_id.effective_date,
                    source_locator=source_locator,
                    statute=None,
                    residuals=(residuals[-1],),
                    source_digest="",
                )
            )
            continue
        try:
            document = parse_japanese_law_xml(
                raw_xml,
                law_id=revision.revision_id.law_id,
                revision_id=revision.revision_id,
                source_locator=source_locator,
            )
            lowered = lower_japanese_law_document(document)
            checkpoint = JPObservedCheckpoint(
                revision_id=revision.revision_id.raw,
                effective_date=revision.revision_id.effective_date,
                source_locator=source_locator,
                statute=lowered.value,
                residuals=lowered.residuals,
                source_digest=document.source_sha256,
            )
            residuals.extend(lowered.residuals)
        except JapanXmlParseError as exc:
            residual = Residual(
                kind="japan_observed_checkpoint_parse_unresolved",
                reason=str(exc),
                scope=revision.revision_id.raw,
                source_unit_id=source_locator,
                text=exc.xml_excerpt,
                blocking=True,
            )
            residuals.append(residual)
            checkpoint = JPObservedCheckpoint(
                revision_id=revision.revision_id.raw,
                effective_date=revision.revision_id.effective_date,
                source_locator=source_locator,
                statute=None,
                residuals=(residual,),
                source_digest="",
            )
        checkpoints.append(checkpoint)
    checkpoints.sort(key=lambda item: (item.effective_date, item.revision_id))
    grouped: dict[date, list[str]] = {}
    for checkpoint in checkpoints:
        grouped.setdefault(checkpoint.effective_date, []).append(checkpoint.revision_id)
    same_date_groups = tuple(
        tuple(values) for values in grouped.values() if len(values) > 1
    )
    coverage_intervals = _coverage_intervals(law_id, checkpoints)
    temporal_branches = tuple(
        _observed_branch(law_id, effective_date, tuple(values))
        for effective_date, values in sorted(grouped.items())
    )
    return StageResult(
        value=JPObservedTimeline(
            law_id=law_id,
            checkpoints=tuple(checkpoints),
            same_date_groups=same_date_groups,
            temporal_branches=temporal_branches,
            coverage_intervals=coverage_intervals,
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_observed_revisions",
            total=len(checkpoints),
            owned=sum(
                1
                for item in checkpoints
                if item.statute is not None and not item.residuals
            ),
            residual=sum(
                1
                for item in checkpoints
                if item.statute is None or item.residuals
            ),
            totality_claimed=True,
        ),
    )


def select_observed_checkpoint(
    timeline: JPObservedTimeline,
    as_of: date,
    *,
    precedence_witness: JPObservedPrecedenceWitness | None = None,
) -> StageResult[JPObservedSelection]:
    """Return the eligible publisher checkpoints and their residuals.

    Checkpoints with an effective date on or before ``as_of`` stay in the
    eligible set. Latest-date order does not crown one of them, and a
    precedence witness's last identifier is not a point-in-time answer.
    Leaving no PIT answer is the result.
    """

    if type(as_of) is not date:
        raise TypeError("as_of must be a datetime.date")
    coverage_intervals = timeline.coverage_intervals or _coverage_intervals(
        timeline.law_id, timeline.checkpoints
    )

    def interval_for(value: date) -> JPObservedCoverageInterval | None:
        return next(
            (interval for interval in coverage_intervals if interval.contains(value)),
            None,
        )

    eligible = tuple(
        checkpoint
        for checkpoint in timeline.checkpoints
        if checkpoint.effective_date <= as_of
    )
    if not eligible:
        interval = interval_for(as_of)
        residuals: tuple[Residual, ...] = ()
        if interval is not None and interval.status == "pre_checkpoint_gap":
            residuals = (
                Residual(
                    kind="japan_observed_pre_checkpoint_gap",
                    reason=(
                        "the requested PIT precedes the first observed e-Gov "
                        "checkpoint; the keeper archive cannot establish an "
                        "initial legal state"
                    ),
                    scope=timeline.law_id,
                    source_unit_id=interval.interval_id,
                    text=f"as_of={as_of.isoformat()}; interval={interval.interval_id}",
                    blocking=True,
                ),
            )
        selection = JPObservedSelection(
            as_of=as_of,
            eligible_checkpoints=(),
            status="before_first_checkpoint",
            coverage_interval=interval,
        )
        return StageResult(
            value=selection,
            residuals=residuals,
            coverage=_selection_coverage(residuals),
        )

    residuals_list: list[Residual] = []
    if precedence_witness is not None:
        dated = tuple(
            item.revision_id
            for item in eligible
            if item.effective_date == precedence_witness.effective_date
        )
        if len(dated) < 2 or not precedence_witness.matches(
            timeline, precedence_witness.effective_date, dated
        ):
            residuals_list.append(
                Residual(
                    kind="japan_observed_precedence_witness_mismatch",
                    reason=(
                        "same-date precedence witness does not bind an eligible "
                        "checkpoint group and does not select a point-in-time revision"
                    ),
                    scope=timeline.law_id,
                    text=(
                        ", ".join(dated)
                        if dated
                        else precedence_witness.effective_date.isoformat()
                    ),
                    blocking=True,
                )
            )
    for checkpoint in eligible:
        residuals_list.extend(checkpoint.residuals)
    residuals = tuple(residuals_list)
    branches_by_date: list[tuple[date, tuple[str, ...]]] = []
    for checkpoint in eligible:
        if (
            branches_by_date
            and branches_by_date[-1][0] == checkpoint.effective_date
        ):
            branches_by_date[-1] = (
                branches_by_date[-1][0],
                branches_by_date[-1][1] + (checkpoint.revision_id,),
            )
        else:
            branches_by_date.append(
                (checkpoint.effective_date, (checkpoint.revision_id,))
            )
    selection = JPObservedSelection(
        as_of=as_of,
        eligible_checkpoints=eligible,
        status="publisher_oracle",
        branches=tuple(
            _observed_branch(timeline.law_id, effective_date, checkpoint_ids)
            for effective_date, checkpoint_ids in branches_by_date
        ),
        precedence_witness=precedence_witness,
        coverage_interval=interval_for(as_of),
    )
    return StageResult(
        value=selection,
        residuals=residuals,
        coverage=_selection_coverage(residuals),
    )


__all__ = [
    "JPObservedBranch",
    "JPObservedCheckpoint",
    "JPObservedCoverageInterval",
    "JPObservedPrecedenceWitness",
    "JPObservedSelection",
    "JPObservedTimeline",
    "build_observed_timeline",
    "select_observed_checkpoint",
]


def _coverage_intervals(
    law_id: str, checkpoints: tuple[JPObservedCheckpoint, ...] | list[JPObservedCheckpoint]
) -> tuple[JPObservedCoverageInterval, ...]:
    """Build deterministic observed windows without claiming legal absence.

    Checkpoints on one effective date form one window.  The only explicit
    gap is the unbounded period before the first observed checkpoint; a
    window remains open after the last checkpoint because no later publisher
    checkpoint was observed.  The interval IDs are content derived so
    source-list order cannot become identity.
    """

    ordered = tuple(
        sorted(checkpoints, key=lambda item: (item.effective_date, item.revision_id))
    )
    if not ordered:
        return ()
    grouped: list[tuple[date, tuple[str, ...]]] = []
    for checkpoint in ordered:
        if grouped and grouped[-1][0] == checkpoint.effective_date:
            grouped[-1] = (
                grouped[-1][0],
                grouped[-1][1] + (checkpoint.revision_id,),
            )
        else:
            grouped.append((checkpoint.effective_date, (checkpoint.revision_id,)))

    intervals: list[JPObservedCoverageInterval] = []
    first_date = grouped[0][0]
    intervals.append(
        JPObservedCoverageInterval(
            interval_id=_coverage_interval_id(
                law_id, None, first_date, (), "pre_checkpoint_gap"
            ),
            law_id=law_id,
            start_date=None,
            end_date_exclusive=first_date,
            checkpoint_ids=(),
            status="pre_checkpoint_gap",
        )
    )
    for index, (effective_date, checkpoint_ids) in enumerate(grouped):
        next_date = grouped[index + 1][0] if index + 1 < len(grouped) else None
        coverage_status: JPObservedCoverageStatus = (
            "same_date_unresolved"
            if len(checkpoint_ids) > 1
            else "observed_checkpoint_window"
        )
        intervals.append(
            JPObservedCoverageInterval(
                interval_id=_coverage_interval_id(
                    law_id,
                    effective_date,
                    next_date,
                    checkpoint_ids,
                    coverage_status,
                ),
                law_id=law_id,
                start_date=effective_date,
                end_date_exclusive=next_date,
                checkpoint_ids=checkpoint_ids,
                status=coverage_status,
            )
        )
    return tuple(intervals)


def _coverage_interval_id(
    law_id: str,
    start_date: date | None,
    end_date_exclusive: date | None,
    checkpoint_ids: tuple[str, ...],
    coverage_status: JPObservedCoverageStatus,
) -> str:
    key = "|".join(
        (
            law_id,
            start_date.isoformat() if start_date else "",
            end_date_exclusive.isoformat() if end_date_exclusive else "",
            *checkpoint_ids,
            coverage_status,
        )
    )
    return "jp-observed-interval:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _observed_branch(
    law_id: str, effective_date: date, checkpoint_ids: tuple[str, ...]
) -> JPObservedBranch:
    digest = hashlib.sha256(
        f"{law_id}:{effective_date.isoformat()}:{'|'.join(checkpoint_ids)}".encode()
    ).hexdigest()[:20]
    return JPObservedBranch(
        branch_id=f"jp-observed-branch:{digest}",
        effective_date=effective_date,
        checkpoint_ids=checkpoint_ids,
        status="competing" if len(checkpoint_ids) > 1 else "candidate",
    )


def _selection_coverage(residuals: tuple[Residual, ...]) -> CoverageCertificate:
    """Account for one eligibility return, not a chosen in-force revision.

    Checkpoint residuals and an unbound precedence witness keep the return
    from being a clean account.  Absence of those residuals does not select
    a point-in-time law.
    """

    return CoverageCertificate(
        unit="japan_observed_checkpoint_selection",
        total=1,
        owned=0 if residuals else 1,
        residual=1 if residuals else 0,
        totality_claimed=True,
    )
