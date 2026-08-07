"""LocalService over real seams: resolve, transition-graph reader, and the
provision-state seam (corpus-backed, local — no network)."""
from __future__ import annotations

from pathlib import Path

import pytest

from lawvm.api import domain
from lawvm.api.service import LocalService, LocalServiceConfig, WorkNotFoundError
from lawvm.api.domain import (
    ResolveQuery,
    StateQuery,
    TimelineQuery,
    to_jsonable,
)

from tests.api_support import make_transition_dir


def test_resolve_work_statute_id() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="1093/1996"))
    assert result.outcome.status == domain.RESOLVE_RESOLVED
    assert result.outcome.kind == "work"
    assert result.outcome.canonical_id == "1093/1996"
    assert result.outcome.engine_id == "1996/1093"


def test_resolve_accepts_engine_order() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="1996/1093"))
    assert result.outcome.canonical_id == "1093/1996"
    assert result.outcome.engine_id == "1996/1093"


def test_resolve_provision_with_work_context() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="section:2", work="1093/1996"))
    assert result.outcome.status == domain.RESOLVE_RESOLVED
    assert result.outcome.kind == "provision"
    assert result.outcome.address == "section:2"
    assert result.outcome.canonical_id == "1093/1996"


def test_resolve_provision_without_work_is_unresolved() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="section:2"))
    assert result.outcome.status == domain.RESOLVE_UNRESOLVED
    assert result.outcome.kind == "provision"


def test_resolve_he_reference_recognized_but_unresolved() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="HE 42/2027 vp"))
    assert result.outcome.kind == "government_proposal"
    assert result.outcome.status == domain.RESOLVE_UNRESOLVED


def test_resolve_invalid_reference() -> None:
    service = LocalService()
    result = service.resolve(ResolveQuery(reference="not a law reference at all"))
    assert result.outcome.status == domain.RESOLVE_INVALID


def test_work_and_change_dates_from_transition_db(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    summary = service.work("9/2023")
    assert summary is not None
    assert summary.title == "Luonnonsuojelulaki"
    assert summary.change_dates == ("2023-06-01", "2024-01-01")
    assert summary.current_url == "https://www.finlex.fi/fi/lainsaadanto/2023/9"


def test_work_not_found_without_db(tmp_path: Path) -> None:
    service = LocalService(LocalServiceConfig(transition_dir=tmp_path))
    assert service.work("9/2023") is None
    with pytest.raises(WorkNotFoundError):
        service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))


def test_timeline_coalescing(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    result = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:1"))
    assert result.derived is True
    assert len(result.versions) == 2
    v1, v2 = result.versions
    assert (v1.effective, v1.expires) == ("2023-06-01", "2024-01-01")
    assert v1.content_hash == "HASH1"
    assert v1.source_ref == "A 1/2022"
    assert v2.effective == "2024-01-01"
    assert v2.expires is None
    assert v2.content_hash == "HASH2"
    assert v2.source_ref == "B 2/2023"


def test_capabilities_and_release() -> None:
    service = LocalService()
    caps = service.capabilities()
    assert caps.api_version == "v1"
    assert caps.jurisdiction == "fi"
    assert {op for op, _ in caps.operations} >= {"resolve", "state"}
    release = service.current_release()
    assert release.release_id == "dev"
    assert release.immutable is False


def test_batch_dispatches_and_isolates_failures(tmp_path: Path) -> None:
    directory = make_transition_dir(tmp_path)
    service = LocalService(LocalServiceConfig(transition_dir=directory))
    from lawvm.api.domain import BatchItem

    items = (
        BatchItem(key="a", op="resolve", query=ResolveQuery(reference="9/2023")),
        BatchItem(key="b", op="timeline", query=TimelineQuery(statute_id="9/2023", provision="section:1")),
        BatchItem(key="c", op="resolve", query=ResolveQuery(reference="zzz")),
    )
    result = service.batch(items)
    assert result.items[0].ok is True
    assert result.items[1].ok is True
    assert result.items[2].ok is True  # invalid reference is a typed 200 outcome
    data0 = result.items[0].data
    assert data0 is not None and isinstance(data0, dict)
    outcome = data0["outcome"]
    assert isinstance(outcome, dict)
    assert outcome["status"] == domain.RESOLVE_RESOLVED


def test_state_real_seam_selected() -> None:
    """Drive the real provision-state seam through the service (corpus-backed)."""
    service = LocalService()
    query = StateQuery(
        statute_id="805/2011",  # esitutkintalaki (consumer-contract pin statute)
        provision="chapter:3/section:1",
        as_of="2026-06-10",
        query_type="in_force",
    )
    try:
        result = service.state(query)
    except WorkNotFoundError as exc:
        pytest.skip(f"corpus lacks {query.statute_id}: {exc}")
    assert result.status == "selected", result.status
    assert result.spec_version
    assert result.payload["statute_id"] in ("2011/805", "805/2011")
    # deterministic serialization stays JSON-safe
    to_jsonable(dict(result.payload))
