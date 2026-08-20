"""Typed, non-authorizing review dispositions for a Japan edge matrix.

The qualification matrix is a deterministic selection of source/PIT edge
rows.  A reviewer must not be able to turn a row into replay authority by
editing a JSON projection, so this module keeps the review decision as a
separate typed carrier bound to the exact matrix projection hash.  Every
retained row receives exactly one decision; omitted corpus rows remain
accounted for by the matrix itself.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Literal
from collections.abc import Mapping

from lawvm.japan.models import content_digest
from lawvm.japan.transition_census import JPQualificationMatrix


JAPAN_QUALIFICATION_REVIEW_RULE_ID = "japan.qualification.review.v1"
JPQualificationDisposition = Literal[
    "unreviewed",
    "source_replayed",
    "checkpoint_seeded",
    "reviewed_reconstruction",
    "observed_only",
    "manual_frontier",
    "oracle_suspect",
    "blocked",
]

_DISPOSITIONS = frozenset(
    {
        "unreviewed",
        "source_replayed",
        "checkpoint_seeded",
        "reviewed_reconstruction",
        "observed_only",
        "manual_frontier",
        "oracle_suspect",
        "blocked",
    }
)


@dataclass(frozen=True, slots=True)
class JPQualificationReviewDecision:
    """One explicit reviewer disposition for one retained matrix row."""

    edge_id: str
    disposition: JPQualificationDisposition
    rationale: str
    reviewer: str
    evidence_ids: tuple[str, ...] = ()
    rule_id: str = JAPAN_QUALIFICATION_REVIEW_RULE_ID

    def __post_init__(self) -> None:
        for name in ("edge_id", "rationale", "reviewer", "rule_id"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPQualificationReviewDecision.{name} must be non-empty text"
                )
        if self.disposition not in _DISPOSITIONS:
            raise ValueError(
                "JPQualificationReviewDecision.disposition is not a supported disposition"
            )
        if self.rule_id != JAPAN_QUALIFICATION_REVIEW_RULE_ID:
            raise ValueError("JPQualificationReviewDecision.rule_id is unsupported")
        evidence_ids = tuple(self.evidence_ids)
        if any(type(item) is not str or not item.strip() for item in evidence_ids):
            raise TypeError(
                "JPQualificationReviewDecision.evidence_ids must contain non-empty text"
            )
        if len(set(evidence_ids)) != len(evidence_ids):
            raise ValueError("JPQualificationReviewDecision.evidence_ids must be unique")
        object.__setattr__(self, "evidence_ids", evidence_ids)

    @property
    def replay_authorized(self) -> bool:
        return False

    def as_dict(self) -> dict[str, object]:
        return {
            "rule_id": self.rule_id,
            "edge_id": self.edge_id,
            "disposition": self.disposition,
            "rationale": self.rationale,
            "reviewer": self.reviewer,
            "evidence_ids": list(self.evidence_ids),
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPQualificationReview:
    """A complete decision account bound to one immutable matrix projection."""

    matrix_projection_hash: str
    matrix_edge_ids: tuple[str, ...]
    decisions: tuple[JPQualificationReviewDecision, ...]
    matrix_row_count: int
    matrix_omitted_edge_count: int
    review_id: str = ""
    rule_id: str = JAPAN_QUALIFICATION_REVIEW_RULE_ID
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if type(self.matrix_projection_hash) is not str or not self.matrix_projection_hash.startswith(
            "sha256:"
        ):
            raise ValueError(
                "JPQualificationReview.matrix_projection_hash must be sha256-prefixed"
            )
        if type(self.matrix_row_count) is not int or self.matrix_row_count < 0:
            raise ValueError("JPQualificationReview.matrix_row_count must be non-negative")
        if (
            type(self.matrix_omitted_edge_count) is not int
            or self.matrix_omitted_edge_count < 0
        ):
            raise ValueError(
                "JPQualificationReview.matrix_omitted_edge_count must be non-negative"
            )
        edge_ids = tuple(self.matrix_edge_ids)
        if any(type(item) is not str or not item.strip() for item in edge_ids):
            raise TypeError("JPQualificationReview.matrix_edge_ids must contain text")
        if len(set(edge_ids)) != len(edge_ids):
            raise ValueError("JPQualificationReview.matrix_edge_ids must be unique")
        if len(edge_ids) != self.matrix_row_count:
            raise ValueError(
                "JPQualificationReview.matrix_edge_ids must account for every row"
            )
        if self.rule_id != JAPAN_QUALIFICATION_REVIEW_RULE_ID:
            raise ValueError("JPQualificationReview.rule_id is unsupported")
        if self.replay_authorized:
            raise ValueError("qualification review is a projection, not replay authority")
        decisions = tuple(self.decisions)
        if not all(isinstance(item, JPQualificationReviewDecision) for item in decisions):
            raise TypeError("JPQualificationReview.decisions must contain typed decisions")
        if len({item.edge_id for item in decisions}) != len(decisions):
            raise ValueError("JPQualificationReview.decisions must have unique edge IDs")
        if len(decisions) != self.matrix_row_count:
            raise ValueError(
                "JPQualificationReview must account for every retained matrix row"
            )
        if {item.edge_id for item in decisions} != set(edge_ids):
            raise ValueError(
                "JPQualificationReview.decisions must match matrix_edge_ids"
            )
        object.__setattr__(self, "matrix_edge_ids", edge_ids)
        object.__setattr__(self, "decisions", tuple(sorted(decisions, key=lambda item: item.edge_id)))
        if self.review_id:
            if not self.review_id.startswith("jp:qualification-review:"):
                raise ValueError("JPQualificationReview.review_id has unsupported shape")
            if self.review_id != self._derived_review_id():
                raise ValueError("JPQualificationReview.review_id does not match decisions")
        else:
            object.__setattr__(self, "review_id", self._derived_review_id())

    @classmethod
    def from_matrix(
        cls,
        matrix: JPQualificationMatrix,
        decisions: tuple[JPQualificationReviewDecision, ...],
    ) -> "JPQualificationReview":
        """Bind decisions to the exact matrix hash and retained edge universe."""

        if not isinstance(matrix, JPQualificationMatrix):
            raise TypeError("JPQualificationReview.from_matrix requires a typed matrix")
        typed_decisions = tuple(decisions)
        row_ids = {row.edge_id for row in matrix.rows}
        decision_ids = {item.edge_id for item in typed_decisions}
        if decision_ids != row_ids:
            missing = sorted(row_ids - decision_ids)
            extra = sorted(decision_ids - row_ids)
            raise ValueError(
                "qualification review decision universe disagrees with matrix "
                f"(missing={missing!r}, extra={extra!r})"
            )
        projection_hash = matrix.as_dict()["projection_hash"]
        if type(projection_hash) is not str:
            raise TypeError("matrix projection hash must be text")
        return cls(
            matrix_projection_hash=projection_hash,
            matrix_edge_ids=tuple(row.edge_id for row in matrix.rows),
            decisions=typed_decisions,
            matrix_row_count=len(matrix.rows),
            matrix_omitted_edge_count=matrix.omitted_edge_count,
        )

    @property
    def complete(self) -> bool:
        """Whether every retained row has a substantive disposition."""

        return all(item.disposition != "unreviewed" for item in self.decisions)

    @property
    def disposition_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.decisions:
            counts[item.disposition] = counts.get(item.disposition, 0) + 1
        return counts

    def _payload_without_digest(self) -> dict[str, object]:
        return {
            "schema_version": self.rule_id,
            "matrix_projection_hash": self.matrix_projection_hash,
            "matrix_edge_ids": list(self.matrix_edge_ids),
            "matrix_row_count": self.matrix_row_count,
            "matrix_omitted_edge_count": self.matrix_omitted_edge_count,
            "decisions": [item.as_dict() for item in self.decisions],
            "complete": self.complete,
            "disposition_counts": self.disposition_counts,
            "replay_authorized": self.replay_authorized,
        }

    def _derived_review_id(self) -> str:
        digest = hashlib.sha256(_canonical_bytes(self._payload_without_digest())).hexdigest()
        return f"jp:qualification-review:{digest}"

    def as_dict(self) -> dict[str, object]:
        payload = self._payload_without_digest()
        payload.update(
            {
                "review_id": self.review_id,
                "artifact_digest": "sha256:" + hashlib.sha256(
                    _canonical_bytes(payload)
                ).hexdigest(),
            }
        )
        return payload


@dataclass(frozen=True, slots=True)
class JPQualificationReviewExport:
    """Byte receipt for a deterministic review projection."""

    output_path: str
    review_id: str
    artifact_digest: str
    content_digest: str
    byte_count: int
    row_count: int
    complete: bool
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name in (
            "output_path",
            "review_id",
            "artifact_digest",
            "content_digest",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"JPQualificationReviewExport.{name} must be non-empty text")
        if type(self.byte_count) is not int or self.byte_count < 0:
            raise ValueError("JPQualificationReviewExport.byte_count must be non-negative")
        if type(self.row_count) is not int or self.row_count < 0:
            raise ValueError("JPQualificationReviewExport.row_count must be non-negative")
        if self.replay_authorized:
            raise ValueError("qualification review exports are not replay authority")

    def as_dict(self) -> dict[str, object]:
        return {
            "output_path": self.output_path,
            "review_id": self.review_id,
            "artifact_digest": self.artifact_digest,
            "content_digest": self.content_digest,
            "byte_count": self.byte_count,
            "row_count": self.row_count,
            "complete": self.complete,
            "replay_authorized": self.replay_authorized,
        }


def write_japan_qualification_review(
    review: JPQualificationReview, output_path: Path
) -> JPQualificationReviewExport:
    """Write a canonical UTF-8 review projection and return its byte receipt."""

    if not isinstance(review, JPQualificationReview):
        raise TypeError("write_japan_qualification_review requires JPQualificationReview")
    encoded = _canonical_bytes(review.as_dict()) + b"\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(encoded)
    payload = review.as_dict()
    return JPQualificationReviewExport(
        output_path=str(output_path),
        review_id=review.review_id,
        artifact_digest=str(payload["artifact_digest"]),
        content_digest=content_digest(encoded),
        byte_count=len(encoded),
        row_count=review.matrix_row_count,
        complete=review.complete,
    )


def _canonical_bytes(payload: Mapping[str, object]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


__all__ = [
    "JAPAN_QUALIFICATION_REVIEW_RULE_ID",
    "JPQualificationDisposition",
    "JPQualificationReview",
    "JPQualificationReviewDecision",
    "JPQualificationReviewExport",
    "write_japan_qualification_review",
]
