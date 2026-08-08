"""Tests for the FI-only source census.

The census is source/evidence accounting, not replay authority.  These tests
therefore use a tiny archive and a patched state-root calculator to exercise
all terminal classifications without requiring the full Finlex archive.
"""
from __future__ import annotations

import json
from argparse import Namespace
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from lawvm.tools import cli, fi_parallel_fi_only as fio


class _FakeArchive:
    def __init__(self, store: dict[str, bytes]):
        self._store = store

    def get(self, locator: str) -> bytes | None:
        return self._store.get(locator)


@dataclass
class _Buckets:
    originals: dict[str, set[str]] = field(
        default_factory=lambda: {"fin": set(), "swe": set()}
    )
    pits: dict[str, dict[str, set[str]]] = field(
        default_factory=lambda: {"fin": {}, "swe": {}}
    )

    def work_universe(self) -> set[str]:
        return set(self.originals["fin"]) | set(self.originals["swe"]) | set(
            self.pits["fin"]
        ) | set(self.pits["swe"])


def _tag_archive() -> tuple[_FakeArchive, _Buckets, dict[bytes, tuple[str, dict[str, str]] | None]]:
    buckets = _Buckets(
        pits={
            "fin": {
                "2000/1": {"v1"},
                "2000/2": {"v1", "v2"},
                "2000/3": {"v1"},
                "2000/4": {"v1"},
            },
            "swe": {"2000/1": {"s1"}},
        }
    )
    store: dict[str, bytes] = {}
    roots: dict[bytes, tuple[str, dict[str, str]] | None] = {}

    def add(sid: str, lang: str, version: str, root: str | None) -> None:
        locator = fio._pit_locator(sid, lang, version)
        payload = f"{sid}:{lang}:{version}".encode()
        store[locator] = payload
        roots[payload] = (root, {}) if root is not None else None

    add("2000/1", "fin", "v1", "r1")
    add("2000/1", "swe", "s1", "r1")
    add("2000/2", "fin", "v1", "r2")
    add("2000/2", "fin", "v2", "r2")
    add("2000/3", "fin", "v1", "r3")
    add("2000/4", "fin", "v1", None)
    return _FakeArchive(store), buckets, roots


def test_parser_wiring() -> None:
    args = cli._build_parser().parse_args(
        ["fi-parallel-fi-only", "--limit", "4", "--json"]
    )
    assert args.command == "fi-parallel-fi-only"
    assert args.limit == 4
    assert args.json is True


def test_tag_accounting_keeps_unavailable_state_out_of_boundaries(monkeypatch) -> None:
    archive, buckets, roots = _tag_archive()
    monkeypatch.setattr(fio, "_semantic_state_root", lambda payload: roots[payload])

    rows = fio._assess_tags(archive, buckets)
    by_key = {(row.work_id, row.version): row for row in rows}

    assert by_key[("2000/1", "v1")].sv_equivalent is fio.FiOnlyEquivalence.PRESENT_IN_SV
    assert by_key[("2000/1", "v1")].legal_boundary is False
    assert by_key[("2000/2", "v2")].sv_equivalent is fio.FiOnlyEquivalence.REPUBLICATION
    assert by_key[("2000/2", "v2")].legal_boundary is False
    assert by_key[("2000/3", "v1")].sv_equivalent is fio.FiOnlyEquivalence.NONE
    assert by_key[("2000/3", "v1")].legal_boundary is True
    assert by_key[("2000/4", "v1")].sv_equivalent is fio.FiOnlyEquivalence.SOURCE_UNAVAILABLE
    assert by_key[("2000/4", "v1")].legal_boundary is False


def test_summary_counts_work_version_pairs_not_version_labels() -> None:
    rows = [
        fio.FiOnlyTagRow(
            schema=fio.SCHEMA,
            work_id=work_id,
            version="same-tag",
            raw_source_sha256=work_id,
            canonical_state_root=work_id,
            sv_equivalent=fio.FiOnlyEquivalence.NONE,
            nearest_sv_version="",
            legal_boundary=True,
            evidence_refs=(),
        )
        for work_id in ("2000/1", "2000/2")
    ]
    summary = fio._build_summary(rows, [])
    assert summary["fi_only_tags"]["distinct_tags"] == 2
    assert summary["fi_only_tags"]["legal_boundaries"]["distinct_tags"] == 2


def test_emit_preserves_tag_and_amender_rows(tmp_path: Path) -> None:
    account = fio.FiOnlyAccount(
        tag_rows=[
            fio.FiOnlyTagRow(
                schema=fio.SCHEMA,
                work_id="2000/1",
                version="v1",
                raw_source_sha256="hash",
                canonical_state_root="root",
                sv_equivalent=fio.FiOnlyEquivalence.NONE,
                nearest_sv_version="",
                legal_boundary=True,
                evidence_refs=("finlex://example",),
            )
        ],
        amender_rows=[
            fio.FiOnlyAmenderRow(
                schema=fio.SCHEMA,
                work_id="2000/2",
                year="2000",
                work_kind="act",
                source_role="amender",
                archive_fi_source=True,
                archive_sv_source=False,
                frbr_language="fin",
                in_known_missing_sources=False,
            )
        ],
        summary={"schema": fio.SCHEMA},
    )

    tag_path, amender_path, summary_path = fio._emit(account, tmp_path)
    assert [json.loads(line)["work_id"] for line in tag_path.read_text().splitlines()] == ["2000/1"]
    assert [json.loads(line)["work_id"] for line in amender_path.read_text().splitlines()] == ["2000/2"]
    assert json.loads(summary_path.read_text())["schema"] == fio.SCHEMA


def test_negative_limit_is_rejected_before_archive_access() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        fio.assess(object(), limit=-1)


def test_dispatch_calls_the_fi_only_owner(monkeypatch) -> None:
    seen: dict[str, object] = {}

    def fake_main(args: Namespace) -> int:
        seen["command"] = args.command
        return 0

    monkeypatch.setattr(fio, "main", fake_main)
    monkeypatch.setattr(
        "sys.argv", ["lawvm", "fi-parallel-fi-only", "--limit", "1"]
    )
    cli._main_impl()
    assert seen == {"command": "fi-parallel-fi-only"}
