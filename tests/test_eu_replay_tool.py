import json
from pathlib import Path
import sys
import types
from argparse import Namespace
from types import SimpleNamespace
import pytest

from lawvm.core.evidence_contracts import validate_corpus_finding_evidence_row
from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.replay_adjudication import CompileAdjudication
from lawvm.tools import cli
from lawvm.tools import eu_replay


@pytest.fixture(autouse=True)
def _unset_eu_archive_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)

def test_cli_parser_accepts_eu_replay_command() -> None:
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "eu-replay",
            "32016R0679",
            "--pit-date",
            "2026-01-01",
            "--json",
            "--format",
            "markdown",
        ]
    )
    assert args.command == "eu-replay"
    assert args.celex == "32016R0679"
    assert args.pit_date == "2026-01-01"
    assert args.json is True
    assert args.format == "markdown"


def test_cli_parser_shows_default_cache_dir_in_help(capsys) -> None:
    parser = cli._build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["eu-replay", "--help"])
    help_text = capsys.readouterr().out
    assert "eu-replay" in help_text
    assert "--cache-dir" in help_text
    args = parser.parse_args(["eu-replay", "32016R0679"])
    assert args.cache_dir == ".cache/eu_replay"


def test_eu_replay_tool_prints_summary(monkeypatch, capsys) -> None:
    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        assert celex == "32016R0679"
        assert cutoff_date == "2026-01-01"
        return SimpleNamespace(
            celex="32016R0679",
            ops=[1, 2, 3],
            adjudications=[
                CompileAdjudication(
                    kind="eu_replay_target_not_found",
                    message="missed",
                    source_statute="2026/1",
                    op_id="op-1",
                    blocking=True,
                    phase="replay",
                    detail={"action": "replace", "target": "section:9"},
                ),
                CompileAdjudication(
                    kind="text_duplication_warning",
                    message="dup",
                    source_statute="32016R0679",
                    op_id="",
                    blocking=False,
                    phase="replay_fold",
                    detail={"phase": "replay_fold"},
                ),
            ],
            timelines={"section:1": None},
            replayed=object(),
        )

    class _FakePipeline:
        def __init__(self, cache_dir):
            self.cache_dir = cache_dir

        replay_statute = _fake_replay_statute
    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(
        Namespace(
            command="eu-replay",
            celex="32016R0679",
            pit_date="2026-01-01",
            cache_dir=".tmp",
            json=False,
        )
    )

    output = capsys.readouterr().out
    assert "EU Replay" in output
    assert "CELEX: 32016R0679" in output
    assert "Ops: 3" in output
    assert "Adjudications: 2" in output
    assert "Kinds:" in output
    assert "eu_replay_target_not_found: 1" in output
    assert "text_duplication_warning: 1" in output
    assert "phase=replay_fold" in output


def test_eu_replay_tool_supports_json(monkeypatch, capsys) -> None:
    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        return SimpleNamespace(
            celex="32016R0679",
            ops=[1],
            adjudications=[
                SimpleNamespace(
                    kind="text_duplication_warning",
                    message="dup",
                    source_statute="32016R0679",
                    op_id="op-dup",
                    blocking=False,
                    phase="materialized",
                    detail={
                        "phase": "materialized",
                        "blocking": False,
                        "strict_disposition": "record",
                        "quirks_disposition": "record",
                    },
                )
            ],
            timelines={},
            replayed=object(),
        )

    class _FakePipeline:
        def __init__(self, cache_dir):
            self.cache_dir = cache_dir

        replay_statute = _fake_replay_statute
    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(
        Namespace(
            command="eu-replay",
            celex="32016R0679",
            pit_date=None,
            cache_dir=".tmp",
            format="json",
            json=True,
        )
    )
    payload = json.loads(capsys.readouterr().out)

    assert payload["celex"] == "32016R0679"
    assert payload["ops"] == 1
    assert payload["adjudications"] == 1
    assert payload["text_duplication_phases"] == ["materialized"]
    assert payload["adjudications_data"][0]["op_id"] == "op-dup"
    evidence_row = payload["evidence"]["finding_rows"][0]
    assert evidence_row["frontend_id"] == "eu"
    assert evidence_row["family"] == "text_duplication_warning"
    assert evidence_row["rule_id"] == "text_duplication_warning"
    assert evidence_row["phase"] == "materialized"
    assert evidence_row["source_artifact_id"] == "32016R0679"
    assert evidence_row["source_unit_id"] == "op-dup"
    assert evidence_row["blocking"] is False
    assert evidence_row["strict_disposition"] == "record"
    assert evidence_row["quirks_disposition"] == "record"
    assert evidence_row["evidence"]["as_of"] == "latest"
    assert validate_corpus_finding_evidence_row(evidence_row) == ()


def test_eu_replay_tool_forwards_cache_dir(monkeypatch, capsys) -> None:
    captured: dict[str, object] = {}

    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        assert celex == "32016R0679"
        assert cutoff_date is None
        return SimpleNamespace(
            celex="32016R0679",
            ops=[],
            adjudications=[],
            timelines={},
            replayed=object(),
        )

    class _FakePipeline:
        def __init__(self, cache_dir) -> None:
            captured["cache_dir"] = cache_dir

        replay_statute = _fake_replay_statute

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(
        Namespace(
            command="eu-replay",
            celex="32016R0679",
            pit_date=None,
            cache_dir="/tmp/custom-eu-cache",
            format="text",
            json=False,
        )
    )

    captured_cache_dir = captured.get("cache_dir")
    assert isinstance(captured_cache_dir, Path)
    assert str(captured_cache_dir) == "/tmp/custom-eu-cache"
    assert capsys.readouterr().out.startswith("EU Replay")


def test_eu_replay_tool_default_cache_dir(monkeypatch, capsys) -> None:
    captured: dict[str, object] = {}

    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        return SimpleNamespace(
            celex="32016R0679",
            ops=[],
            adjudications=[],
            timelines={},
            replayed=object(),
        )

    class _FakePipeline:
        def __init__(self, cache_dir) -> None:
            captured["cache_dir"] = cache_dir

        replay_statute = _fake_replay_statute

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(
        Namespace(
            command="eu-replay",
            celex="32016R0679",
            pit_date=None,
            format="text",
            json=False,
        )
    )

    captured_cache_dir = captured.get("cache_dir")
    assert isinstance(captured_cache_dir, Path)
    assert captured_cache_dir == Path(".cache/eu_replay")
    assert "EU Replay" in capsys.readouterr().out


def test_eu_replay_tool_supports_markdown_format(monkeypatch, capsys) -> None:
    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        return SimpleNamespace(
            celex="32016R0679",
            ops=[1, 2],
            adjudications=[
                SimpleNamespace(
                    kind="eu_replay_target_not_found",
                    message="missing",
                    source_statute="2026/2",
                    op_id="op-1",
                    blocking=True,
                    phase="replay",
                    detail={"action": "replace"},
                )
            ],
            timelines={},
            replayed=object(),
        )

    class _FakePipeline:
        def __init__(self, cache_dir):
            self.cache_dir = cache_dir

        replay_statute = _fake_replay_statute
    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(
        Namespace(
            command="eu-replay",
            celex="32016R0679",
            pit_date=None,
            cache_dir=".tmp",
            format="markdown",
            json=False,
        )
    )
    output = capsys.readouterr().out
    assert "# EU Replay Report" in output
    assert "| Metric | Value |" in output
    assert "| eu_replay_target_not_found | 1 |" in output


def test_eu_replay_tool_json_wins_over_text_or_markdown_format(monkeypatch, capsys) -> None:
    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        return SimpleNamespace(
            celex="32016R0679",
            ops=[1, 2],
            adjudications=[
                SimpleNamespace(
                    kind="eu_replay_target_not_found",
                    message="missing",
                    source_statute="2026/2",
                    op_id="op-1",
                    blocking=True,
                    phase="replay",
                    detail={"action": "replace"},
                )
            ],
            timelines={},
            replayed=object(),
        )

    class _FakePipeline:
        def __init__(self, cache_dir):
            self.cache_dir = cache_dir

        replay_statute = _fake_replay_statute

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(
        Namespace(
            command="eu-replay",
            celex="32016R0679",
            pit_date=None,
            cache_dir=".tmp",
            format="text",
            json=True,
        )
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["celex"] == "32016R0679"
    assert payload["adjudications"] == 1

    eu_replay.main(
        Namespace(
            command="eu-replay",
            celex="32016R0679",
            pit_date=None,
            cache_dir=".tmp",
            format="markdown",
            json=True,
        )
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["celex"] == "32016R0679"
    assert payload["adjudications"] == 1


def test_serialize_adjudication_tolerates_non_dict_detail() -> None:
    payload = eu_replay._serialize_adjudication(
        SimpleNamespace(
            kind="k",
            message="m",
            source_statute="s",
            op_id="o",
            blocking=True,
            phase="compile",
            detail=["unexpected", "shape"],
        )
    )
    assert payload["detail"] == {"value": "['unexpected', 'shape']"}


def test_cli_dispatches_eu_replay(monkeypatch, capsys) -> None:
    captured: dict[str, object] = {}

    def _fake_main(args: Namespace) -> None:
        captured["celex"] = args.celex
        captured["pit_date"] = args.pit_date
        print("EU_REPLAY_DISPATCHED")

    fake_module = types.SimpleNamespace(main=_fake_main)
    monkeypatch.setitem(sys.modules, "lawvm.tools.eu_replay", fake_module)
    monkeypatch.setattr(sys, "argv", ["lawvm", "eu-replay", "32016R0679", "--pit-date", "2026-01-01"])

    cli.main()

    assert captured["celex"] == "32016R0679"
    assert captured["pit_date"] == "2026-01-01"
    assert "EU_REPLAY_DISPATCHED" in capsys.readouterr().out


def _sample_replayed_statute() -> IRStatute:
    return IRStatute(
        statute_id="32000R0000",
        title="",
        body=IRNode(
            kind=IRNodeKind.BODY,
            children=(
                IRNode(
                    kind=IRNodeKind.SECTION,
                    label="1",
                    text="The list cites Regulation (EC) No 980/2005 .",
                ),
            ),
        ),
    )


def _replay_namespace(**overrides: object) -> Namespace:
    values: dict[str, object] = {
        "command": "eu-replay",
        "celex": "32000R0000",
        "pit_date": "2012-01-01",
        "cache_dir": ".tmp",
        "format": "text",
        "json": False,
    }
    values.update(overrides)
    return Namespace(**values)


def test_unconfigured_replay_does_not_pass_an_archive_or_print_articles(monkeypatch, capsys) -> None:
    captured: dict[str, object] = {}
    statute = _sample_replayed_statute()

    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        return SimpleNamespace(
            celex=celex,
            ops=[],
            adjudications=[],
            timelines={},
            replayed=statute,
            error=None,
        )

    class _FakePipeline:
        def __init__(self, cache_dir, **kwargs: object) -> None:
            captured["kwargs"] = kwargs

        replay_statute = _fake_replay_statute

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(_replay_namespace())

    assert captured["kwargs"] == {}
    output = capsys.readouterr().out
    assert output.startswith("EU Replay")
    assert "980/2005" not in output
    assert "Article 1" not in output


def test_configured_archive_prints_materialized_article_in_text_mode(monkeypatch, tmp_path, capsys) -> None:
    archive = tmp_path / "eu.farchive"
    archive.write_bytes(b"archive")
    monkeypatch.setenv("LAWVM_EU_FARCHIVE_DB", str(archive))
    captured: dict[str, object] = {}
    statute = _sample_replayed_statute()

    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        assert cutoff_date == "2012-01-01"
        return SimpleNamespace(
            celex=celex,
            ops=[1],
            adjudications=[],
            timelines={},
            replayed=statute,
            error=None,
        )

    class _FakePipeline:
        def __init__(self, cache_dir, **kwargs: object) -> None:
            captured["kwargs"] = kwargs

        def close(self) -> None:
            captured["closed"] = True

        replay_statute = _fake_replay_statute

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(_replay_namespace())

    assert captured["kwargs"] == {"source_archive": archive}
    assert captured["closed"] is True
    output = capsys.readouterr().out
    assert "Article 1\nThe list cites Regulation (EC) No 980/2005." in output


def test_configured_archive_leaves_machine_readable_output_unchanged(monkeypatch, tmp_path, capsys) -> None:
    archive = tmp_path / "eu.farchive"
    archive.write_bytes(b"archive")
    monkeypatch.setenv("LAWVM_EU_FARCHIVE_DB", str(archive))
    statute = _sample_replayed_statute()

    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        return SimpleNamespace(
            celex=celex,
            ops=[],
            adjudications=[],
            timelines={},
            replayed=statute,
            error=None,
        )

    class _FakePipeline:
        def __init__(self, cache_dir, **kwargs: object) -> None:
            self.source_archive = kwargs.get("source_archive")

        def close(self) -> None:
            return None

        replay_statute = _fake_replay_statute

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    eu_replay.main(_replay_namespace(format="json"))
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {
        "celex",
        "ops",
        "adjudications",
        "adjudication_kinds",
        "text_duplication_phases",
        "adjudications_data",
        "timelines",
        "evidence",
    }
    assert "980/2005" not in json.dumps(payload)

    eu_replay.main(_replay_namespace(format="markdown"))
    markdown = capsys.readouterr().out
    assert markdown.startswith("# EU Replay Report")
    assert "980/2005" not in markdown


def test_unreadable_archive_fails_before_the_pipeline(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LAWVM_EU_FARCHIVE_DB", str(tmp_path / "missing.farchive"))

    class _FakePipeline:
        def __init__(self, *args: object, **kwargs: object) -> None:
            raise AssertionError("pipeline constructed for an unreadable archive")

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    with pytest.raises(RuntimeError, match="unreadable archive"):
        eu_replay.main(_replay_namespace())


def test_unreadable_directory_fails_before_the_pipeline(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("LAWVM_EU_FARCHIVE_DB", str(tmp_path))

    class _FakePipeline:
        def __init__(self, *args: object, **kwargs: object) -> None:
            raise AssertionError("pipeline constructed for an unreadable archive")

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    with pytest.raises(RuntimeError, match="without a network fallback"):
        eu_replay.main(_replay_namespace())


def test_archive_refusal_prints_no_article_text(monkeypatch, tmp_path, capsys) -> None:
    archive = tmp_path / "eu.farchive"
    archive.write_bytes(b"archive")
    monkeypatch.setenv("LAWVM_EU_FARCHIVE_DB", str(archive))
    closed = {"value": False}

    def _fake_replay_statute(_self, celex: str, cutoff_date: str | None = None):
        return SimpleNamespace(
            celex=celex,
            ops=[],
            adjudications=[],
            timelines=None,
            replayed=_sample_replayed_statute(),
            error=(
                "EU replay cannot answer a dated query without the amending operations' "
                "application dates."
            ),
        )

    class _FakePipeline:
        def __init__(self, cache_dir, **kwargs: object) -> None:
            assert kwargs["source_archive"] == archive

        def close(self) -> None:
            closed["value"] = True

        replay_statute = _fake_replay_statute

    monkeypatch.setitem(sys.modules, "lawvm.eu.pipeline", types.SimpleNamespace(EUReplayPipeline=_FakePipeline))

    with pytest.raises(RuntimeError, match="cannot answer a dated query"):
        eu_replay.main(_replay_namespace())

    assert closed["value"] is True
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "980/2005" not in captured.err
