"""J0 transition census for Japanese replay source availability."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from collections.abc import Mapping

from lawvm.japan.models import (
    JPRevisionRecord,
    JapanApiPayloadError,
    JapanRevisionIdError,
    law_history_locator,
    parse_law_history,
    revision_xml_locator,
)
from lawvm.japan.sources import JapanArchiveReader


@dataclass(frozen=True, slots=True)
class JPCensusTransition:
    """One revision edge and the evidence needed before replay promotion."""

    law_id: str
    revision_id: str
    effective_date: str
    amendment_law_id: str | None
    amendment_law_num: str | None
    initial_state_kind: str
    amendment_history_available: bool
    checkpoint_available: bool
    source_disposition: str
    house_enacted_text_available: bool
    outcome: str

    def as_dict(self) -> dict[str, object]:
        return {
            "law_id": self.law_id,
            "revision_id": self.revision_id,
            "effective_date": self.effective_date,
            "amendment_law_id": self.amendment_law_id,
            "amendment_law_num": self.amendment_law_num,
            "initial_state_kind": self.initial_state_kind,
            "amendment_history_available": self.amendment_history_available,
            "checkpoint_available": self.checkpoint_available,
            "source_disposition": self.source_disposition,
            "house_enacted_text_available": self.house_enacted_text_available,
            "outcome": self.outcome,
            "projection_role": "legacy_acquisition_projection",
            "replay_authorized": False,
        }


@dataclass(frozen=True, slots=True)
class JPCensusSummary:
    transitions: tuple[JPCensusTransition, ...]
    malformed_history_count: int
    malformed_house_record_count: int = 0
    projection_role: str = "legacy_acquisition_projection"
    scope_limit: int | None = None
    total_transition_count: int = 0
    omitted_transition_count: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "transitions", tuple(self.transitions))
        if self.scope_limit is not None and self.scope_limit <= 0:
            raise ValueError("scope_limit must be positive when supplied")
        total = self.total_transition_count or len(self.transitions)
        if total < len(self.transitions):
            raise ValueError("total_transition_count cannot be smaller than retained rows")
        omitted = total - len(self.transitions)
        if self.omitted_transition_count not in {0, omitted}:
            raise ValueError("omitted_transition_count must match retained scope")
        object.__setattr__(self, "total_transition_count", total)
        object.__setattr__(self, "omitted_transition_count", omitted)

    @property
    def outcome_counts(self) -> dict[str, int]:
        return dict(Counter(row.outcome for row in self.transitions))

    def as_dict(self) -> dict[str, object]:
        return {
            "transition_count": len(self.transitions),
            "malformed_history_count": self.malformed_history_count,
            "malformed_house_record_count": self.malformed_house_record_count,
            "outcome_counts": self.outcome_counts,
            "projection_role": self.projection_role,
            "replay_authorized": False,
            "scope_limit": self.scope_limit,
            "total_transition_count": self.total_transition_count,
            "omitted_transition_count": self.omitted_transition_count,
            "scope_cap_receipt": (
                "not_capped"
                if self.omitted_transition_count == 0
                else "retained_prefix_with_omitted_rows"
            ),
        }


def build_japan_source_census(
    archive: JapanArchiveReader, *, max_rows: int | None = None
) -> JPCensusSummary:
    """Classify archived revision edges without claiming replay authority."""
    if max_rows is not None and max_rows <= 0:
        raise ValueError("max_rows must be positive when supplied")
    history_locators = set(archive.locators("jp://law/%/history.json"))
    checkpoint_locators = set(archive.locators("jp://law/%/revision/%.xml"))
    house_law_numbers, malformed_house_records = _house_text_law_numbers(archive)
    rows: list[JPCensusTransition] = []
    malformed = 0
    total_transition_count = 0
    for history_locator_value in sorted(history_locators):
        raw = archive.get(history_locator_value)
        if raw is None:
            malformed += 1
            continue
        try:
            history = parse_law_history(raw, endpoint=history_locator_value)
        except (JapanApiPayloadError, JapanRevisionIdError):
            malformed += 1
            continue
        for revision in history.revisions:
            row = _classify_revision(
                revision,
                law_num=history.law.law_num,
                promulgation_date=history.law.promulgation_date,
                history_locators=history_locators,
                checkpoint_locators=checkpoint_locators,
                house_law_numbers=house_law_numbers,
            )
            total_transition_count += 1
            if max_rows is None or len(rows) < max_rows:
                rows.append(row)
    return JPCensusSummary(
        tuple(rows),
        malformed,
        malformed_house_records,
        scope_limit=max_rows,
        total_transition_count=total_transition_count,
        omitted_transition_count=total_transition_count - len(rows),
    )


def _classify_revision(
    revision: JPRevisionRecord,
    *,
    law_num: str,
    promulgation_date: str | None,
    history_locators: set[str],
    checkpoint_locators: set[str],
    house_law_numbers: set[str],
) -> JPCensusTransition:
    revision_id = revision.revision_id
    checkpoint_available = revision_xml_locator(revision_id) in checkpoint_locators
    amendment_id = revision.amendment_law_id
    house_law_number = revision.amendment_law_num or law_num
    house_enacted_text_available = (
        house_law_number is not None
        and _normalize_law_number(house_law_number) in house_law_numbers
    )
    initial_state_kind = _initial_state_kind(revision, promulgation_date)
    if initial_state_kind == "original_enactment":
        outcome = "initial_state_original"
        amendment_history_available = False
        source_disposition = (
            "house_enacted_act_text"
            if house_enacted_text_available
            else "source_missing_after_egov_history"
        )
    elif revision_id.is_baseline:
        outcome = (
            "source_exact_house_enacted"
            if house_enacted_text_available
            else "initial_state_unresolved"
        )
        amendment_history_available = False
        source_disposition = (
            "house_enacted_act_text"
            if house_enacted_text_available
            else "source_missing_after_egov_history"
        )
    elif not amendment_id:
        outcome = (
            "source_exact_house_enacted"
            if house_enacted_text_available
            else "amending_source_unresolved"
        )
        amendment_history_available = False
        source_disposition = (
            "house_enacted_act_text"
            if house_enacted_text_available
            else "source_missing_after_egov_history"
        )
    else:
        amendment_history_available = (
            law_history_locator(amendment_id) in history_locators
        )
        if not amendment_history_available:
            if house_enacted_text_available:
                outcome = "source_exact_house_enacted"
                source_disposition = "house_enacted_act_text"
            else:
                outcome = "source_missing_after_egov_history"
                source_disposition = (
                    "observed_checkpoint_only"
                    if checkpoint_available
                    else "source_missing_after_egov_search"
                )
        elif not checkpoint_available:
            outcome = "checkpoint_uncheckable"
            source_disposition = (
                "house_enacted_act_text"
                if house_enacted_text_available
                else "egov_amender_history_only"
            )
        else:
            outcome = "source_candidate_available"
            source_disposition = (
                "egov_amender_history_and_checkpoint+house_enacted_act_text"
                if house_enacted_text_available
                else "egov_amender_history_and_checkpoint"
            )
    return JPCensusTransition(
        law_id=revision_id.law_id,
        revision_id=revision_id.raw,
        effective_date=revision_id.effective_date.isoformat(),
        amendment_law_id=amendment_id,
        amendment_law_num=revision.amendment_law_num,
        initial_state_kind=initial_state_kind,
        amendment_history_available=amendment_history_available,
        checkpoint_available=checkpoint_available,
        source_disposition=source_disposition,
        house_enacted_text_available=house_enacted_text_available,
        outcome=outcome,
    )


def _initial_state_kind(
    revision: JPRevisionRecord, promulgation_date: str | None
) -> str:
    """Classify zero-amender rows without treating the ID as authority."""
    if not revision.revision_id.is_baseline:
        return "not_initial"
    if (
        revision.amendment_type == "1"
        and revision.mission == "New"
        and promulgation_date is not None
        and revision.amendment_promulgate_date == promulgation_date
    ):
        return "original_enactment"
    return "unresolved_initial_state"


def _house_text_law_numbers(
    archive: JapanArchiveReader,
) -> tuple[set[str], int]:
    """Read only typed House Act records whose exact text is archived."""
    available: set[str] = set()
    malformed = 0
    for locator in archive.locators("jp://source/house/act/%/record.json"):
        if not locator.endswith("/record.json"):
            continue
        raw = archive.get(locator)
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
        text_locator = payload.get("text_locator")
        if not isinstance(law_number, str) or not law_number:
            malformed += 1
            continue
        if not isinstance(text_locator, str) or archive.get(text_locator) is None:
            continue
        available.add(_normalize_law_number(law_number))
    return available, malformed


def _normalize_law_number(value: str) -> str:
    return "".join(value.split()).replace("　", "")
