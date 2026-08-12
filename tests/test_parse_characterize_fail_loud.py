"""Production-path witnesses for parse-characterize residual accounting."""
from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any, cast

from lawvm.tools import parse_characterize


def _install_characterize_stubs(monkeypatch, *, johto, parse_error: bool) -> None:
    class FakeArchive:
        def __init__(self, *args, **kwargs):
            return None

    class FakeStore:
        def __init__(self, archive):
            return None

        def read_source(self, sid: str):
            return b"<source />"

        def read_amendment(self, sid: str):
            return None

    metadata = types.ModuleType("lawvm.finland.metadata")
    cast(Any, metadata).get_johtolause = lambda value: johto
    api = types.ModuleType("lawvm.finland.johtolause.api")
    cast(Any, api).parse_clause = lambda *args, **kwargs: (_ for _ in ()).throw(
        RuntimeError("parse fixture failure")
    ) if parse_error else None
    coverage = types.ModuleType("lawvm.finland.johtolause.coverage_audit")
    cast(Any, coverage).classify_uncovered_spans = lambda value: []
    farchive = types.ModuleType("farchive")
    cast(Any, farchive).Farchive = FakeArchive
    store = types.ModuleType("lawvm.finland.transparent_store")
    cast(Any, store).TransparentCorpusStore = FakeStore
    monkeypatch.setitem(sys.modules, "farchive", farchive)
    monkeypatch.setitem(sys.modules, "lawvm.finland.transparent_store", store)
    monkeypatch.setitem(sys.modules, "lawvm.finland.metadata", metadata)
    monkeypatch.setitem(sys.modules, "lawvm.finland.johtolause.api", api)
    monkeypatch.setitem(sys.modules, "lawvm.finland.johtolause.coverage_audit", coverage)


def test_metadata_failure_is_typed_on_characterize_path(monkeypatch) -> None:
    class FakeArchive:
        def __init__(self, *args, **kwargs):
            return None

    class FakeStore:
        def __init__(self, archive):
            return None

        def read_source(self, sid: str):
            return b"<source />"

        def read_amendment(self, sid: str):
            return None

    metadata = types.ModuleType("lawvm.finland.metadata")
    cast(Any, metadata).get_johtolause = lambda value: (_ for _ in ()).throw(RuntimeError("metadata fixture failure"))
    farchive = types.ModuleType("farchive")
    cast(Any, farchive).Farchive = FakeArchive
    store = types.ModuleType("lawvm.finland.transparent_store")
    cast(Any, store).TransparentCorpusStore = FakeStore
    monkeypatch.setitem(sys.modules, "farchive", farchive)
    monkeypatch.setitem(sys.modules, "lawvm.finland.transparent_store", store)
    monkeypatch.setitem(sys.modules, "lawvm.finland.metadata", metadata)
    api = types.ModuleType("lawvm.finland.johtolause.api")
    cast(Any, api).parse_clause = lambda *args, **kwargs: None
    coverage = types.ModuleType("lawvm.finland.johtolause.coverage_audit")
    cast(Any, coverage).classify_uncovered_spans = lambda value: []
    monkeypatch.setitem(sys.modules, "lawvm.finland.johtolause.api", api)
    monkeypatch.setitem(sys.modules, "lawvm.finland.johtolause.coverage_audit", coverage)

    result = parse_characterize._characterize_one("1990/1")

    assert isinstance(result, parse_characterize.CharacterizationFailure)
    assert result.rule_id == "lawvm_fi_parse_characterize_metadata_failed"
    assert result.stage == "read_johtolause"


def test_parse_failure_is_typed_on_characterize_path(monkeypatch) -> None:
    _install_characterize_stubs(monkeypatch, johto="muutetaan 1 §", parse_error=True)

    result = parse_characterize._characterize_one("1990/1")

    assert isinstance(result, parse_characterize.CharacterizationFailure)
    assert result.rule_id == "lawvm_fi_parse_characterize_parse_failed"
    assert result.stage == "parse_clause"


def test_failure_witness_is_persisted_in_golden_metadata(tmp_path: Path) -> None:
    failure = parse_characterize.CharacterizationFailure("s" * 500, "t" * 200, "d" * 500)
    out = tmp_path / "golden.jsonl"

    parse_characterize._write_golden([], str(out), [failure])

    meta = __import__("json").loads(out.read_text(encoding="utf-8").splitlines()[0])["_meta"]
    assert meta["failures"][0]["rule_id"] == "lawvm_fi_parse_characterize_failure"
    assert len(meta["failures"][0]["detail"]) == 400
