"""Default Riigi Teataja boundary I/O wiring for EE semantic entrypoints."""
from pathlib import Path
from typing import Any

from lawvm.estonia.fetch import (
    fetch_rt_xml as _fetch_rt_xml,
    get_oracle_aktviide_for_pit as _get_oracle_aktviide_for_pit,
    open_rt_archive as _open_rt_archive,
)
from lawvm.estonia.rt_source_access import RtSourceAccess, install_rt_source_access


def _open_rt_archive_with_readonly(db_path: Path | None = None, *, readonly: bool | None = None) -> Any:
    return _open_rt_archive(db_path, readonly=readonly)


def default_rt_source_access() -> RtSourceAccess:
    return RtSourceAccess(
        fetch_rt_xml=_fetch_rt_xml,
        get_oracle_aktviide_for_pit=_get_oracle_aktviide_for_pit,
        open_rt_archive=_open_rt_archive_with_readonly,
    )


install_rt_source_access(default_rt_source_access())
