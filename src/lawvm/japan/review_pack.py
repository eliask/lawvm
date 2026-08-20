"""Stable, non-authorizing Japan qualification/review-pack exports.

The qualification matrix and individual dossier certificate leaves are useful
review products, but neither is a legal-state input.  This module packages
those typed projections into one deterministic artifact so a review packet can
be committed, copied, and re-derived without turning serialization into replay
authority.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import ClassVar
from collections.abc import Sequence

from lawvm.japan.dossier import (
    JPDossierCertificateLeaf,
    JPTransitionDossier,
    build_certificate_leaf,
)
from lawvm.japan.models import content_digest
from lawvm.japan.transition_census import JPQualificationMatrix


def _canonical_bytes(payload: dict[str, object]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


@dataclass(frozen=True, slots=True)
class JPQualificationReviewPack:
    """A deterministic review projection derived from typed objects.

    ``certificate_leaves`` may be loaded from an already committed dossier
    review step, while :meth:`from_dossiers` derives the same carrier directly
    from typed dossiers.  The pack deliberately records no execution
    capability and cannot be used as a replay admission object.
    """

    matrix: JPQualificationMatrix
    certificate_leaves: tuple[JPDossierCertificateLeaf, ...] = ()
    schema_version: ClassVar[str] = "lawvm.japan.qualification_review_pack.v1"
    replay_authorized: ClassVar[bool] = False
    portable_execution_authorization: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if not isinstance(self.matrix, JPQualificationMatrix):
            raise TypeError("JPQualificationReviewPack.matrix must be typed")
        leaves = tuple(self.certificate_leaves)
        if not all(isinstance(item, JPDossierCertificateLeaf) for item in leaves):
            raise TypeError(
                "JPQualificationReviewPack.certificate_leaves must contain typed leaves"
            )
        if len({item.certificate_id for item in leaves}) != len(leaves):
            raise ValueError("review-pack certificate IDs must be unique")
        matrix_edge_ids = {row.edge_id for row in self.matrix.rows}
        if any(item.edge_id not in matrix_edge_ids for item in leaves):
            raise ValueError(
                "review-pack certificate leaf must reference a retained matrix edge"
            )
        object.__setattr__(
            self,
            "certificate_leaves",
            tuple(sorted(leaves, key=lambda item: (item.edge_id, item.certificate_id))),
        )

    @classmethod
    def from_dossiers(
        cls,
        matrix: JPQualificationMatrix,
        dossiers: Sequence[JPTransitionDossier],
    ) -> "JPQualificationReviewPack":
        """Derive leaves from dossiers owned by the dossier phase."""

        typed_dossiers = tuple(dossiers)
        if not all(isinstance(item, JPTransitionDossier) for item in typed_dossiers):
            raise TypeError("review-pack dossiers must contain JPTransitionDossier")
        return cls(
            matrix=matrix,
            certificate_leaves=tuple(build_certificate_leaf(item) for item in typed_dossiers),
        )

    @property
    def row_count(self) -> int:
        return len(self.matrix.rows)

    @property
    def dossier_count(self) -> int:
        return len(self.certificate_leaves)

    def _payload_without_digest(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "matrix": self.matrix.as_dict(),
            "certificate_leaves": [
                leaf.as_dict() for leaf in self.certificate_leaves
            ],
            "replay_authorized": self.replay_authorized,
            "portable_execution_authorization": self.portable_execution_authorization,
        }

    @property
    def artifact_digest(self) -> str:
        """Content commitment over the typed review projection."""

        return "sha256:" + hashlib.sha256(
            _canonical_bytes(self._payload_without_digest())
        ).hexdigest()

    @property
    def artifact_id(self) -> str:
        return f"jp:qualification-review-pack:{self.artifact_digest[7:]}"

    def as_dict(self) -> dict[str, object]:
        payload = self._payload_without_digest()
        payload["artifact_id"] = self.artifact_id
        payload["artifact_digest"] = self.artifact_digest
        return payload


@dataclass(frozen=True, slots=True)
class JPQualificationReviewPackExport:
    """Receipt for one deterministic review-pack projection file."""

    output_path: str
    schema_version: str
    artifact_id: str
    artifact_digest: str
    content_digest: str
    byte_count: int
    row_count: int
    dossier_count: int
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        for name in (
            "output_path",
            "schema_version",
            "artifact_id",
            "artifact_digest",
            "content_digest",
        ):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(
                    f"JPQualificationReviewPackExport.{name} must be non-empty text"
                )
        if self.schema_version != JPQualificationReviewPack.schema_version:
            raise ValueError("unsupported Japan review-pack schema version")
        if not self.artifact_digest.startswith("sha256:"):
            raise ValueError("review-pack artifact_digest must be sha256-prefixed")
        for name in ("byte_count", "row_count", "dossier_count"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"review-pack {name} must be non-negative")
        if self.replay_authorized:
            raise ValueError("review-pack exports are projections, not replay authority")

    def as_dict(self) -> dict[str, object]:
        return {
            "output_path": self.output_path,
            "schema_version": self.schema_version,
            "artifact_id": self.artifact_id,
            "artifact_digest": self.artifact_digest,
            "content_digest": self.content_digest,
            "byte_count": self.byte_count,
            "row_count": self.row_count,
            "dossier_count": self.dossier_count,
            "replay_authorized": self.replay_authorized,
        }


def write_japan_qualification_review_pack(
    pack: JPQualificationReviewPack, output_path: Path
) -> JPQualificationReviewPackExport:
    """Write a canonical UTF-8 review pack and return its byte receipt."""

    if not isinstance(pack, JPQualificationReviewPack):
        raise TypeError(
            "write_japan_qualification_review_pack requires JPQualificationReviewPack"
        )
    encoded = _canonical_bytes(pack.as_dict()) + b"\n"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(encoded)
    return JPQualificationReviewPackExport(
        output_path=str(output_path),
        schema_version=pack.schema_version,
        artifact_id=pack.artifact_id,
        artifact_digest=pack.artifact_digest,
        content_digest=content_digest(encoded),
        byte_count=len(encoded),
        row_count=pack.row_count,
        dossier_count=pack.dossier_count,
    )


__all__ = [
    "JPQualificationReviewPack",
    "JPQualificationReviewPackExport",
    "write_japan_qualification_review_pack",
]
