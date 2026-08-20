"""Read-only dossier projections for the two FI timeline adjudication rows.

The fixture rows classify replay-vs-oracle disagreements; they do not resolve
the disagreement and never become a timeline, currentness, or replay input.
This module owns only the exact row crosswalk and its reviewer handoff fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
import json
from pathlib import Path
from typing import Final
from collections.abc import Mapping

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash, set_root


FI_TIMELINE_DOSSIER_RULE_ID: Final[str] = "fi.timeline.adjudication.dossier.v1"
FI_TIMELINE_FIXTURE_SCHEMA: Final[str] = "lawvm.fi.timeline_adjudication.v1"
FI_TIMELINE_REVIEW_OWNER: Final[str] = "fi-timeline-adjudication-review"


class FiTimelineDossierDisposition(StrEnum):
    ORACLE_SUSPECT = "oracle_suspect"


class FiTimelineDossierReviewStatus(StrEnum):
    PENDING_REVIEW = "pending_reviewer"


def _required_text(row: Mapping[str, object], key: str) -> str:
    value = row.get(key)
    if type(value) is not str or not value.strip():
        raise ValueError(f"timeline adjudication row requires non-empty {key}")
    return value.strip()


def _sha256_witness(value: str, key: str) -> str:
    digest = value.removeprefix("sha256:")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"timeline adjudication {key} must be a sha256 witness")
    return "sha256:" + digest


def _iso_date(value: str, key: str) -> str:
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"timeline adjudication {key} must be an ISO date") from exc
    return value


@dataclass(frozen=True, slots=True)
class FiTimelineAdjudicationDossier:
    statute_id: str
    oracle_locator: str
    oracle_version: str
    oracle_cutoff: str
    oracle_manifestation_sha256: str
    amendment_id: str
    amendment_effective: str
    classification: FiTimelineDossierDisposition
    subclassification: str
    witness_test: str
    replay_witness: str
    oracle_witness: str
    review_status: FiTimelineDossierReviewStatus = FiTimelineDossierReviewStatus.PENDING_REVIEW
    review_owner: str = FI_TIMELINE_REVIEW_OWNER
    proposed_disposition: str = "retain_replay_classify_oracle_suspect"
    currentness_status: str = "not_computed"
    legal_effect_status: str = "not_computed"
    operation_root: str = "not_computed"
    receipt_root: str = "not_computed"
    timeline_root: str = "not_computed"
    finding_root: str = "not_computed"

    authorizes_mutation: bool = False
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for key in (
            "statute_id",
            "oracle_locator",
            "oracle_version",
            "amendment_id",
            "subclassification",
            "witness_test",
            "replay_witness",
            "oracle_witness",
            "review_owner",
            "proposed_disposition",
        ):
            value = getattr(self, key)
            if type(value) is not str or not value.strip():
                raise ValueError(f"timeline adjudication {key} must be non-empty")
        _iso_date(self.oracle_cutoff, "oracle_cutoff")
        _iso_date(self.amendment_effective, "amendment_effective")
        object.__setattr__(
            self,
            "oracle_manifestation_sha256",
            _sha256_witness(self.oracle_manifestation_sha256, "oracle_manifestation_sha256"),
        )
        if not isinstance(self.classification, FiTimelineDossierDisposition):
            raise TypeError("classification must be FiTimelineDossierDisposition")
        if self.classification is not FiTimelineDossierDisposition.ORACLE_SUSPECT:
            raise ValueError("the GB6 fixture currently admits only oracle_suspect rows")
        if not isinstance(self.review_status, FiTimelineDossierReviewStatus):
            raise TypeError("review_status must be FiTimelineDossierReviewStatus")
        for key in (
            "currentness_status",
            "legal_effect_status",
            "operation_root",
            "receipt_root",
            "timeline_root",
            "finding_root",
        ):
            if getattr(self, key) != "not_computed":
                raise ValueError(f"GB6 dossier {key} must remain not_computed")
        if type(self.authorizes_mutation) is not bool or type(self.replay_authorized) is not bool:
            raise TypeError("GB6 authority flags must be bool")
        if self.authorizes_mutation or self.replay_authorized:
            raise ValueError("GB6 dossiers are evidence-only")

    @property
    def dossier_id(self) -> str:
        return leaf_hash(FI_TIMELINE_DOSSIER_RULE_ID, self._body())

    @property
    def valid(self) -> bool:
        return (
            self.dossier_id == leaf_hash(FI_TIMELINE_DOSSIER_RULE_ID, self._body())
            and self.classification is FiTimelineDossierDisposition.ORACLE_SUSPECT
            and self.review_status is FiTimelineDossierReviewStatus.PENDING_REVIEW
            and not self.authorizes_mutation
            and not self.replay_authorized
        )

    def _body(self) -> dict[str, JsonValue]:
        return {
            "schema": FI_TIMELINE_DOSSIER_RULE_ID,
            "statute_id": self.statute_id,
            "oracle_locator": self.oracle_locator,
            "oracle_version": self.oracle_version,
            "oracle_cutoff": self.oracle_cutoff,
            "oracle_manifestation_sha256": self.oracle_manifestation_sha256,
            "amendment_id": self.amendment_id,
            "amendment_effective": self.amendment_effective,
            "classification": self.classification.value,
            "subclassification": self.subclassification,
            "witness_test": self.witness_test,
            "replay_witness": self.replay_witness,
            "oracle_witness": self.oracle_witness,
            "review_status": self.review_status.value,
            "review_owner": self.review_owner,
            "proposed_disposition": self.proposed_disposition,
            "currentness_status": self.currentness_status,
            "legal_effect_status": self.legal_effect_status,
            "operation_root": self.operation_root,
            "receipt_root": self.receipt_root,
            "timeline_root": self.timeline_root,
            "finding_root": self.finding_root,
            "authorizes_mutation": False,
            "replay_authorized": False,
        }

    def to_canonical_dict(self) -> dict[str, JsonValue]:
        return {**self._body(), "dossier_id": self.dossier_id}

    @classmethod
    def from_fixture_row(cls, row: Mapping[str, object]) -> "FiTimelineAdjudicationDossier":
        if not isinstance(row, Mapping):
            raise TypeError("timeline adjudication row must be a mapping")
        expected = {
            "statute_id",
            "oracle_locator",
            "oracle_version",
            "oracle_cutoff",
            "oracle_manifestation_sha256",
            "amendment_id",
            "amendment_effective",
            "classification",
            "subclassification",
            "witness_test",
            "replay_witness",
            "oracle_witness",
        }
        unknown = sorted(set(row) - expected)
        if unknown:
            raise ValueError("timeline adjudication row has unknown fields: " + ", ".join(unknown))
        classification = _required_text(row, "classification")
        try:
            disposition = FiTimelineDossierDisposition(classification)
        except ValueError as exc:
            raise ValueError(f"unsupported timeline adjudication classification: {classification}") from exc
        return cls(
            statute_id=_required_text(row, "statute_id"),
            oracle_locator=_required_text(row, "oracle_locator"),
            oracle_version=_required_text(row, "oracle_version"),
            oracle_cutoff=_required_text(row, "oracle_cutoff"),
            oracle_manifestation_sha256=_required_text(row, "oracle_manifestation_sha256"),
            amendment_id=_required_text(row, "amendment_id"),
            amendment_effective=_required_text(row, "amendment_effective"),
            classification=disposition,
            subclassification=_required_text(row, "subclassification"),
            witness_test=_required_text(row, "witness_test"),
            replay_witness=_required_text(row, "replay_witness"),
            oracle_witness=_required_text(row, "oracle_witness"),
        )


def build_fi_timeline_adjudication_dossiers(
    rows: tuple[Mapping[str, object], ...] | list[Mapping[str, object]],
) -> tuple[FiTimelineAdjudicationDossier, ...]:
    """Build an ordered, duplicate-free read-only dossier population."""

    if type(rows) not in (tuple, list):
        raise TypeError("timeline adjudication rows must be a tuple or list")
    dossiers = tuple(FiTimelineAdjudicationDossier.from_fixture_row(row) for row in rows)
    if len({item.statute_id for item in dossiers}) != len(dossiers):
        raise ValueError("timeline adjudication dossier population contains duplicate statute ids")
    return tuple(sorted(dossiers, key=lambda item: item.statute_id))


def load_fi_timeline_adjudication_dossiers(
    path: str | Path,
) -> tuple[FiTimelineAdjudicationDossier, ...]:
    """Load the committed fixture without changing it or granting authority."""

    fixture_path = Path(path)
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    if type(payload) is not dict or payload.get("schema") != FI_TIMELINE_FIXTURE_SCHEMA:
        raise ValueError("unexpected FI timeline adjudication fixture schema")
    rows = payload.get("rows")
    if type(rows) is not list:
        raise ValueError("FI timeline adjudication fixture rows must be a list")
    return build_fi_timeline_adjudication_dossiers(tuple(rows))


def fi_timeline_adjudication_dossiers_root(
    dossiers: tuple[FiTimelineAdjudicationDossier, ...] | list[FiTimelineAdjudicationDossier],
) -> str:
    if type(dossiers) not in (tuple, list) or any(
        type(item) is not FiTimelineAdjudicationDossier for item in dossiers
    ):
        raise TypeError("dossiers must contain exact FiTimelineAdjudicationDossier values")
    return set_root("fi_timeline_adjudication_dossier", (item.dossier_id for item in dossiers))


__all__ = [
    "FI_TIMELINE_DOSSIER_RULE_ID",
    "FI_TIMELINE_FIXTURE_SCHEMA",
    "FI_TIMELINE_REVIEW_OWNER",
    "FiTimelineAdjudicationDossier",
    "FiTimelineDossierDisposition",
    "FiTimelineDossierReviewStatus",
    "build_fi_timeline_adjudication_dossiers",
    "fi_timeline_adjudication_dossiers_root",
    "load_fi_timeline_adjudication_dossiers",
]
