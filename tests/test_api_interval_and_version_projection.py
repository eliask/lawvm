"""API interval, date, search-detail, and version-inventory witnesses.

Driven through LocalService timeline/history/document/provision_text/work_versions
and RemoteService.search. These are the consumers the review named.
"""


import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path

import pytest

from lawvm.api.app import create_app
from lawvm.api.domain import (
    ProvisionHistoryVersion,
    QueryValidationError,
    SearchQuery,
    TimelineQuery,
    TimelineVersion,
)
from lawvm.api.profiles import adapter_for
from lawvm.api.sdk import ProjectedDetail, RemoteService
from lawvm.api.service import (
    LocalService,
    LocalServiceConfig,
    SourceDocumentReader,
    WorkNotFoundError,
)
from tests.api_support import SYNTHETIC_CONTENT_HASH, make_synthetic_transition_db, make_transition_dir, serve_app


def _covers(version: TimelineVersion | ProvisionHistoryVersion, day: str) -> bool:
    effective = version.effective
    expires = version.expires
    return effective <= day and (expires is None or day < expires)


def _bounds(
    versions: Iterable[TimelineVersion | ProvisionHistoryVersion],
) -> list[tuple[str, str | None]]:
    return [(version.effective, version.expires) for version in versions]


def _gap_database(tmp_path: Path) -> Path:
    directory = tmp_path / "viewer-data"
    directory.mkdir()
    path = directory / "9-2023.db"
    make_synthetic_transition_db(path)
    con = sqlite3.connect(path)
    con.execute("DELETE FROM active_at")
    con.execute("DELETE FROM checkpoints")
    con.executemany(
        "INSERT INTO checkpoints VALUES (?, ?, ?, ?)",
        [
            ("2023-06-01", "", "root0", 0),
            ("2024-01-01", "", "root1", 1),
            ("2024-06-01", "", "root2", 1),
            ("2025-01-01", "", "root3", 1),
        ],
    )
    con.execute(
        "UPDATE meta SET value = ? WHERE key = 'change_dates'",
        (json.dumps(["2023-06-01", "2024-01-01", "2024-06-01", "2025-01-01"]),),
    )
    from lawvm.core.ir import IRNode
    from lawvm.core.ir_helpers import structural_subtree_hash
    from lawvm.core.semantic_types import IRNodeKind

    wide = IRNode(kind=IRNodeKind.CONTENT, text="ONLY-WIDE")
    wide_hash = structural_subtree_hash(wide)
    rows = [
        ("2024-01-01", "section:same", SYNTHETIC_CONTENT_HASH, "t-same"),
        ("2024-06-01", "section:same", SYNTHETIC_CONTENT_HASH, None),
        ("2025-01-01", "section:same", SYNTHETIC_CONTENT_HASH, "t-restore"),
        ("2024-01-01", "section:steady", SYNTHETIC_CONTENT_HASH, None),
        ("2024-06-01", "section:steady", SYNTHETIC_CONTENT_HASH, None),
        ("2025-01-01", "section:steady", SYNTHETIC_CONTENT_HASH, None),
        ("2024-01-01", "section:gone", SYNTHETIC_CONTENT_HASH, "t-gone"),
        ("2024-01-01", "chapter:1/section:9/subsection:1", SYNTHETIC_CONTENT_HASH, None),
        ("2025-01-01", "chapter:1/section:9/subsection:1", SYNTHETIC_CONTENT_HASH, "t-back"),
        ("2024-01-01", "chapter:1/section:1_2/leaf", SYNTHETIC_CONTENT_HASH, None),
        ("2024-01-01", "chapter:1/section:1X2/leaf", wide_hash, None),
    ]
    con.execute(
        "INSERT INTO content_blobs VALUES (?, ?)",
        (
            wide_hash,
            json.dumps(wide.to_jsonable_dict()).encode(),
        ),
    )
    con.executemany("INSERT INTO active_at VALUES (?, ?, ?, ?)", rows)
    con.executemany(
        "INSERT INTO transitions (transition_id, sequence, effective_date, action, target_address, source_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("t-gap", 20, "2024-03-01", "delete_subtree", "section:same", "100/2024"),
            ("t-restore", 21, "2025-01-01", "restore", "section:same", "100/2024"),
            ("t-gone", 22, "2024-01-01", "set_subtree", "section:gone", ""),
            ("t-back", 23, "2025-01-01", "restore", "chapter:1/section:9/subsection:1", "100/2024"),
        ],
    )
    con.commit()
    con.close()
    return directory


def test_timeline_and_history_share_closed_intervals(tmp_path: Path) -> None:
    service = LocalService(LocalServiceConfig(transition_dir=_gap_database(tmp_path)))

    same = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:same"))
    same_history = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:same")
    assert _bounds(same.versions) == [
        ("2024-01-01", "2024-03-01"),
        ("2024-06-01", "2025-01-01"),
        ("2025-01-01", None),
    ]
    assert _bounds(same_history.versions) == _bounds(same.versions)
    assert same.versions[0].content_hash == same.versions[1].content_hash == SYNTHETIC_CONTENT_HASH
    assert same_history.versions[0].content == same_history.versions[1].content
    assert "metsätuhojen" in same_history.versions[0].content
    assert not any(_covers(version, "2024-03-01") for version in same.versions)
    assert same.versions[1].action is None
    assert same.versions[1].source_id is None
    assert same.versions[2].action == "restore"
    assert same.versions[2].source_id == "100/2024"

    steady = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:steady"))
    assert _bounds(steady.versions) == [("2024-01-01", None)]

    gone = service.timeline(TimelineQuery(statute_id="9/2023", provision="section:gone"))
    gone_history = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="section:gone")
    assert _bounds(gone.versions) == [("2024-01-01", "2024-06-01")]
    assert _bounds(gone_history.versions) == _bounds(gone.versions)
    assert gone.versions[0].expires is not None
    assert not any(_covers(version, "2024-06-01") for version in gone.versions)

    nested = service.timeline(TimelineQuery(statute_id="9/2023", provision="chapter:1/section:9"))
    nested_history = service.provision_history(
        "9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:9"
    )
    assert _bounds(nested.versions) == [
        ("2024-01-01", "2024-06-01"),
        ("2025-01-01", None),
    ]
    assert _bounds(nested_history.versions) == _bounds(nested.versions)
    assert nested.versions[0].content_state == "live"
    assert nested_history.versions[0].content == nested_history.versions[1].content
    underscore = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1_2")
    widened = service.provision_history("9/2023", jurisdiction="fi", language="fi", address="chapter:1/section:1X2")
    assert _bounds(underscore.versions) == [("2024-01-01", "2024-06-01")]
    assert _bounds(widened.versions) == [("2024-01-01", "2024-06-01")]
    assert "metsätuhojen" in underscore.versions[0].content
    assert "ONLY-WIDE" not in underscore.versions[0].content
    assert widened.versions[0].content == "ONLY-WIDE"


def _akn() -> bytes:
    return (
        b'<?xml version="1.0"?>'
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b"<act><meta><identification><FRBRWork>"
        b'<FRBRdate date="2023-01-05" name="dateIssued"/>'
        b'<FRBRdate date="2023-01-12" name="datePublished"/>'
        b"</FRBRWork></identification></meta>"
        b"<body><section eId='sec_1'><num>1</num><heading>H</heading>"
        b"<content><p>Text</p></content></section></body></act></akomaNtoso>"
    )


def _inventory_service(tmp_path: Path, *, transition: bool) -> LocalService:
    xml = _akn()

    def locator_reader(locator: str) -> bytes | None:
        if locator.endswith("/fin/main.xml") and ("/2023/9/" in locator or "/2023/10/" in locator):
            return xml
        return None

    def archive_locators(prefix: str) -> list[str]:
        if prefix in {"sd-cons/2023/9/", "sd-cons/2023/10/"}:
            engine = "2023/9" if "2023/9" in prefix else "2023/10"
            return [f"finlex://sd-cons/{engine}/fin@20230701/main.xml"]
        return []

    reader = SourceDocumentReader(
        adapter_for("fi"),
        locator_reader=locator_reader,
        archive_locators=archive_locators,
    )
    directory = make_transition_dir(tmp_path) if transition else None
    return LocalService(LocalServiceConfig(transition_dir=directory), source_reader=reader)


def test_source_only_commencement_stays_unknown(tmp_path: Path) -> None:
    service = _inventory_service(tmp_path, transition=False)
    result = service.work_versions("9/2023", jurisdiction="fi")
    assert result.enactment_date == "2023-01-05"
    assert result.published == "2023-01-12"
    assert result.commencement is None
    assert result.versions == ()
    assert [snapshot.date for snapshot in result.snapshots] == ["2023-07-01"]


def test_absent_graph_keeps_source_inventory_and_unreadable_graph_does_not(tmp_path: Path) -> None:
    service = _inventory_service(tmp_path, transition=True)
    present = service.work_versions("9/2023", jurisdiction="fi")
    assert present.commencement is None  # legacy first checkpoint is not commencement
    assert present.versions

    absent = service.work_versions("10/2023", jurisdiction="fi")
    assert absent.commencement is None
    assert absent.enactment_date == "2023-01-05"
    assert absent.versions == ()
    assert [snapshot.date for snapshot in absent.snapshots] == ["2023-07-01"]
    with pytest.raises(WorkNotFoundError):
        service.work_versions("11/2023", jurisdiction="fi")

    database = tmp_path / "viewer-data" / "9-2023.db"
    database.write_bytes(b"not a sqlite database")
    with pytest.raises(sqlite3.DatabaseError):
        service.work_versions("9/2023", jurisdiction="fi")


def test_document_dates_use_the_calendar_rule_before_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = _inventory_service(tmp_path, transition=False)
    tree = service._source_for("fi").tree(  # type: ignore[attr-defined]
        "2023/9", "fi", release_id=service.current_release().release_id
    )
    assert tree is not None
    seen: list[str] = []

    def fake_pit_tree(*_args: object, **kwargs: object) -> object:
        seen.append(str(kwargs["as_of"]))
        return tree

    monkeypatch.setattr(service, "_pit_tree", fake_pit_tree)
    accepted = service.document("9/2023", jurisdiction="fi", language="fi", as_of="2024-01-01")
    assert accepted.as_of == "2024-01-01"
    assert seen == ["2024-01-01"]
    text = service.provision_text(
        "9/2023",
        jurisdiction="fi",
        language="fi",
        address="section:1",
        as_of="2024-01-01",
    )
    assert text.as_of == "2024-01-01"
    for raw in ("20260101", "2026-W01-4", "2024-02-31"):
        with pytest.raises(QueryValidationError, match="YYYY-MM-DD"):
            service.document("9/2023", jurisdiction="fi", language="fi", as_of=raw)
        with pytest.raises(QueryValidationError, match="YYYY-MM-DD"):
            service.provision_text(
                "9/2023",
                jurisdiction="fi",
                language="fi",
                address="section:1",
                as_of=raw,
            )
    assert seen == ["2024-01-01", "2024-01-01"]


def test_remote_search_keeps_audit_note_and_summary_page(tmp_path: Path) -> None:
    service = LocalService(LocalServiceConfig(transition_dir=make_transition_dir(tmp_path)))
    app = create_app(service)
    with serve_app(app) as base_url:
        remote = RemoteService(base_url)
        summary = remote.search(SearchQuery(q="metsätuhojen", max_hits=1, detail="summary"))
        assert isinstance(summary, ProjectedDetail)
        assert summary.kind == "search"
        assert summary.provided == "summary"
        assert summary.data["has_more"] is True
        assert isinstance(summary.data["next_cursor"], str) and summary.data["next_cursor"]
        audit = remote.search(SearchQuery(q="metsätuhojen", detail="audit"))
        assert isinstance(audit, ProjectedDetail)
        assert audit.provided == "audit_unavailable"
        assert audit.note
        assert audit.data["q"] == "metsätuhojen"
        standard = remote.search(SearchQuery(q="metsätuhojen"))
        assert isinstance(standard, dict)
        assert standard["hits"]
