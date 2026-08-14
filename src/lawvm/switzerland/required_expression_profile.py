"""Non-authorizing Swiss source-completeness profile.

This profile answers which source cells a clean DE/FR/IT group dossier needs.
It is deliberately separate from the legally cited expression-policy registry;
its result cannot grant replay authority or turn policy ``UNKNOWN`` into a
requirement.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from lawvm.switzerland.sources import CHLanguage, CH_SUPPORTED_LANGUAGES


class CHExpressionRole(StrEnum):
    AUTHENTIC_ENACTED_TEXT = "authentic_enacted_text"
    MANDATORY_PUBLICATION_TEXT = "mandatory_publication_text"
    KEEPER_BEFORE_CHECKPOINT = "keeper_before_checkpoint"
    KEEPER_AFTER_CHECKPOINT = "keeper_after_checkpoint"
    # Kept as a typed compatibility value for pre-v1 dossiers.  The default
    # profile deliberately does not use this collapsed role: before/after
    # checkpoints are distinct source cells and must never be merged.
    KEEPER_CONSOLIDATED_CHECKPOINT = "keeper_consolidated_checkpoint"
    CORRECTION_NOTICE = "correction_notice"
    AUXILIARY_TRANSLATION = "auxiliary_translation"


class CHSourceCellStatus(StrEnum):
    PRESENT = "present"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    UNREADABLE = "unreadable"
    NOT_REQUIRED = "not_required"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class CHSourceCell:
    language: CHLanguage
    role: CHExpressionRole
    status: CHSourceCellStatus
    artifact_ids: tuple[str, ...] = ()
    residual_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.language, CHLanguage):
            raise TypeError("source cell language must be CHLanguage")
        if not isinstance(self.role, CHExpressionRole):
            raise TypeError("source cell role must be CHExpressionRole")
        if not isinstance(self.status, CHSourceCellStatus):
            raise TypeError("source cell status must be CHSourceCellStatus")
        for field_name, values in (("artifact_ids", self.artifact_ids), ("residual_ids", self.residual_ids)):
            if any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(f"source cell {field_name} must contain non-empty strings")
            if len(set(values)) != len(values):
                raise ValueError(f"source cell {field_name} must be unique")


@dataclass(frozen=True, slots=True)
class CHRequiredExpressionSourceProfile:
    """Acquisition denominator and terminal source-cell account."""

    profile_id: str
    required_languages: tuple[CHLanguage, ...] = CH_SUPPORTED_LANGUAGES
    required_roles: tuple[CHExpressionRole, ...] = (
        CHExpressionRole.AUTHENTIC_ENACTED_TEXT,
        CHExpressionRole.MANDATORY_PUBLICATION_TEXT,
        CHExpressionRole.KEEPER_BEFORE_CHECKPOINT,
        CHExpressionRole.KEEPER_AFTER_CHECKPOINT,
    )

    def __post_init__(self) -> None:
        if not self.profile_id.strip():
            raise ValueError("profile_id must be non-empty")
        if tuple(dict.fromkeys(self.required_languages)) != self.required_languages:
            raise ValueError("required_languages must be unique and ordered")
        if not self.required_languages:
            raise ValueError("required_languages must not be empty")
        if any(language not in CH_SUPPORTED_LANGUAGES for language in self.required_languages):
            raise ValueError("the initial Swiss source profile only admits de/fr/it")
        if tuple(dict.fromkeys(self.required_roles)) != self.required_roles:
            raise ValueError("required_roles must be unique and ordered")
        if not self.required_roles:
            raise ValueError("required_roles must not be empty")
        if any(not isinstance(role, CHExpressionRole) for role in self.required_roles):
            raise TypeError("required_roles must contain CHExpressionRole values")

    def cells_for(self, role: CHExpressionRole) -> tuple[tuple[CHLanguage, CHExpressionRole], ...]:
        if not isinstance(role, CHExpressionRole):
            raise TypeError("role must be CHExpressionRole")
        return tuple((language, role) for language in self.required_languages)

    def is_complete(self, cells: tuple[CHSourceCell, ...]) -> bool:
        expected = {(language, role) for language in self.required_languages for role in self.required_roles}
        observed: dict[tuple[CHLanguage, CHExpressionRole], CHSourceCell] = {}
        for cell in cells:
            key = (cell.language, cell.role)
            if key in observed:
                return False
            observed[key] = cell
        return expected == set(observed) and all(
            observed[key].status is CHSourceCellStatus.PRESENT for key in expected
        )

    def terminal_account(self, cells: tuple[CHSourceCell, ...]) -> tuple[CHSourceCell, ...]:
        expected = {(language, role) for language in self.required_languages for role in self.required_roles}
        seen: set[tuple[CHLanguage, CHExpressionRole]] = set()
        retained: list[CHSourceCell] = []
        for cell in cells:
            key = (cell.language, cell.role)
            residuals = set(cell.residual_ids)
            if key in seen:
                residuals.add(f"ch.source.cell_duplicate.{cell.language.value}.{cell.role.value}")
            if key not in expected:
                residuals.add(f"ch.source.cell_unexpected.{cell.language.value}.{cell.role.value}")
            retained.append(replace(cell, residual_ids=tuple(sorted(residuals))))
            seen.add(key)
        missing = tuple(
            CHSourceCell(language, role, CHSourceCellStatus.MISSING)
            for language, role in sorted(expected - seen, key=lambda item: (item[0].value, item[1].value))
        )
        return tuple(retained) + missing


DEFAULT_CH_SOURCE_PROFILE = CHRequiredExpressionSourceProfile(profile_id="ch.federal.de-fr-it.v1")


__all__ = [
    "CHExpressionRole",
    "CHRequiredExpressionSourceProfile",
    "CHSourceCell",
    "CHSourceCellStatus",
    "DEFAULT_CH_SOURCE_PROFILE",
]
