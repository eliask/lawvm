"""Dropped CLI flags and jurisdictions exit 2 before a corpus is opened.

Archive-free. Replay and source-dump callees are replaced where the
production path would otherwise read one.
"""


from argparse import Namespace
from typing import Any

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.tools import cli, cmd_pit_diff, cmd_pit_timeline, uk_replay
from lawvm.tools.uk_structural_review import _render_v2_diff
from lawvm.uk_legislation.structural_comparison_v2 import (
    UKComparisonDisposition,
    UKComparisonNodeKey,
    UKComparisonRow,
    UKNodeSurface,
)


def _run_cli(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int | str | None:
    monkeypatch.setattr("sys.argv", argv)
    try:
        cli.main()
    except SystemExit as exc:
        return exc.code
    return None


def _row(label: str) -> UKComparisonRow:
    key = UKComparisonNodeKey(
        statute_id="ukpga/2020/1",
        address=LegalAddress(path=(("section", label),)),
    )
    return UKComparisonRow(
        key=key,
        disposition=UKComparisonDisposition.TEXT_DIFF,
        replay=UKNodeSurface(
            key=key,
            kind="section",
            label=label,
            raw_eid=f"section-{label}",
            heading_text="",
            own_text="replay",
            table_text="",
            table_cells=(),
            topology_digest="",
            structural_digest="",
        ),
        oracle=UKNodeSurface(
            key=key,
            kind="section",
            label=label,
            raw_eid=f"section-{label}",
            heading_text="",
            own_text="oracle",
            table_text="",
            table_cells=(),
            topology_digest="",
            structural_digest="",
        ),
        collision=None,
    )


def test_provision_state_non_finland_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("Finland replay must not run")

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", boom)
    code = _run_cli(
        monkeypatch,
        [
            "lawvm",
            "provision-state",
            "-j",
            "ee",
            "2020/1",
            "--provision",
            "section:1",
            "--as-of",
            "2020-01-01",
        ],
    )
    assert code == 2
    captured = capsys.readouterr()
    assert "LAWVM_PROVISION_STATE_JURISDICTION_UNSUPPORTED" in captured.err
    assert "unsupported_jurisdiction" in captured.out


def test_read_raw_and_xml_reject_before_the_finland_corpus(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("source must not be opened")

    monkeypatch.setattr("lawvm.tools.oracle_text.build_oracle_text_bundle", boom)
    monkeypatch.setattr("lawvm.tools.source_dump.main", boom)
    monkeypatch.setattr("lawvm.tools.source_dump.build_source_dump", boom)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "read", "-j", "ee", "2020/1", "--raw"],
    )
    assert code == 2
    assert "LAWVM_READ_JURISDICTION_UNSUPPORTED" in capsys.readouterr().err

    code = _run_cli(
        monkeypatch,
        ["lawvm", "read", "-j", "ee", "2020/1", "--xml"],
    )
    assert code == 2
    assert "LAWVM_READ_XML_JURISDICTION_UNSUPPORTED" in capsys.readouterr().err


def test_read_xml_uk_reaches_source_dump(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    def fake_main(args: Any) -> None:
        seen.append(str(args.jurisdiction))

    monkeypatch.setattr("lawvm.tools.source_dump.main", fake_main)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "read", "-j", "uk", "ukpga/2020/1", "--xml"],
    )
    assert code is None
    assert seen == ["uk"]


def test_pit_timeline_month_or_day_exits_before_parquet(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_pit_timeline.run_pit_timeline(
            provision="1992/734/7",
            since="2018-01-01",
            until="2022-12-31",
            data_dir="missing-proj",
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_PIT_TIMELINE_DATE_PRECISION_IGNORED") == 2
    assert "Using projections" not in err


def test_pit_timeline_year_prefix_reaches_parquet_lookup(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_pit_timeline.run_pit_timeline(
            provision="1992/734/7",
            since="2018",
            until="2022",
            data_dir="missing-proj",
        )
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "LAWVM_PIT_TIMELINE_DATE_PRECISION_IGNORED" not in err
    assert "ops.parquet" in err


def test_pit_diff_non_year_is_not_sliced(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_pit_diff.run_pit_diff(
            provision="1992/734/7",
            t1="20180",
            t2="2022",
            data_dir="missing-proj",
        )
    assert exc.value.code == 2
    assert "LAWVM_PIT_DIFF_DATE_PRECISION_IGNORED" in capsys.readouterr().err


def test_us_bench_accepts_long_jurisdiction_selector(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, list[str]] = {}

    def fake_main(argv: list[str]) -> int:
        seen["argv"] = argv
        return 0

    monkeypatch.setattr("lawvm.us_federal.bench.main", fake_main)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "bench", "--jurisdiction", "us", "--corpus", "corpus.csv"],
    )
    assert code == 0
    assert seen["argv"] == ["--corpus", "corpus.csv"]
    assert "LAWVM_US_BENCH_FLAG_UNSUPPORTED" not in capsys.readouterr().err


def test_replay_uk_and_ee_reject_norway_files(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(_args: Any) -> None:
        raise AssertionError("replay must not run")

    monkeypatch.setattr("lawvm.tools.uk_replay.main", boom)
    monkeypatch.setattr("lawvm.tools.ee_replay.main", boom)
    for jurisdiction in ("uk", "ee"):
        code = _run_cli(
            monkeypatch,
            [
                "lawvm",
                "replay",
                "-j",
                jurisdiction,
                "ukpga/2020/1",
                "--as-of",
                "2020-01-01",
                "--commencement",
                "commencement.json",
                "--index",
                "index.json",
            ],
        )
        assert code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_REPLAY_NORWAY_FLAG_UNSUPPORTED") == 2
    assert "--commencement" in err
    assert "--index" in err


def test_replay_no_still_receives_norway_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, str]] = []

    def fake_main(args: Any) -> None:
        seen.append((args.index, args.commencement))

    monkeypatch.setattr("lawvm.tools.no_replay.main", fake_main)
    code = _run_cli(
        monkeypatch,
        [
            "lawvm",
            "replay",
            "-j",
            "no",
            "lov/1",
            "--as-of",
            "2020-01-01",
            "--index",
            "index.json",
            "--commencement",
            "commencement.json",
        ],
    )
    assert code is None
    assert seen == [("index.json", "commencement.json")]


def test_uk_replay_does_not_treat_a_path_as_the_score_lane(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        uk_replay.main(
            Namespace(
                commencement="commencement.json",
                index=None,
                statute_id="ukpga/2020/1",
            )
        )
    assert exc.value.code == 2
    assert "LAWVM_REPLAY_NORWAY_FLAG_UNSUPPORTED" in capsys.readouterr().err
    assert uk_replay._reject_norway_replay_files(
        Namespace(commencement=True, index=None)
    ) is True
    assert uk_replay._reject_norway_replay_files(
        Namespace(commencement=False, index=None)
    ) is False


def test_uk_diff_address_is_exact_and_a_miss_is_an_error() -> None:
    rows = (_row("9"), _row("9a"))
    rendered = "\n".join(
        _render_v2_diff(rows, compact=True, section_filter="section:9")
    )
    assert "section:9" in rendered
    assert "section:9a" not in rendered
    assert "UK structural review ERROR" not in rendered

    missed = "\n".join(
        _render_v2_diff(rows, compact=True, section_filter="section:8")
    )
    assert "UK structural review ERROR" in missed
    assert "LAWVM_UK_DIFF_ADDRESS_MATCH" in missed
    assert "matched 0" in missed
    assert "(no divergences)" not in missed

    many = "\n".join(
        _render_v2_diff((_row("9"), _row("9")), compact=True, section_filter="section:9")
    )
    assert "matched 2" in many
    assert "UK structural review ERROR" in many
