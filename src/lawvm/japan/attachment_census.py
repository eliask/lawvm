"""Read-only role census for revision-specific attachment members."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote

from lawvm.core.stage_result import Residual
from lawvm.japan.sources import JapanArchiveReader


@dataclass(frozen=True, slots=True)
class JPAttachmentRoleCensus:
    """Classify archived attachment bytes without granting extraction authority."""

    scanned_member_count: int
    role_counts: tuple[tuple[str, int], ...]
    unresolved_members: tuple[str, ...]
    scope_limit: int | None
    omitted_member_count: int
    residuals: tuple[Residual, ...]
    replay_authorized: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.replay_authorized, bool):
            raise TypeError("attachment role census authority must be boolean")
        if self.replay_authorized:
            raise ValueError("attachment role observations cannot authorize replay")

    @property
    def complete(self) -> bool:
        return (
            self.omitted_member_count == 0
            and not self.unresolved_members
            and not self.residuals
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "scanned_member_count": self.scanned_member_count,
            "role_counts": {role: count for role, count in self.role_counts},
            "unresolved_members": list(self.unresolved_members),
            "scope_limit": self.scope_limit,
            "omitted_member_count": self.omitted_member_count,
            "residuals": [
                {
                    "kind": residual.kind,
                    "scope": residual.scope,
                    "reason": residual.reason,
                    "text": residual.text,
                }
                for residual in self.residuals
            ],
            "replay_authorized": self.replay_authorized,
            "complete": self.complete,
        }


def build_japan_attachment_role_census(
    archive: JapanArchiveReader,
    *,
    max_members: int | None = None,
) -> JPAttachmentRoleCensus:
    """Count attachment roles from stable member locators, read-only."""

    if max_members is not None and max_members <= 0:
        raise ValueError("max_members must be positive when supplied")
    locators = sorted(archive.locators("jp://law/%/revision/%/attachment/%"))
    selected = locators if max_members is None else locators[:max_members]
    counts: Counter[str] = Counter()
    unresolved: list[str] = []
    residuals: list[Residual] = []
    for locator in selected:
        member_name = unquote(locator.rsplit("/attachment/", 1)[-1])
        if archive.get(locator) is None:
            residuals.append(
                Residual(
                    kind="japan_attachment_source_missing",
                    reason=(
                        "attachment member locator is indexed but its immutable "
                        "source bytes are not readable"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=member_name[:400],
                    blocking=True,
                )
            )
        role = _member_role(member_name)
        if role == "ambiguous":
            unresolved.append(locator)
            residuals.append(
                Residual(
                    kind="japan_attachment_role_ambiguous",
                    reason=(
                        "attachment member name carries more than one promoted "
                        "role marker; the census will not choose a role by marker "
                        "ordering"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=member_name[:400],
                    blocking=True,
                )
            )
        elif role == "unresolved":
            unresolved.append(locator)
            residuals.append(
                Residual(
                    kind="japan_attachment_role_unresolved",
                    reason=(
                        "attachment member name does not identify a promoted "
                        "form/table/figure/document role"
                    ),
                    scope=locator,
                    source_unit_id=locator,
                    text=member_name[:400],
                    blocking=False,
                )
            )
        counts[role] += 1
    return JPAttachmentRoleCensus(
        scanned_member_count=len(selected),
        role_counts=tuple(sorted(counts.items())),
        unresolved_members=tuple(unresolved),
        scope_limit=max_members,
        omitted_member_count=len(locators) - len(selected),
        residuals=tuple(residuals),
    )


def _member_role(member_name: str) -> str:
    path = PurePosixPath(member_name)
    suffix = path.suffix.lower()
    compact = path.name.casefold()
    table_marker = any(marker in compact for marker in ("table", "表", "一覧"))
    comparison_marker = any(marker in compact for marker in ("対照", "新旧"))
    form_marker = any(marker in compact for marker in ("form", "様式", "書式"))
    if (table_marker or comparison_marker) and form_marker:
        return "ambiguous"
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".svg", ".tif", ".tiff"}:
        if table_marker or comparison_marker:
            return "table_image"
        if form_marker:
            return "form_image"
        return "figure_image"
    if suffix == ".pdf":
        if table_marker or comparison_marker:
            return "comparison_table_pdf"
        if form_marker:
            return "form_pdf"
        return "pdf_document"
    if suffix in {".xls", ".xlsx", ".csv", ".tsv"}:
        return "table_data"
    if suffix in {".doc", ".docx", ".odt"}:
        return "document"
    return "unresolved"


__all__ = ["JPAttachmentRoleCensus", "build_japan_attachment_role_census"]
