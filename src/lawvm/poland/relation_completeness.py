"""Three-way amendment completeness evidence for the Poland frontend.

ELI's reciprocal relation categories and an official consolidated notice are
independent source surfaces.  This module reconciles them for accounting only:
it never turns a relation or a checkpoint inclusion into a replay operation.
Missing or disagreeing surfaces remain rows with a named disposition.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from collections.abc import Iterable

from lawvm.poland.checkpoints import (
    PLConsolidatedCheckpoint,
    index_poland_checkpoints,
    load_poland_checkpoint_attachment,
)
from lawvm.poland.identifiers import PLPublicationRef
from lawvm.poland.sources import PolandActMetadata, PolandMetadataParseError, parse_poland_act_metadata_bytes
from lawvm.substrate.canonical_json import JsonValue


POLAND_AMENDMENT_COMPLETENESS_SCHEMA = "lawvm.poland.amendment_relation_completeness.v1"


class PLAmendmentCompletenessDisposition(StrEnum):
    """Terminal evidence classification for one target/amender pair."""

    COMPLETE = "complete"
    NO_CHECKPOINT = "no_checkpoint"
    RELATION_ASYMMETRY = "relation_asymmetry"
    AMENDER_TARGET_NOT_CONFIRMED = "amender_target_not_confirmed_by_source"
    CHECKPOINT_AMENDER_NOT_IN_ELI_GRAPH = "checkpoint_amender_not_in_eli_graph"
    ELI_AMENDER_NOT_ACCOUNTED_BY_CHECKPOINT = "eli_amender_not_accounted_by_checkpoint"
    TARGET_ABSENT = "target_absent_from_source_account"


class PLCheckpointPreambleDisposition(StrEnum):
    """Exact-join result for publication IDs cited by a checkpoint preamble."""

    EXACT = "exact"
    NO_PREAMBLE_IDS = "no_preamble_publication_ids"
    PREAMBLE_IDS_NOT_IN_ELI_GRAPH = "preamble_ids_not_in_eli_graph"
    ELI_AMENDERS_NOT_IN_PREAMBLE = "eli_amenders_not_in_preamble"
    BOTH_DISAGREE = "preamble_and_eli_graph_disagree"
    TARGET_ABSENT = "target_absent_from_source_account"


@dataclass(frozen=True, slots=True)
class PLAmendmentCompletenessResidual:
    """A metadata/checkpoint unit that cannot join without guessing."""

    source_id: str
    rule_id: str
    reason: str
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.source_id or not self.rule_id or not self.reason:
            raise ValueError("completeness residual identity fields are required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.amendment_relation_completeness_residual.v1",
            "source_id": self.source_id,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointPreambleResidual:
    """A checkpoint-preamble source unit that cannot be joined exactly."""

    source_id: str
    rule_id: str
    reason: str
    snippet: str = ""

    def __post_init__(self) -> None:
        if not self.source_id or not self.rule_id or not self.reason:
            raise ValueError("checkpoint preamble residual identity fields are required")
        object.__setattr__(self, "reason", self.reason[:400])
        object.__setattr__(self, "snippet", self.snippet[:400])

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_preamble_residual.v1",
            "source_id": self.source_id,
            "rule_id": self.rule_id,
            "reason": self.reason,
            "snippet": self.snippet,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentCompletenessRow:
    """One reconciled target/amender pair across the three source surfaces."""

    target_id: str
    amender_id: str
    target_metadata_present: bool
    amender_metadata_present: bool
    target_declares_amender: bool
    amender_declares_target: bool
    checkpoint_present: bool
    checkpoint_incorporates_amender: bool
    checkpoint_notice_ids: tuple[str, ...]
    disposition: PLAmendmentCompletenessDisposition
    rule_id: str

    def __post_init__(self) -> None:
        if not self.target_id or not self.amender_id:
            raise ValueError("completeness rows require target and amender identities")
        object.__setattr__(self, "checkpoint_notice_ids", tuple(self.checkpoint_notice_ids))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.amendment_relation_completeness_row.v1",
            "target_id": self.target_id,
            "amender_id": self.amender_id,
            "target_metadata_present": self.target_metadata_present,
            "amender_metadata_present": self.amender_metadata_present,
            "target_declares_amender": self.target_declares_amender,
            "amender_declares_target": self.amender_declares_target,
            "checkpoint_present": self.checkpoint_present,
            "checkpoint_incorporates_amender": self.checkpoint_incorporates_amender,
            "checkpoint_notice_ids": list(self.checkpoint_notice_ids),
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLAmendmentCompletenessReport:
    """Complete account of joined relation/checkpoint evidence."""

    archive_path: str
    metadata_count: int
    checkpoint_count: int
    rows: tuple[PLAmendmentCompletenessRow, ...]
    disposition_counts: tuple[tuple[str, int], ...]
    residuals: tuple[PLAmendmentCompletenessResidual, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": POLAND_AMENDMENT_COMPLETENESS_SCHEMA,
            "archive_path": self.archive_path,
            "metadata_count": self.metadata_count,
            "checkpoint_count": self.checkpoint_count,
            "rows": [row.to_jsonable() for row in self.rows],
            "disposition_counts": [
                {"disposition": disposition, "count": count}
                for disposition, count in self.disposition_counts
            ],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointPreambleRow:
    """One checkpoint preamble citation joined to the ELI amender graph."""

    notice_id: str
    target_id: str
    target_metadata_present: bool
    eli_amender_ids: tuple[str, ...]
    preamble_publication_ids: tuple[str, ...]
    matched_amender_ids: tuple[str, ...]
    preamble_ids_not_in_graph: tuple[str, ...]
    eli_amenders_not_in_preamble: tuple[str, ...]
    disposition: PLCheckpointPreambleDisposition
    rule_id: str

    def __post_init__(self) -> None:
        if not self.notice_id or not self.target_id:
            raise ValueError("checkpoint preamble rows require notice and target identities")
        for field_name in (
            "eli_amender_ids",
            "preamble_publication_ids",
            "matched_amender_ids",
            "preamble_ids_not_in_graph",
            "eli_amenders_not_in_preamble",
        ):
            object.__setattr__(self, field_name, tuple(getattr(self, field_name)))

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_preamble_row.v1",
            "notice_id": self.notice_id,
            "target_id": self.target_id,
            "target_metadata_present": self.target_metadata_present,
            "eli_amender_ids": list(self.eli_amender_ids),
            "preamble_publication_ids": list(self.preamble_publication_ids),
            "matched_amender_ids": list(self.matched_amender_ids),
            "preamble_ids_not_in_graph": list(self.preamble_ids_not_in_graph),
            "eli_amenders_not_in_preamble": list(self.eli_amenders_not_in_preamble),
            "disposition": self.disposition.value,
            "rule_id": self.rule_id,
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class PLCheckpointPreambleReport:
    """Conservation account for checkpoint citation versus ELI relation joins."""

    archive_path: str
    metadata_count: int
    checkpoint_count: int
    rows: tuple[PLCheckpointPreambleRow, ...]
    disposition_counts: tuple[tuple[str, int], ...]
    residuals: tuple[PLCheckpointPreambleResidual, ...]

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": "lawvm.poland.checkpoint_preamble_report.v1",
            "archive_path": self.archive_path,
            "metadata_count": self.metadata_count,
            "checkpoint_count": self.checkpoint_count,
            "rows": [row.to_jsonable() for row in self.rows],
            "disposition_counts": [
                {"disposition": disposition, "count": count}
                for disposition, count in self.disposition_counts
            ],
            "residuals": [residual.to_jsonable() for residual in self.residuals],
            "replay_authorized": False,
        }


def build_poland_checkpoint_preamble_report(
    metadata: Iterable[PolandActMetadata],
    *,
    checkpoints: Iterable[PLConsolidatedCheckpoint] = (),
    archive_path: str = "",
) -> PLCheckpointPreambleReport:
    """Join checkpoint-cited publication IDs to exact ELI amender relations.

    The preamble citation list and the ELI ``Akty zmieniające`` graph are
    independent evidence surfaces.  A citation is never promoted to an
    amender merely because it appears in prose; every non-equal set remains
    an explicit row for adjudication.
    """

    metadata_rows = tuple(metadata)
    metadata_by_id: dict[str, PolandActMetadata] = {}
    residuals: list[PLCheckpointPreambleResidual] = []
    for row in metadata_rows:
        key = _metadata_key(row)
        if key in metadata_by_id:
            residuals.append(
                PLCheckpointPreambleResidual(
                    key,
                    "POLAND.CHECKPOINT_PREAMBLE.DUPLICATE_METADATA_ID",
                    "multiple metadata rows share an ELI id; preamble joins remain unresolved",
                )
            )
            continue
        metadata_by_id[key] = row

    eli_amenders_by_target: dict[str, set[str]] = {}
    for source_id, row in metadata_by_id.items():
        for reference in row.references:
            if reference.category == "Akty zmieniające":
                eli_amenders_by_target.setdefault(source_id, set()).add(reference.target_id)

    checkpoint_rows = tuple(checkpoints)
    rows: list[PLCheckpointPreambleRow] = []
    for checkpoint in sorted(
        checkpoint_rows,
        key=lambda item: (item.candidate.target_publication_id, item.candidate.notice_publication_id),
    ):
        target_id = checkpoint.candidate.target_publication_id
        notice_id = checkpoint.candidate.notice_publication_id
        target_present = target_id in metadata_by_id
        eli_ids = tuple(sorted(eli_amenders_by_target.get(target_id, set())))
        preamble_ids = tuple(dict.fromkeys(checkpoint.preamble_publication_ids))
        eli_set = set(eli_ids)
        preamble_set = set(preamble_ids)
        matched = tuple(sorted(eli_set & preamble_set))
        unmatched_preamble = tuple(sorted(preamble_set - eli_set))
        missing_preamble = tuple(sorted(eli_set - preamble_set))

        if not target_present:
            disposition = PLCheckpointPreambleDisposition.TARGET_ABSENT
            rule_id = "POLAND.CHECKPOINT_PREAMBLE.TARGET_ABSENT"
        elif not preamble_set:
            disposition = (
                PLCheckpointPreambleDisposition.ELI_AMENDERS_NOT_IN_PREAMBLE
                if eli_set
                else PLCheckpointPreambleDisposition.NO_PREAMBLE_IDS
            )
            rule_id = (
                "POLAND.CHECKPOINT_PREAMBLE.ELI_AMENDERS_NOT_IN_PREAMBLE"
                if eli_set
                else "POLAND.CHECKPOINT_PREAMBLE.NO_PUBLICATION_IDS"
            )
        elif not eli_set:
            disposition = PLCheckpointPreambleDisposition.PREAMBLE_IDS_NOT_IN_ELI_GRAPH
            rule_id = "POLAND.CHECKPOINT_PREAMBLE.PREAMBLE_IDS_NOT_IN_ELI_GRAPH"
        elif not unmatched_preamble and not missing_preamble:
            disposition = PLCheckpointPreambleDisposition.EXACT
            rule_id = "POLAND.CHECKPOINT_PREAMBLE.EXACT"
        elif unmatched_preamble and missing_preamble:
            disposition = PLCheckpointPreambleDisposition.BOTH_DISAGREE
            rule_id = "POLAND.CHECKPOINT_PREAMBLE.BOTH_DISAGREE"
        elif unmatched_preamble:
            disposition = PLCheckpointPreambleDisposition.PREAMBLE_IDS_NOT_IN_ELI_GRAPH
            rule_id = "POLAND.CHECKPOINT_PREAMBLE.PREAMBLE_IDS_NOT_IN_ELI_GRAPH"
        else:
            disposition = PLCheckpointPreambleDisposition.ELI_AMENDERS_NOT_IN_PREAMBLE
            rule_id = "POLAND.CHECKPOINT_PREAMBLE.ELI_AMENDERS_NOT_IN_PREAMBLE"

        rows.append(
            PLCheckpointPreambleRow(
                notice_id=notice_id,
                target_id=target_id,
                target_metadata_present=target_present,
                eli_amender_ids=eli_ids,
                preamble_publication_ids=preamble_ids,
                matched_amender_ids=matched,
                preamble_ids_not_in_graph=unmatched_preamble,
                eli_amenders_not_in_preamble=missing_preamble,
                disposition=disposition,
                rule_id=rule_id,
            )
        )

    return PLCheckpointPreambleReport(
        archive_path=archive_path,
        metadata_count=len(metadata_by_id),
        checkpoint_count=len(checkpoint_rows),
        rows=tuple(rows),
        disposition_counts=tuple(sorted(Counter(row.disposition.value for row in rows).items())),
        residuals=tuple(residuals),
    )


def _metadata_key(metadata: PolandActMetadata) -> str:
    """Use the ELI id for graph joins, while leaving volume issues visible."""

    return metadata.act_id.canonical


def build_poland_amendment_completeness(
    metadata: Iterable[PolandActMetadata],
    *,
    checkpoints: Iterable[PLConsolidatedCheckpoint] = (),
    archive_path: str = "",
) -> PLAmendmentCompletenessReport:
    """Reconcile target, amender, and checkpoint declarations.

    Relation IDs are joined exactly as published by ELI.  No normalization of
    labels, volumes, or checkpoint prose is attempted here; an unjoinable
    surface is a residual rather than a guessed match.
    """

    metadata_rows = tuple(metadata)
    metadata_by_id: dict[str, PolandActMetadata] = {}
    residuals: list[PLAmendmentCompletenessResidual] = []
    for row in metadata_rows:
        key = _metadata_key(row)
        if key in metadata_by_id:
            residuals.append(
                PLAmendmentCompletenessResidual(
                    key,
                    "POLAND.AMENDMENT_COMPLETENESS.DUPLICATE_ID",
                    "multiple metadata rows share an ELI id; volume identity is not inferred",
                )
            )
            continue
        metadata_by_id[key] = row

    target_pairs: set[tuple[str, str]] = set()
    amender_pairs: set[tuple[str, str]] = set()
    for source_id, row in metadata_by_id.items():
        for reference in row.references:
            if reference.category == "Akty zmieniające":
                target_pairs.add((source_id, reference.target_id))
            elif reference.category == "Akty zmienione":
                amender_pairs.add((reference.target_id, source_id))

    checkpoint_map: dict[str, set[str]] = {}
    checkpoint_notice_ids: dict[tuple[str, str], set[str]] = {}
    checkpoint_rows = tuple(checkpoints)
    for checkpoint in checkpoint_rows:
        target_id = checkpoint.candidate.target_publication_id
        incorporated = checkpoint.incorporated_amenders
        checkpoint_map.setdefault(target_id, set()).update(incorporated)
        for amender_id in incorporated:
            checkpoint_notice_ids.setdefault((target_id, amender_id), set()).add(
                checkpoint.candidate.notice_publication_id
            )

    pairs = set(target_pairs) | set(amender_pairs)
    for target_id, amenders in checkpoint_map.items():
        for amender_id in amenders:
            pairs.add((target_id, amender_id))

    rows: list[PLAmendmentCompletenessRow] = []
    for target_id, amender_id in sorted(pairs):
        target_present = target_id in metadata_by_id
        amender_present = amender_id in metadata_by_id
        target_declares = (target_id, amender_id) in target_pairs
        amender_declares = (target_id, amender_id) in amender_pairs
        notices = tuple(sorted(checkpoint_notice_ids.get((target_id, amender_id), set())))
        checkpoint_present = target_id in checkpoint_map
        checkpoint_incorporates = amender_id in checkpoint_map.get(target_id, set())

        if not target_present:
            disposition = PLAmendmentCompletenessDisposition.TARGET_ABSENT
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.TARGET_ABSENT"
        elif checkpoint_incorporates and not target_declares and not amender_declares:
            disposition = PLAmendmentCompletenessDisposition.CHECKPOINT_AMENDER_NOT_IN_ELI_GRAPH
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.CHECKPOINT_AMENDER_NOT_IN_ELI_GRAPH"
        elif target_declares and not amender_present:
            disposition = PLAmendmentCompletenessDisposition.RELATION_ASYMMETRY
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.RELATION_ASYMMETRY"
        elif target_declares and amender_present and not amender_declares:
            disposition = PLAmendmentCompletenessDisposition.AMENDER_TARGET_NOT_CONFIRMED
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.AMENDER_TARGET_NOT_CONFIRMED"
        elif amender_declares and not target_declares:
            disposition = PLAmendmentCompletenessDisposition.AMENDER_TARGET_NOT_CONFIRMED
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.AMENDER_TARGET_NOT_CONFIRMED"
        elif target_declares and amender_declares and checkpoint_present and not checkpoint_incorporates:
            disposition = PLAmendmentCompletenessDisposition.ELI_AMENDER_NOT_ACCOUNTED_BY_CHECKPOINT
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.ELI_AMENDER_NOT_ACCOUNTED_BY_CHECKPOINT"
        elif not checkpoint_present:
            disposition = PLAmendmentCompletenessDisposition.NO_CHECKPOINT
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.NO_CHECKPOINT"
        else:
            disposition = PLAmendmentCompletenessDisposition.COMPLETE
            rule_id = "POLAND.AMENDMENT_COMPLETENESS.COMPLETE"

        rows.append(
            PLAmendmentCompletenessRow(
                target_id=target_id,
                amender_id=amender_id,
                target_metadata_present=target_present,
                amender_metadata_present=amender_present,
                target_declares_amender=target_declares,
                amender_declares_target=amender_declares,
                checkpoint_present=checkpoint_present,
                checkpoint_incorporates_amender=checkpoint_incorporates,
                checkpoint_notice_ids=notices,
                disposition=disposition,
                rule_id=rule_id,
            )
        )

    return PLAmendmentCompletenessReport(
        archive_path=archive_path,
        metadata_count=len(metadata_by_id),
        checkpoint_count=len(checkpoint_rows),
        rows=tuple(rows),
        disposition_counts=tuple(sorted(Counter(row.disposition.value for row in rows).items())),
        residuals=tuple(residuals),
    )


class PLRelationCompletenessArchive:
    """Minimal archive protocol used by the farchive convenience wrapper."""

    def locators(self, pattern: str = "%") -> list[str]:
        raise NotImplementedError

    def get(self, locator: str) -> bytes | None:
        raise NotImplementedError


def build_poland_amendment_completeness_farchive(
    path: Path,
    *,
    checkpoints: Iterable[PLConsolidatedCheckpoint] = (),
) -> PLAmendmentCompletenessReport:
    """Build the relation account from every archived ELI detail response."""

    import re

    detail_re = re.compile(
        r"^https://api\.sejm\.gov\.pl/eli/acts/[A-Z][A-Z0-9_-]*/[0-9]{4}/[0-9]+$"
    )
    from farchive import Farchive

    metadata: list[PolandActMetadata] = []
    residuals: list[PLAmendmentCompletenessResidual] = []
    with Farchive(path, readonly=True) as archive:
        for locator in sorted(archive.locators("https://api.sejm.gov.pl/eli/acts/%/%")):
            if detail_re.fullmatch(locator) is None:
                continue
            payload = archive.get(locator)
            if payload is None:
                residuals.append(
                    PLAmendmentCompletenessResidual(
                        locator,
                        "POLAND.AMENDMENT_COMPLETENESS.DETAIL_MISSING",
                        "detail response is absent from the archive",
                    )
                )
                continue
            try:
                metadata.append(parse_poland_act_metadata_bytes(payload))
            except PolandMetadataParseError as exc:
                residuals.append(
                    PLAmendmentCompletenessResidual(locator, exc.rule_id, exc.reason, exc.snippet)
                )
    report = build_poland_amendment_completeness(
        metadata,
        checkpoints=checkpoints,
        archive_path=str(path),
    )
    return PLAmendmentCompletenessReport(
        archive_path=report.archive_path,
        metadata_count=report.metadata_count,
        checkpoint_count=report.checkpoint_count,
        rows=report.rows,
        disposition_counts=report.disposition_counts,
        residuals=tuple((*report.residuals, *residuals)),
    )


def build_poland_checkpoint_preamble_farchive(path: Path) -> PLCheckpointPreambleReport:
    """Build the checkpoint-preamble join from one immutable archive pass.

    Candidate indexing, notice attachment loading, and graph reconciliation
    remain separate typed steps.  A candidate whose HTML is missing or whose
    preamble is residual is retained as a residual rather than omitted from
    the account.
    """

    from farchive import Farchive

    metadata: list[PolandActMetadata] = []
    source_residuals: list[PLCheckpointPreambleResidual] = []
    with Farchive(path, readonly=True) as archive:
        for locator in sorted(archive.locators("https://api.sejm.gov.pl/eli/acts/%/%")):
            try:
                PLPublicationRef.parse(locator)
            except (TypeError, ValueError):
                continue
            payload = archive.get(locator)
            if payload is None:
                source_residuals.append(
                    PLCheckpointPreambleResidual(
                        locator,
                        "POLAND.CHECKPOINT_PREAMBLE.DETAIL_MISSING",
                        "detail response is absent from the archive",
                    )
                )
                continue
            try:
                metadata.append(parse_poland_act_metadata_bytes(payload))
            except PolandMetadataParseError as exc:
                source_residuals.append(
                    PLCheckpointPreambleResidual(locator, exc.rule_id, exc.reason, exc.snippet)
                )

        index = index_poland_checkpoints(archive, archive_path=str(path))
        source_residuals.extend(
            PLCheckpointPreambleResidual(
                residual.locator,
                residual.rule_id,
                residual.reason,
                residual.snippet,
            )
            for residual in index.residuals
        )
        checkpoints: list[PLConsolidatedCheckpoint] = []
        for candidate in index.candidates:
            attachment = load_poland_checkpoint_attachment(
                archive,
                candidate,
                archive_path=str(path),
            )
            source_residuals.extend(
                PLCheckpointPreambleResidual(
                    residual.locator,
                    residual.rule_id,
                    residual.reason,
                    residual.snippet,
                )
                for residual in attachment.residuals
            )
            if attachment.checkpoint is None:
                source_residuals.append(
                    PLCheckpointPreambleResidual(
                        candidate.notice_publication_id,
                        "POLAND.CHECKPOINT_PREAMBLE.NOT_PARSED",
                        "checkpoint candidate has no parsed notice preamble",
                    )
                )
                continue
            checkpoints.append(attachment.checkpoint)

    report = build_poland_checkpoint_preamble_report(
        metadata,
        checkpoints=checkpoints,
        archive_path=str(path),
    )
    return PLCheckpointPreambleReport(
        archive_path=report.archive_path,
        metadata_count=report.metadata_count,
        checkpoint_count=len(index.candidates),
        rows=report.rows,
        disposition_counts=report.disposition_counts,
        residuals=tuple((*report.residuals, *source_residuals)),
    )


__all__ = [
    "PLAmendmentCompletenessDisposition",
    "PLAmendmentCompletenessReport",
    "PLAmendmentCompletenessResidual",
    "PLAmendmentCompletenessRow",
    "PLCheckpointPreambleDisposition",
    "PLCheckpointPreambleReport",
    "PLCheckpointPreambleResidual",
    "PLCheckpointPreambleRow",
    "POLAND_AMENDMENT_COMPLETENESS_SCHEMA",
    "build_poland_amendment_completeness",
    "build_poland_amendment_completeness_farchive",
    "build_poland_checkpoint_preamble_report",
    "build_poland_checkpoint_preamble_farchive",
]
