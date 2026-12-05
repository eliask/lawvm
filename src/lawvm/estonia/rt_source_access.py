"""Typed boundary-injection waist for Riigi Teataja acquisition I/O."""
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lawvm.estonia.archive_pair import ArchiveOnlyRtSources
from lawvm.estonia.rt_xml import RedactionsFeedDiagnostic


@dataclass(frozen=True, slots=True)
class RtSourceAccess:
    """Boundary I/O hooks wired by :mod:`lawvm.estonia.acquisition.rt_defaults`."""

    fetch_rt_xml: Callable[[str, Any], bytes]
    get_oracle_aktviide_for_pit: Callable[
        [str, str, Any, list[RedactionsFeedDiagnostic] | None],
        str | None,
    ]
    open_rt_archive: Callable[..., Any]


_INSTALLED: RtSourceAccess | None = None


def install_rt_source_access(access: RtSourceAccess) -> None:
    """Install the process-wide EE RT source-access waist (boundary layer only)."""
    global _INSTALLED
    _INSTALLED = access


def get_rt_source_access() -> RtSourceAccess:
    """Return the installed EE RT source-access waist."""
    if _INSTALLED is None:
        raise RuntimeError(
            "EE RtSourceAccess is not installed; import "
            "lawvm.estonia.acquisition.rt_defaults before calling EE replay "
            "or spec-ledger acquisition paths"
        )
    return _INSTALLED


def fetch_rt_xml(akt_viide: str, archive: Any) -> bytes:
    if isinstance(archive, ArchiveOnlyRtSources):
        return archive.read_xml(akt_viide)
    return get_rt_source_access().fetch_rt_xml(akt_viide, archive)


def get_oracle_aktviide_for_pit(
    grupi_id: str,
    as_of: str,
    archive: Any = None,
    diagnostics_out: list[RedactionsFeedDiagnostic] | None = None,
) -> str | None:
    return get_rt_source_access().get_oracle_aktviide_for_pit(
        grupi_id,
        as_of,
        archive,
        diagnostics_out,
    )


def open_rt_archive(db_path: Path | None = None, *, readonly: bool | None = None) -> Any:
    return get_rt_source_access().open_rt_archive(db_path, readonly=readonly)
