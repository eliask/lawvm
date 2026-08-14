"""Observation-only qualification matrix for the canonical Japan parser.

The parser's accepted clauses and typed residual counts are the only inputs to
this projection.  It deliberately does not inspect surface text, choose a
target, or grant replay authority.  A family row therefore answers the narrow
engineering question "what did the parser own versus retain as residual for
this manifestation?"; it is not a legal-family certification.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import ClassVar, Literal

from lawvm.japan.amendment_ast import JPAmendmentParse
from lawvm.japan.amendment_parser import ALL_JAPAN_AMENDMENT_FAMILIES

__all__ = [
    "JPFamilyQualificationMatrix",
    "JPFamilyQualificationRow",
    "JPFamilyQualificationStatus",
    "JAPAN_FAMILY_QUALIFICATION_RULE_ID",
    "build_japan_family_qualification_matrix",
]


JAPAN_FAMILY_QUALIFICATION_RULE_ID = "japan.parser.family_qualification.v1"
JPFamilyQualificationStatus = Literal[
    "unobserved",
    "qualified",
    "partial",
    "blocked",
]


@dataclass(frozen=True, slots=True)
class JPFamilyQualificationRow:
    """One parser-family disposition for one source manifestation."""

    manifestation_id: str
    family: str
    accepted_count: int
    residual_count: int
    accepted_clause_ids: tuple[str, ...]
    status: JPFamilyQualificationStatus
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        for name in ("manifestation_id", "family"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if type(self.accepted_count) is not int or self.accepted_count < 0:
            raise ValueError("accepted_count must be non-negative")
        if type(self.residual_count) is not int or self.residual_count < 0:
            raise ValueError("residual_count must be non-negative")
        object.__setattr__(self, "accepted_clause_ids", tuple(self.accepted_clause_ids))
        if len(self.accepted_clause_ids) != self.accepted_count:
            raise ValueError("accepted_clause_ids must account for accepted_count")
        if any(type(item) is not str or not item.strip() for item in self.accepted_clause_ids):
            raise TypeError("accepted_clause_ids must contain non-empty text")
        if len(set(self.accepted_clause_ids)) != len(self.accepted_clause_ids):
            raise ValueError("accepted_clause_ids must be unique")
        expected: JPFamilyQualificationStatus
        if self.accepted_count == 0 and self.residual_count == 0:
            expected = "unobserved"
        elif self.residual_count == 0:
            expected = "qualified"
        elif self.accepted_count == 0:
            expected = "blocked"
        else:
            expected = "partial"
        if self.status != expected:
            raise ValueError("status does not agree with family counts")

    def as_dict(self) -> dict[str, object]:
        return {
            "manifestation_id": self.manifestation_id,
            "family": self.family,
            "accepted_count": self.accepted_count,
            "residual_count": self.residual_count,
            "accepted_clause_ids": list(self.accepted_clause_ids),
            "status": self.status,
            "replay_authorized": self.replay_authorized,
        }


@dataclass(frozen=True, slots=True)
class JPFamilyQualificationMatrix:
    """Total family account derived from one canonical parser result."""

    manifestation_id: str
    rows: tuple[JPFamilyQualificationRow, ...]
    scanned_candidates: int
    accepted_candidates: int
    residual_candidates: int
    unclassified_candidates: int
    residual_kinds: tuple[tuple[str, int], ...]
    rule_id: str = JAPAN_FAMILY_QUALIFICATION_RULE_ID
    replay_authorized: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if type(self.manifestation_id) is not str or not self.manifestation_id.strip():
            raise ValueError("manifestation_id must be non-empty text")
        object.__setattr__(self, "rows", tuple(self.rows))
        if not all(isinstance(row, JPFamilyQualificationRow) for row in self.rows):
            raise TypeError("rows must contain JPFamilyQualificationRow values")
        if len({row.family for row in self.rows}) != len(self.rows):
            raise ValueError("rows must contain one row per family")
        for name in (
            "scanned_candidates",
            "accepted_candidates",
            "residual_candidates",
            "unclassified_candidates",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be non-negative")
        if self.accepted_candidates != sum(row.accepted_count for row in self.rows):
            raise ValueError("accepted_candidates must account for family rows")
        if self.residual_candidates != sum(row.residual_count for row in self.rows):
            raise ValueError("residual_candidates must account for family rows")
        if self.scanned_candidates != (
            self.accepted_candidates
            + self.residual_candidates
            + self.unclassified_candidates
        ):
            raise ValueError("candidate counts must conserve the parser scan")
        object.__setattr__(self, "residual_kinds", tuple(self.residual_kinds))
        if any(
            type(kind) is not str
            or not kind.strip()
            or type(count) is not int
            or count < 0
            for kind, count in self.residual_kinds
        ):
            raise TypeError("residual_kinds must contain non-negative (kind, count) pairs")
        if len({kind for kind, _count in self.residual_kinds}) != len(self.residual_kinds):
            raise ValueError("residual_kinds must contain unique kinds")
        if self.rule_id != JAPAN_FAMILY_QUALIFICATION_RULE_ID:
            raise ValueError("rule_id is not caller-selectable")

    @property
    def qualified(self) -> bool:
        """Whether every scanned candidate is owned by a named family row."""

        return self.unclassified_candidates == 0 and self.residual_candidates == 0

    def as_dict(self) -> dict[str, object]:
        return {
            "schema_version": "lawvm.japan.family_qualification.v1",
            "rule_id": self.rule_id,
            "manifestation_id": self.manifestation_id,
            "scanned_candidates": self.scanned_candidates,
            "accepted_candidates": self.accepted_candidates,
            "residual_candidates": self.residual_candidates,
            "unclassified_candidates": self.unclassified_candidates,
            "residual_kinds": {
                kind: count for kind, count in self.residual_kinds
            },
            "qualified": self.qualified,
            "rows": [row.as_dict() for row in self.rows],
            "replay_authorized": self.replay_authorized,
        }


def build_japan_family_qualification_matrix(
    parsed: JPAmendmentParse,
    *,
    families: tuple[str, ...] = tuple(sorted(ALL_JAPAN_AMENDMENT_FAMILIES)),
    residual_kinds: tuple[str, ...] = (),
) -> JPFamilyQualificationMatrix:
    """Build a deterministic family account from typed parser output.

    ``family_residual_counts`` is emitted by the canonical recognizer.  If a
    caller supplies an older/manual parse without those counts, the resulting
    unclassified total is retained and the matrix remains non-qualified.
    """

    if not isinstance(parsed, JPAmendmentParse):
        raise TypeError("parsed must be JPAmendmentParse")
    if type(families) is not tuple or not families:
        raise ValueError("families must be a non-empty tuple")
    if any(type(family) is not str or not family.strip() for family in families):
        raise TypeError("families must contain non-empty text")
    if len(set(families)) != len(families):
        raise ValueError("families must be unique")
    if type(residual_kinds) is not tuple or any(
        type(kind) is not str or not kind.strip() for kind in residual_kinds
    ):
        raise TypeError("residual_kinds must contain non-empty text")
    accepted = dict(parsed.family_counts)
    residual = dict(parsed.family_residual_counts)
    accepted_ids: dict[str, list[str]] = {family: [] for family in families}
    for clause in parsed.clauses:
        accepted_ids.setdefault(clause.family, []).append(clause.clause_id)
    all_families = tuple(dict.fromkeys((*families, *accepted.keys(), *residual.keys())))
    rows = tuple(
        JPFamilyQualificationRow(
            manifestation_id=parsed.manifestation_id,
            family=family,
            accepted_count=len(accepted_ids.get(family, ())),
            residual_count=residual.get(family, 0),
            accepted_clause_ids=tuple(accepted_ids.get(family, ())),
            status=(
                "unobserved"
                if not accepted_ids.get(family) and residual.get(family, 0) == 0
                else "qualified"
                if residual.get(family, 0) == 0
                else "blocked"
                if not accepted_ids.get(family)
                else "partial"
            ),
        )
        for family in all_families
    )
    accepted_total = sum(len(accepted_ids.get(family, ())) for family in all_families)
    residual_total = sum(residual.values())
    unclassified = parsed.scanned_candidates - accepted_total - residual_total
    if unclassified < 0:
        raise ValueError("family account exceeds parser scanned candidate count")
    return JPFamilyQualificationMatrix(
        manifestation_id=parsed.manifestation_id,
        rows=rows,
        scanned_candidates=parsed.scanned_candidates,
        accepted_candidates=accepted_total,
        residual_candidates=residual_total,
        unclassified_candidates=unclassified,
        residual_kinds=tuple(sorted(Counter(residual_kinds).items())),
    )
