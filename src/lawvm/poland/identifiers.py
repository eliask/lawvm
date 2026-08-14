"""Stable Polish publication identities and source-manifestation roles.

The ELI/API address names a publication, not an abstract normative work.  A
publication reference therefore keeps the publisher, year, position, optional
historical volume, and the exact ELI spelling together.  In particular, a
Monitor Polski position is not silently collapsed when the same position is
reused in another volume.

This module is source-plane infrastructure only.  None of its values grants
replay or legal-effect authority.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final

from lawvm.substrate.canonical_json import JsonValue


POLAND_IDENTIFIER_SCHEMA: Final[str] = "lawvm.poland.identifiers.v1"
_PUBLISHER_RE: Final[re.Pattern[str]] = re.compile(r"[A-Z][A-Z0-9_-]*")
_ELI_PATH_RE: Final[re.Pattern[str]] = re.compile(
    r"(?P<publisher>[A-Z][A-Z0-9_-]*)/(?P<year>[0-9]{4})/(?P<position>[0-9]+)"
)
_ELI_PREFIXES: Final[tuple[str, ...]] = (
    "https://eli.gov.pl/eli/",
    "https://api.sejm.gov.pl/eli/acts/",
    "https://api.sejm.gov.pl/eli/",
)


class PLPublisher(StrEnum):
    """Publisher lanes in the initial Polish source stack."""

    DZIENNIK_USTAW = "DU"
    MONITOR_POLSKI = "MP"


class PLSourceManifestationKind(StrEnum):
    """Authority/display role of one archived source manifestation."""

    OFFICIAL_ELECTRONIC_JOURNAL_PDF = "official_electronic_journal_pdf"
    DIGITIZED_PAPER_JOURNAL = "digitized_paper_journal"
    ELI_PUBLISHED_PDF = "eli_published_pdf"
    ELI_STRUCTURED_HTML = "eli_structured_html"
    ELI_STRUCTURE_JSON = "eli_structure_json"
    ELI_TEXT_FILE = "eli_text_file"
    OFFICIAL_CONSOLIDATED_NOTICE = "official_consolidated_notice"
    OFFICIAL_CONSOLIDATED_ATTACHMENT = "official_consolidated_attachment"
    ISAP_UNIFIED_TEXT = "isap_unified_text"
    ELI_METADATA = "eli_metadata"
    SEJM_PRINT = "sejm_print"


def _strip_eli_prefix(value: str) -> str:
    raw = value.strip()
    for prefix in _ELI_PREFIXES:
        if raw.startswith(prefix):
            raw = raw.removeprefix(prefix)
            break
    return raw.split("?", 1)[0].split("#", 1)[0].strip("/")


def _publication_path(value: str) -> str:
    """Extract the publication identity from an ELI variant locator."""

    path = _strip_eli_prefix(value)
    parts = path.split("/")
    if len(parts) >= 3 and len(parts) != 3:
        if parts[3] not in {"ogl", "tj", "uj"}:
            raise ValueError("unsupported ELI suffix after publication identity")
        return "/".join(parts[:3])
    return path


@dataclass(frozen=True, slots=True)
class PLPublicationRef:
    """Publication identity with an explicit historical volume axis.

    ``eli_id`` is retained verbatim after canonical path validation.  For
    modern DU records it normally equals ``publisher/year/position``.  A
    volume-qualified historical identity may have an ELI position spelling
    that does not equal the bare ``position`` field; the explicit ``volume``
    keeps that distinction visible instead of guessing a rekey.
    """

    publisher: str
    year: int
    position: int
    volume: int | None
    eli_id: str
    isap_address: str | None = None
    schema: str = field(default=POLAND_IDENTIFIER_SCHEMA)

    def __post_init__(self) -> None:
        if not isinstance(self.publisher, str) or _PUBLISHER_RE.fullmatch(self.publisher) is None:
            raise ValueError("PLPublicationRef.publisher must be an uppercase journal code")
        if isinstance(self.year, bool) or not isinstance(self.year, int) or not 1918 <= self.year <= 9999:
            raise ValueError("PLPublicationRef.year must be in the ELI range 1918..9999")
        if isinstance(self.position, bool) or not isinstance(self.position, int) or self.position < 1:
            raise ValueError("PLPublicationRef.position must be a positive integer")
        if self.volume is not None and (
            isinstance(self.volume, bool) or not isinstance(self.volume, int) or self.volume < 0
        ):
            raise ValueError("PLPublicationRef.volume must be None or a non-negative integer")
        if not isinstance(self.eli_id, str) or not self.eli_id:
            raise ValueError("PLPublicationRef.eli_id is required")
        path = _publication_path(self.eli_id)
        object.__setattr__(self, "eli_id", path)
        match = _ELI_PATH_RE.fullmatch(path)
        if match is None:
            raise ValueError("PLPublicationRef.eli_id must be an ELI publisher/year/position path")
        if match.group("publisher") != self.publisher or int(match.group("year")) != self.year:
            raise ValueError("PLPublicationRef.eli_id does not match publisher/year")
        parsed_position = int(match.group("position"))
        if parsed_position != self.position and self.volume is None:
            raise ValueError(
                "PLPublicationRef.eli_id position differs without an explicit volume qualifier"
            )
        if self.isap_address is not None and not isinstance(self.isap_address, str):
            raise TypeError("PLPublicationRef.isap_address must be a string or None")

    @classmethod
    def from_components(
        cls,
        *,
        publisher: str,
        year: int,
        position: int,
        volume: int | None = None,
        isap_address: str | None = None,
    ) -> "PLPublicationRef":
        return cls(
            publisher=publisher,
            year=year,
            position=position,
            volume=volume,
            eli_id=f"{publisher}/{year}/{position}",
            isap_address=isap_address,
        )

    @classmethod
    def parse(
        cls,
        value: str,
        *,
        volume: int | None = None,
        isap_address: str | None = None,
    ) -> "PLPublicationRef":
        path = _publication_path(value)
        match = _ELI_PATH_RE.fullmatch(path)
        if match is None:
            raise ValueError(
                f"invalid Polish publication reference {value!r}; expected JOURNAL/YYYY/POSITION"
            )
        return cls(
            publisher=match.group("publisher"),
            year=int(match.group("year")),
            position=int(match.group("position")),
            volume=volume,
            eli_id=path,
            isap_address=isap_address,
        )

    @property
    def canonical(self) -> str:
        return self.eli_id

    @property
    def identity_key(self) -> str:
        """Stable key retaining volume even when the ELI spelling is reused."""

        volume = "none" if self.volume is None else str(self.volume)
        return f"{self.publisher}/{self.year}/{self.position};volume={volume};eli={self.eli_id}"

    @property
    def is_volume_qualified(self) -> bool:
        return self.volume is not None

    def to_jsonable(self) -> dict[str, JsonValue]:
        return {
            "schema": self.schema,
            "publisher": self.publisher,
            "year": self.year,
            "position": self.position,
            "volume": self.volume,
            "eli_id": self.eli_id,
            "isap_address": self.isap_address,
            "identity_key": self.identity_key,
        }


__all__ = [
    "PLPublicationRef",
    "PLPublisher",
    "PLSourceManifestationKind",
    "POLAND_IDENTIFIER_SCHEMA",
]
