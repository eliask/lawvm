"""Archive URL helpers for UK legislation.gov.uk farchive keys."""

from __future__ import annotations

_LEG_BASE = "https://www.legislation.gov.uk"


def archive_url_for_statute(statute_id: str, *, pit_date: str | None, enacted: bool) -> str:
    if enacted:
        return f"{_LEG_BASE}/{statute_id}/enacted/data.xml"
    if pit_date:
        return f"{_LEG_BASE}/{statute_id}/{pit_date}/data.xml"
    return f"{_LEG_BASE}/{statute_id}/data.xml"
