"""Reproducible, evidence-only tallies for FI–SV semantic-event sidecars.

The saved semantic-event JSONL is the producer-owned comparison account.  This
module projects that account into the categories used by the earlier external
consult/"gestalt" review without reading source prose, selecting targets, or
changing a score.  Category counts intentionally overlap: one event can be a
one-sided unit and also use sequence alignment, so the conservation check is
against the event-kind total, not the sum of category counts.

The JSONL reader is a projection boundary.  It accepts only the fields needed
for accounting, validates them explicitly, and preserves multiplicity and
identity collisions instead of treating a row ordinal as identity.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from collections.abc import Collection
from collections.abc import Iterable, Mapping, Sequence

from lawvm.core.bench_diff_events import BenchSemanticDiffEventRow
from lawvm.contracts import WireValue


FI_SV_EVENT_TALLY_SCHEMA = "fi_sv.external_diff_tally.v1"
FI_SV_EVENT_TALLY_RULE_ID = "fi.sv.external_diff_tally.v1"

_ONE_SIDED_KINDS = frozenset({"unit_missing_left", "unit_missing_right"})
_WORDING_KINDS = frozenset(
    {
        "wording_text_changed",
        "heading_text_changed",
        "intro_text_changed",
        "wrapup_text_changed",
    }
)
_REPEAL_SHELL_KINDS = frozenset({"editorial_repeal_notice", "empty_oracle_shell"})
_ALIGNMENT_FALLBACK_BASES = frozenset(
    {"ordinal_fallback", "sequence_alignment", "content_anchor"}
)


class FiSvEventTallyInputError(ValueError):
    """A malformed saved semantic-event projection cannot be tallied."""


@dataclass(frozen=True, slots=True)
class FiSvEventTallyRow:
    """The typed subset of one persisted semantic-event row used by tallying."""

    work_id: str
    language: str
    kind: str
    match_basis: str
    comparison_disposition: str
    attribution_causes: tuple[str, ...]
    source_pathology_codes: tuple[str, ...]
    candidate_rule_ids: tuple[str, ...]
    raw_edit_mass: int
    cnf_edit_mass: int
    event_multiplicity: int
    identity_collision: bool

    def __post_init__(self) -> None:
        for field_name, value in (
            ("work_id", self.work_id),
            ("language", self.language),
            ("kind", self.kind),
            ("match_basis", self.match_basis),
            ("comparison_disposition", self.comparison_disposition),
        ):
            if type(value) is not str or not value.strip():
                raise ValueError(f"{field_name} must be non-empty text")
        for field_name, value in (
            ("attribution_causes", self.attribution_causes),
            ("source_pathology_codes", self.source_pathology_codes),
            ("candidate_rule_ids", self.candidate_rule_ids),
        ):
            if type(value) is not tuple or any(
                type(item) is not str or not item.strip() for item in value
            ):
                raise TypeError(f"{field_name} must be a tuple of non-empty strings")
        for field_name, value in (
            ("raw_edit_mass", self.raw_edit_mass),
            ("cnf_edit_mass", self.cnf_edit_mass),
        ):
            if type(value) is not int or value < 0:
                raise ValueError(f"{field_name} must be a non-negative integer")
        if type(self.event_multiplicity) is not int or self.event_multiplicity < 1:
            raise ValueError("event_multiplicity must be a positive integer")
        if type(self.identity_collision) is not bool:
            raise TypeError("identity_collision must be boolean")

    @classmethod
    def from_projection(
        cls,
        payload: Mapping[str, object],
        *,
        line_number: int,
    ) -> "FiSvEventTallyRow":
        """Validate and project one JSONL row at the evidence boundary."""

        def text(name: str, *, required: bool = True) -> str:
            value = payload.get(name)
            if type(value) is not str or (required and not value.strip()):
                requirement = "non-empty " if required else ""
                raise FiSvEventTallyInputError(
                    f"line {line_number}: {name} must be {requirement}text"
                )
            return value

        def nonnegative_int(name: str, default: int = 0) -> int:
            value = payload.get(name, default)
            if type(value) is not int or value < 0:
                raise FiSvEventTallyInputError(
                    f"line {line_number}: {name} must be a non-negative integer"
                )
            return value

        def positive_int(name: str, default: int = 1) -> int:
            value = payload.get(name, default)
            if type(value) is not int or value < 1:
                raise FiSvEventTallyInputError(
                    f"line {line_number}: {name} must be a positive integer"
                )
            return value

        def strings(name: str) -> tuple[str, ...]:
            if name not in payload:
                return ()
            value = payload[name]
            if not isinstance(value, list):
                raise FiSvEventTallyInputError(
                    f"line {line_number}: {name} must be a JSON array"
                )
            result: list[str] = []
            for item in value:
                if type(item) is not str or not item.strip():
                    raise FiSvEventTallyInputError(
                        f"line {line_number}: {name} must contain non-empty text"
                    )
                result.append(item)
            return tuple(result)

        collision = payload.get("identity_collision", False)
        if type(collision) is not bool:
            raise FiSvEventTallyInputError(
                f"line {line_number}: identity_collision must be boolean"
            )
        return cls(
            work_id=text("work_id"),
            language=text("language"),
            kind=text("kind"),
            match_basis=text("match_basis"),
            comparison_disposition=text("comparison_disposition"),
            attribution_causes=strings("attribution_causes"),
            source_pathology_codes=strings("source_pathology_codes"),
            candidate_rule_ids=strings("candidate_rule_ids"),
            raw_edit_mass=nonnegative_int("raw_edit_mass"),
            cnf_edit_mass=nonnegative_int("cnf_edit_mass"),
            event_multiplicity=positive_int("event_multiplicity"),
            identity_collision=collision,
        )

    @classmethod
    def from_event_row(cls, row: BenchSemanticDiffEventRow) -> "FiSvEventTallyRow":
        """Project an in-memory producer row without serializing it first."""

        return cls(
            work_id=row.work_id,
            language=row.language,
            kind=row.kind,
            match_basis=row.match_basis,
            comparison_disposition=row.comparison_disposition,
            attribution_causes=row.attribution_causes,
            source_pathology_codes=row.source_pathology_codes,
            candidate_rule_ids=row.candidate_rule_ids,
            raw_edit_mass=row.raw_edit_mass or 0,
            cnf_edit_mass=row.cnf_edit_mass or 0,
            event_multiplicity=row.event_multiplicity,
            identity_collision=row.identity_collision,
        )


@dataclass(frozen=True, slots=True)
class FiSvTallyCount:
    """One weighted tally cell; ``count`` includes event multiplicity."""

    key: str
    count: int
    raw_edit_mass: int
    cnf_edit_mass: int
    work_count: int

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "key": self.key,
            "count": self.count,
            "raw_edit_mass": self.raw_edit_mass,
            "cnf_edit_mass": self.cnf_edit_mass,
            "work_count": self.work_count,
        }


@dataclass(frozen=True, slots=True)
class FiSvExternalDiffTally:
    """Complete evidence-plane tally for one sidecar universe."""

    language: str
    row_count: int
    weighted_event_count: int
    work_count: int
    duplicate_observation_mass: int
    identity_collision_row_count: int
    event_kinds: tuple[FiSvTallyCount, ...]
    comparison_dispositions: tuple[FiSvTallyCount, ...]
    match_bases: tuple[FiSvTallyCount, ...]
    attribution_causes: tuple[FiSvTallyCount, ...]
    source_pathologies: tuple[FiSvTallyCount, ...]
    candidate_rules: tuple[FiSvTallyCount, ...]
    consult_categories: tuple[FiSvTallyCount, ...]
    unrepresented_consult_categories: tuple[str, ...]
    rule_id: str = FI_SV_EVENT_TALLY_RULE_ID
    schema: str = FI_SV_EVENT_TALLY_SCHEMA
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if self.language.strip() == "":
            raise ValueError("language must be non-empty")
        for name in ("row_count", "weighted_event_count", "work_count", "duplicate_observation_mass", "identity_collision_row_count"):
            if type(getattr(self, name)) is not int or getattr(self, name) < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.row_count > self.weighted_event_count:
            raise ValueError("row_count cannot exceed weighted_event_count")
        if self.replay_authorized:
            raise ValueError("external diff tallies are never replay-authorized")

    def to_dict(self) -> dict[str, WireValue]:
        return {
            "schema": self.schema,
            "rule_id": self.rule_id,
            "language": self.language,
            "row_count": self.row_count,
            "weighted_event_count": self.weighted_event_count,
            "work_count": self.work_count,
            "duplicate_observation_mass": self.duplicate_observation_mass,
            "identity_collision_row_count": self.identity_collision_row_count,
            "event_kinds": [item.to_dict() for item in self.event_kinds],
            "comparison_dispositions": [item.to_dict() for item in self.comparison_dispositions],
            "match_bases": [item.to_dict() for item in self.match_bases],
            "attribution_causes": [item.to_dict() for item in self.attribution_causes],
            "source_pathologies": [item.to_dict() for item in self.source_pathologies],
            "candidate_rules": [item.to_dict() for item in self.candidate_rules],
            "consult_categories": [item.to_dict() for item in self.consult_categories],
            "unrepresented_consult_categories": list(self.unrepresented_consult_categories),
            "replay_authorized": self.replay_authorized,
        }


@dataclass(slots=True)
class _MutableTallyCell:
    count: int = 0
    raw_edit_mass: int = 0
    cnf_edit_mass: int = 0
    work_ids: set[str] | None = None

    def add(self, row: FiSvEventTallyRow) -> None:
        self.count += row.event_multiplicity
        self.raw_edit_mass += row.raw_edit_mass * row.event_multiplicity
        self.cnf_edit_mass += row.cnf_edit_mass * row.event_multiplicity
        if self.work_ids is None:
            self.work_ids = set()
        self.work_ids.add(row.work_id)


def _count_rows(
    values: Iterable[tuple[FiSvEventTallyRow, str]],
) -> tuple[FiSvTallyCount, ...]:
    counts: dict[str, _MutableTallyCell] = {}
    for row, key in values:
        if not key:
            continue
        counts.setdefault(key, _MutableTallyCell()).add(row)
    return tuple(
        FiSvTallyCount(
            key=key,
            count=cell.count,
            raw_edit_mass=cell.raw_edit_mass,
            cnf_edit_mass=cell.cnf_edit_mass,
            work_count=len(cell.work_ids or ()),
        )
        for key, cell in sorted(counts.items())
    )


def _single_value_counts(
    values: Iterable[tuple[FiSvEventTallyRow, str]],
) -> tuple[FiSvTallyCount, ...]:
    return _count_rows(values)


def _multi_value_counts(
    values: Iterable[tuple[FiSvEventTallyRow, str]],
) -> tuple[FiSvTallyCount, ...]:
    return _count_rows(values)


def select_fi_sv_event_tally_rows(
    rows: Iterable[FiSvEventTallyRow],
    *,
    work_ids: Collection[str] | None = None,
    comparison_disposition: str | None = None,
) -> tuple[FiSvEventTallyRow, ...]:
    """Select an evidence-plane cohort without changing event meaning.

    A saved semantic-event sidecar deliberately contains stale-oracle rows,
    neutralized presentation observations, and exact penalized rows in one
    producer universe.  Callers that have a typed benchmark manifest can
    project an exact work cohort before tallying it.  This helper only filters
    already-validated event carriers; it never infers commensurability from
    text, addresses, or an event's cause.

    ``work_ids`` is an explicit manifest join supplied by the caller.  An empty
    collection is therefore an intentional empty selection and fails at the
    tally boundary rather than silently falling back to the full sidecar.
    ``comparison_disposition`` is likewise an exact persisted field, not a
    score predicate.
    """

    selected = tuple(rows)
    if not selected:
        raise ValueError("cannot select from an empty semantic-event universe")
    allowed_work_ids: frozenset[str] | None = None
    if work_ids is not None:
        normalized_work_ids = frozenset(
            value.strip()
            for value in work_ids
            if type(value) is str and value.strip()
        )
        if len(normalized_work_ids) != len(tuple(work_ids)):
            raise ValueError("work_ids must contain unique non-empty text")
        allowed_work_ids = normalized_work_ids
    normalized_disposition: str | None = None
    if comparison_disposition is not None:
        if type(comparison_disposition) is not str or not comparison_disposition.strip():
            raise ValueError("comparison_disposition must be non-empty text")
        normalized_disposition = comparison_disposition.strip()
    return tuple(
        row
        for row in selected
        if (allowed_work_ids is None or row.work_id in allowed_work_ids)
        and (
            normalized_disposition is None
            or row.comparison_disposition == normalized_disposition
        )
    )


def tally_fi_sv_events(
    rows: Iterable[FiSvEventTallyRow],
    *,
    language: str | None = None,
) -> FiSvExternalDiffTally:
    """Build a deterministic, multiplicity-preserving external-diff tally."""

    materialized = tuple(rows)
    if not materialized:
        raise ValueError("cannot tally an empty semantic-event universe")
    languages = {row.language for row in materialized}
    if language is not None and languages != {language}:
        raise ValueError(f"language filter {language!r} does not match rows {sorted(languages)!r}")
    if len(languages) != 1:
        raise ValueError(f"semantic-event tally requires one language, got {sorted(languages)!r}")
    weighted_event_count = sum(row.event_multiplicity for row in materialized)
    event_kinds = _single_value_counts((row, row.kind) for row in materialized)
    if sum(cell.count for cell in event_kinds) != weighted_event_count:
        raise AssertionError("event-kind tally does not conserve event multiplicity")
    categories = (
        ("one_sided_unit_or_address", lambda row: row.kind in _ONE_SIDED_KINDS),
        ("ordinary_wording_comparison", lambda row: row.kind in _WORDING_KINDS),
        ("ordinal_or_sequence_alignment", lambda row: row.match_basis in _ALIGNMENT_FALLBACK_BASES),
        ("repeal_or_empty_shell", lambda row: row.kind in _REPEAL_SHELL_KINDS),
    )
    category_values = (
        (row, category)
        for row in materialized
        for category, predicate in categories
        if predicate(row)
    )
    # These categories were named by the earlier consult but have no typed
    # producer field yet.  Reporting them explicitly prevents an absent count
    # from being mistaken for zero evidence.
    unrepresented = ("language_neutral_address_normalization_collapse",)
    return FiSvExternalDiffTally(
        language=next(iter(languages)),
        row_count=len(materialized),
        weighted_event_count=weighted_event_count,
        work_count=len({row.work_id for row in materialized}),
        duplicate_observation_mass=sum(
            max(row.event_multiplicity - 1, 0) for row in materialized
        ),
        identity_collision_row_count=sum(
            row.event_multiplicity for row in materialized if row.identity_collision
        ),
        event_kinds=event_kinds,
        comparison_dispositions=_single_value_counts(
            (row, row.comparison_disposition) for row in materialized
        ),
        match_bases=_single_value_counts((row, row.match_basis) for row in materialized),
        attribution_causes=_multi_value_counts(
            (row, cause) for row in materialized for cause in row.attribution_causes
        ),
        source_pathologies=_multi_value_counts(
            (row, code) for row in materialized for code in row.source_pathology_codes
        ),
        candidate_rules=_multi_value_counts(
            (row, rule_id) for row in materialized for rule_id in row.candidate_rule_ids
        ),
        consult_categories=_count_rows(category_values),
        unrepresented_consult_categories=unrepresented,
    )


def read_fi_sv_event_tally_rows(path: Path) -> tuple[FiSvEventTallyRow, ...]:
    """Read and validate a semantic-event JSONL projection."""

    rows: list[FiSvEventTallyRow] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError as exc:
                raise FiSvEventTallyInputError(
                    f"line {line_number}: invalid JSON: {exc.msg}"
                ) from exc
            if not isinstance(payload, dict):
                raise FiSvEventTallyInputError(
                    f"line {line_number}: event row must be a JSON object"
                )
            rows.append(
                FiSvEventTallyRow.from_projection(payload, line_number=line_number)
            )
    if not rows:
        raise FiSvEventTallyInputError(f"{path}: no event rows")
    return tuple(rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sidecar", type=Path)
    parser.add_argument("--language", default=None)
    args = parser.parse_args(argv)
    tally = tally_fi_sv_events(
        read_fi_sv_event_tally_rows(args.sidecar),
        language=args.language,
    )
    print(json.dumps(tally.to_dict(), ensure_ascii=False, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = (
    "FI_SV_EVENT_TALLY_RULE_ID",
    "FI_SV_EVENT_TALLY_SCHEMA",
    "FiSvEventTallyInputError",
    "FiSvEventTallyRow",
    "FiSvExternalDiffTally",
    "FiSvTallyCount",
    "main",
    "read_fi_sv_event_tally_rows",
    "select_fi_sv_event_tally_rows",
    "tally_fi_sv_events",
)
