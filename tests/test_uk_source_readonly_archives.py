"""UK source-inspection entrypoints never initialize a missing corpus."""

import argparse
import cProfile
import sqlite3
from pathlib import Path

import pytest


@pytest.mark.parametrize("reader", ["profile", "manifest", "attribution", "score", "frontier"])
def test_uk_source_reader_does_not_create_missing_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: str,
) -> None:
    from lawvm.tools import uk_anchor_manifest

    path = tmp_path / "missing.farchive"
    monkeypatch.setattr(uk_anchor_manifest, "_default_db", lambda: path)
    monkeypatch.setenv("LAWVM_UK_LEGISLATION_FARCHIVE_DB", str(path))
    with pytest.raises(sqlite3.OperationalError, match="unable to open database file"):
        if reader == "profile":
            from lawvm.tools.profile import _run_profiled_uk_statute_replay

            _run_profiled_uk_statute_replay(
                argparse.Namespace(statute_id="ukpga/2000/1"), cProfile.Profile()
            )
        elif reader == "manifest":
            uk_anchor_manifest.build_manifest([])
        elif reader == "attribution":
            uk_anchor_manifest.attribute_statute("ukpga/2000/1")
        elif reader == "score":
            from lawvm.tools.ctsf_gate_corpus import score_uk_real_corpus

            score_uk_real_corpus(sids=())
        else:
            from lawvm.tools.uk_manual_frontier import validate_manual_frontier_rows

            validate_manual_frontier_rows((), db_path=path)

    assert list(tmp_path.iterdir()) == []


def test_existing_uk_archive_still_supports_empty_inspection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from farchive import Farchive
    from lawvm.tools import uk_anchor_manifest
    from lawvm.tools.ctsf_gate_corpus import score_uk_real_corpus
    from lawvm.tools.uk_manual_frontier import validate_manual_frontier_rows

    path = tmp_path / "existing.farchive"
    with Farchive(path):
        pass
    monkeypatch.setattr(uk_anchor_manifest, "_default_db", lambda: path)
    assert uk_anchor_manifest.build_manifest([])["statute_count"] == 0
    assert score_uk_real_corpus(sids=()) == {}
    assert validate_manual_frontier_rows((), db_path=path) == ()
