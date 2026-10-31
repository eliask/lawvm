"""CLI honesty guards from the 2026-10-30 interaction review.

Archive-free. Commands that would replay or open projections are stopped at
the new exit, or their callees are replaced before the call.
"""

from __future__ import annotations

import json
from argparse import Namespace
from types import SimpleNamespace
from typing import Any

import pytest

from lawvm.core.ir import LegalAddress, ProvisionTimeline
from lawvm.tools import cli, cmd_pit_diff, cmd_pit_timeline, cmd_recipes, cmd_telos, cmd_topic
from lawvm.tools import read_provision as rp
from lawvm.tools import timeline as timeline_cli


def _run_cli(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int | str | None:
    monkeypatch.setattr("sys.argv", argv)
    try:
        cli.main()
    except SystemExit as exc:
        return exc.code
    return None


def _section(chapter: str, section: str) -> LegalAddress:
    return LegalAddress(path=(("chapter", chapter), ("section", section)))


def test_engine_statute_id_4_1734_still_suggests_swap(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli._reject_pre_1734_fi_command_line_ids(
            Namespace(jurisdiction="fi", statute_id="4/1734")
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "invalid Finnish ID '4/1734' in statute_id" in err
    assert "1734/4" in err


def test_cite_command_line_still_rejects_swapped_statute_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code = _run_cli(monkeypatch, ["lawvm", "cite", "4/1734"])
    assert code == 2
    err = capsys.readouterr().err
    assert "1734/4" in err
    assert "statute_id" in err


@pytest.mark.parametrize(
    "argv",
    [
        ["lawvm", "telos", "--statute", "4/1734", "--data-dir", "missing-proj"],
        ["lawvm", "pools", "--statute", "4/1734", "--data-dir", "missing-proj"],
        ["lawvm", "topic", "--topic", "kadmium", "--statute-filter", "4/1734", "--data-dir", "missing-proj"],
        ["lawvm", "inline-citations", "--source-doc-id", "4/1734", "--data-dir", "missing-proj"],
    ],
)
def test_projection_commands_do_not_swap_num_year_keys(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argv: list[str],
) -> None:
    code = _run_cli(monkeypatch, argv)
    err = capsys.readouterr().err
    assert "year 4 is before 1734" not in err
    assert "1734/4" not in err
    assert code != 2


def test_read_non_finland_exits_before_replay(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("Finland replay must not run")

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", boom)
    monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", boom)
    for selector in ("", "§3:1"):
        with pytest.raises(SystemExit) as exc:
            rp.main(SimpleNamespace(
                statute_id="ukpga/2020/1",
                selector=selector,
                jurisdiction="uk",
                as_of="2020-01-01",
                query_type="in_force",
            ))
        assert exc.value.code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_READ_JURISDICTION_UNSUPPORTED") == 2


def test_read_requires_explicit_as_of(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("resolve must not run without --as-of")

    monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", boom)
    with pytest.raises(SystemExit) as exc:
        rp.main(SimpleNamespace(
            statute_id="2011/805",
            selector="§3:1",
            jurisdiction="fi",
            as_of="",
            query_type="in_force",
        ))
    assert exc.value.code == 2
    assert "LAWVM_AS_OF_REQUIRED" in capsys.readouterr().err


def test_read_exit_2_statuses_do_not_claim_in_force_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_resolve(**kwargs: Any) -> dict[str, Any]:
        return {
            "statute_id": kwargs["statute_id"],
            "title": "",
            "provision_status": kwargs["mark"],
            "query": {
                "provision": kwargs["provision"],
                "as_of": kwargs["as_of"],
                "query_type": kwargs["query_type"],
            },
            "text": {"rendered": "SHOULD-NOT-PRINT", "available": True},
            "diagnostic": {"message": kwargs["mark"]},
        }

    monkeypatch.setattr(
        "lawvm.provision_state.resolve_provision_state",
        lambda **kwargs: fake_resolve(**kwargs, mark=fake_resolve.mark),  # type: ignore[attr-defined]
    )
    for status in ("unsupported_jurisdiction", "ambiguous_address"):
        fake_resolve.mark = status  # type: ignore[attr-defined]
        with pytest.raises(SystemExit) as exc:
            rp.main(SimpleNamespace(
                statute_id="2011/805",
                selector="§3:1",
                jurisdiction="fi",
                as_of="2020-01-01",
                query_type="in_force",
                json=False,
            ))
        assert exc.value.code == 2
        out = capsys.readouterr().out
        assert "in force @" not in out
        assert "SHOULD-NOT-PRINT" not in out
        assert status in out


def test_selected_without_text_omits_in_force_caption() -> None:
    rendered = rp._render_provision_human({
        "statute_id": "2011/805",
        "title": "",
        "provision_status": "selected",
        "query": {
            "provision": "section:1",
            "as_of": "2020-01-01",
            "query_type": "in_force",
        },
        "text": {"rendered": "", "available": False},
        "version": {"content_state": "tombstone", "effective": "2020-01-01"},
        "source": {},
    })
    assert "in force @" not in rendered
    assert "tombstone" in rendered


def test_statute_scope_masks_placeholder_and_passes_query_type(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    live = SimpleNamespace(marker="LIVE-BODY")
    placeholder = SimpleNamespace(marker="NUM-SECRET")
    skipped = SimpleNamespace(content=None, effective="2018-01-01")
    seen: list[str] = []

    def fake_select(timeline: Any, *, as_of: str, query_type: str) -> Any:
        assert as_of == "2020-06-01"
        seen.append(query_type)
        return SimpleNamespace(version=timeline)

    monkeypatch.setattr(
        "lawvm.finland.replay_request.call_replay_xml",
        lambda *_a, **_k: SimpleNamespace(
            title="Synthetic",
            timelines={
                "section:1": SimpleNamespace(content=live, effective="2020-01-01"),
                "section:2": SimpleNamespace(content=placeholder, effective="2019-01-01"),
                "section:3": skipped,
            },
        ),
    )
    monkeypatch.setattr("lawvm.core.timeline_selection.select_active_version_ex", fake_select)
    monkeypatch.setattr(
        "lawvm.core.timeline_selection.content_is_repeal_placeholder",
        lambda content: content is placeholder,
    )
    monkeypatch.setattr(
        "lawvm.core.ir_helpers.irnode_to_text",
        lambda content: content.marker,
    )
    rp.main(SimpleNamespace(
        statute_id="2011/805",
        selector="",
        jurisdiction="fi",
        as_of="2020-06-01",
        query_type="governing",
        json=False,
    ))
    out = capsys.readouterr().out
    assert seen == ["governing", "governing", "governing"]
    assert "(governing @ 2020-06-01)" in out
    assert "in force @" not in out
    assert "LIVE-BODY" in out
    assert "NUM-SECRET" not in out
    assert "section:3" not in out
    assert "repeal placeholder" in out

    rp.main(SimpleNamespace(
        statute_id="2011/805",
        selector="",
        jurisdiction="fi",
        as_of="2020-06-01",
        query_type="in_force",
        json=True,
    ))
    payload = json.loads(capsys.readouterr().out)
    assert payload["query_type"] == "in_force"
    by_addr = {row["address"]: row for row in payload["sections"]}
    assert "section:3" not in by_addr
    assert by_addr["section:2"]["text"] == ""
    assert by_addr["section:2"]["content_state"] == "tombstone"
    assert by_addr["section:1"]["text"] == "LIVE-BODY"


def test_statute_scope_placeholder_only_omits_in_force_caption(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    placeholder = SimpleNamespace(marker="NUM-SECRET")
    monkeypatch.setattr(
        "lawvm.finland.replay_request.call_replay_xml",
        lambda *_a, **_k: SimpleNamespace(
            title="Synthetic",
            timelines={"section:2": SimpleNamespace(content=placeholder, effective="2019-01-01")},
        ),
    )
    monkeypatch.setattr(
        "lawvm.core.timeline_selection.select_active_version_ex",
        lambda timeline, *, as_of, query_type: SimpleNamespace(version=timeline),
    )
    monkeypatch.setattr(
        "lawvm.core.timeline_selection.content_is_repeal_placeholder",
        lambda content: True,
    )
    monkeypatch.setattr("lawvm.core.ir_helpers.irnode_to_text", lambda content: content.marker)
    rp.main(SimpleNamespace(
        statute_id="2011/805",
        selector="",
        jurisdiction="fi",
        as_of="2020-06-01",
        query_type="in_force",
        json=False,
    ))
    out = capsys.readouterr().out
    assert "in force @" not in out
    assert "NUM-SECRET" not in out


def test_read_xml_as_of_warns_before_source_dump(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[Any] = []

    def fake_dump(args: Any) -> None:
        seen.append(args.as_of)

    monkeypatch.setattr("lawvm.tools.source_dump.main", fake_dump)
    rp.main(SimpleNamespace(
        statute_id="2011/805",
        selector="§3:1",
        jurisdiction="fi",
        as_of="2020-01-01",
        xml=True,
        json=False,
    ))
    err = capsys.readouterr().err
    assert "LAWVM_READ_XML_AS_OF_UNSUPPORTED" in err
    assert seen == [None]


def test_read_raw_as_of_warning_remains(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "lawvm.tools.oracle_text.build_oracle_text_bundle",
        lambda *_a, **_k: {"sections": []},
    )
    monkeypatch.setattr("lawvm.tools.oracle_text._format_text", lambda _bundle: "RAW")
    rp.main(SimpleNamespace(
        statute_id="2011/805",
        selector="",
        raw=True,
        as_of="2020-01-01",
        json=False,
    ))
    captured = capsys.readouterr()
    assert "LAWVM_READ_RAW_AS_OF_UNSUPPORTED" in captured.err
    assert captured.out.strip() == "RAW"


def test_reconcile_provenance_and_trace_require_as_of(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("callee must not run")

    monkeypatch.setattr("lawvm.tools.reconcile.main", boom)
    monkeypatch.setattr("lawvm.tools.provenance.main", boom)
    cases = [
        ["lawvm", "reconcile", "2011/805"],
        ["lawvm", "provenance", "2011/805", "§3:1"],
        ["lawvm", "trace", "2011/805", "§3:1"],
    ]
    for argv in cases:
        code = _run_cli(monkeypatch, argv)
        assert code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_AS_OF_REQUIRED") == 3


def test_invalid_as_of_does_not_become_today(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from lawvm.tools import provenance, reconcile

    with pytest.raises(SystemExit) as exc:
        reconcile.main(SimpleNamespace(
            statute_id="2011/805",
            selector="",
            as_of="",
            jurisdiction="fi",
            query_type="in_force",
            json=False,
        ))
    assert exc.value.code == 2
    assert "LAWVM_AS_OF_REQUIRED" in capsys.readouterr().err

    with pytest.raises(ValueError, match="LAWVM_AS_OF_INVALID"):
        reconcile.build_oracle_l1("2011/805", "section:1", "not-a-date")
    with pytest.raises(ValueError, match="LAWVM_AS_OF_REQUIRED"):
        provenance.build_provenance("2011/805", "§3:1", "")

    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("a bad date must not reach the engine")

    monkeypatch.setattr("lawvm.tools.reconcile.main", boom)
    monkeypatch.setattr("lawvm.tools.provenance.main", boom)
    monkeypatch.setattr("lawvm.provision_state.resolve_provision_state", boom)
    for argv in (
        ["lawvm", "reconcile", "2011/805", "--as-of", "not-a-date"],
        ["lawvm", "provenance", "2011/805", "§3:1", "--as-of", "2020-13-40"],
        ["lawvm", "read", "2011/805", "§3:1", "--as-of", "yesterday"],
    ):
        code = _run_cli(monkeypatch, argv)
        assert code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_AS_OF_INVALID") == 3
    assert "not-a-date" in err


def test_timeline_rejects_non_finland_before_replay(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("replay must not run")

    monkeypatch.setattr("lawvm.finland.replay_request.call_replay_xml", boom)
    with pytest.raises(SystemExit) as exc:
        timeline_cli.main(SimpleNamespace(
            statute_id="ukpga/2020/1",
            jurisdiction="uk",
            list=False,
            provision=None,
            as_of=None,
            export=None,
        ))
    assert exc.value.code == 2
    assert "LAWVM_TIMELINE_JURISDICTION_UNSUPPORTED" in capsys.readouterr().err


def test_timeline_provision_zero_or_many_suffixes_exit_2(
    capsys: pytest.CaptureFixture[str],
) -> None:
    one = _section("1", "1")
    two = _section("2", "1")
    timelines = {
        one: ProvisionTimeline(address=one),
        two: ProvisionTimeline(address=two),
    }
    with pytest.raises(SystemExit) as exc:
        timeline_cli._cmd_provision(timelines, "section:1")
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "LAWVM_TIMELINE_PROVISION_UNRESOLVED" in err
    assert "ambiguous_address" in err
    assert "chapter:1/section:1" in err
    assert "chapter:2/section:1" in err
    assert "Lineage" not in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        timeline_cli._cmd_provision({}, "section:9")
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "address_not_found" in err
    assert "candidates:" in err


def test_timeline_unique_suffix_still_resolves(capsys: pytest.CaptureFixture[str]) -> None:
    one = _section("1", "4")
    timeline_cli._cmd_provision(
        {one: ProvisionTimeline(address=one)},
        "section:4",
    )
    out = capsys.readouterr().out
    assert "Lineage of chapter:1/section:4" in out


def test_pit_diff_month_or_day_exits_before_parquet(tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_pit_diff.run_pit_diff(
            provision="1992/734/7",
            t1="2018-01-01",
            t2="2022-06",
            data_dir=str(tmp_path),
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_PIT_DIFF_DATE_PRECISION_IGNORED") == 2
    assert "Using projections" not in err


def test_pit_diff_year_prefix_reaches_parquet_lookup(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_pit_diff.run_pit_diff(
            provision="1992/734/7",
            t1="2018",
            t2="2022",
            data_dir=str(tmp_path),
        )
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "LAWVM_PIT_DIFF_DATE_PRECISION_IGNORED" not in err
    assert "ops.parquet" in err


def test_pit_diff_refs_keep_dates_in_the_named_end_year(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE ops AS
        SELECT * FROM (VALUES
            ('1992/734', '2020/1', 'amend', 'section', '7', '', '')
        ) t(
            statute_id, amendment_id, op_type, target_kind,
            target_section, target_chapter, target_paragraph
        )
        """
    )
    con.execute(
        """
        CREATE TABLE refs AS
        SELECT * FROM (VALUES
            ('1992/734', '1992/734/7', 'BEFORE', 'internal', 'exact', '2019-12-31', NULL),
            ('1992/734', '1992/734/7', 'START', 'internal', 'exact', '2020-01-01', NULL),
            ('1992/734', '1992/734/7', 'END', 'internal', 'exact', NULL, '2024-03-01'),
            ('1992/734', '1992/734/7', 'ENDSTART', 'internal', 'exact', '2024-12-31', NULL),
            ('1992/734', '1992/734/7', 'AFTER', 'internal', 'exact', '2025-01-01', NULL)
        ) t(
            source_statute_id, source_provision_ref_str, target_provision_ref_str,
            cite_kind, cite_confidence, valid_at_start, valid_at_end
        )
        """
    )
    ops_path = str(tmp_path / "ops.parquet")
    refs_path = str(tmp_path / "fi_refs.parquet")
    con.execute(f"COPY ops TO '{ops_path}' (FORMAT PARQUET)")
    con.execute(f"COPY refs TO '{refs_path}' (FORMAT PARQUET)")
    con.close()

    cmd_pit_diff.run_pit_diff(
        provision="1992/734",
        t1="2020",
        t2="2024",
        include_refs=True,
        data_dir=str(tmp_path),
        output_format="json",
    )
    out = capsys.readouterr().out
    assert '"target_provision_ref_str": "START"' in out
    assert '"target_provision_ref_str": "END"' in out
    assert '"target_provision_ref_str": "ENDSTART"' in out
    assert "BEFORE" not in out
    assert "AFTER" not in out


def _refs_where(sql: str) -> str:
    return sql.split(" WHERE ", 1)[1].split(" ORDER BY ", 1)[0]


def test_pit_diff_refs_query_scopes_provision_not_section_prefix() -> None:
    """Section 7 is that ref and its ``/`` descendants, not 70, 71, or 8."""
    section_7 = cmd_pit_diff._build_refs_diff_query(
        refs_expr="refs",
        provision_ref="1992/734/7",
        t1="2020",
        t2="2024",
    )
    where_7 = _refs_where(section_7)
    assert "source_statute_id = '1992/734'" in where_7
    assert "source_provision_ref_str = '1992/734/7'" in where_7
    assert "source_provision_ref_str LIKE '1992/734/7/%'" in where_7
    assert "LIKE '1992/734/7%'" not in where_7
    assert "BETWEEN 2020 AND 2024" in where_7

    where_8 = _refs_where(
        cmd_pit_diff._build_refs_diff_query(
            refs_expr="refs",
            provision_ref="1992/734/8",
            t1="2020",
            t2="2024",
        )
    )
    assert "source_provision_ref_str = '1992/734/8'" in where_8
    assert "1992/734/7" not in where_8

    where_statute = _refs_where(
        cmd_pit_diff._build_refs_diff_query(
            refs_expr="refs",
            provision_ref="1992/734",
            t1="2020",
            t2="2024",
        )
    )
    assert "source_statute_id = '1992/734'" in where_statute
    assert "source_provision_ref_str" not in where_statute
    assert "BETWEEN 2020 AND 2024" in where_statute

    where_num_year = _refs_where(
        cmd_pit_diff._build_refs_diff_query(
            refs_expr="refs",
            provision_ref="711/2022/7",
            t1="2020",
            t2="2024",
        )
    )
    assert "source_statute_id = '711/2022'" in where_num_year
    assert "source_provision_ref_str = '711/2022/7'" in where_num_year
    assert "source_provision_ref_str LIKE '711/2022/7/%'" in where_num_year
    assert "LIKE '711/2022/7%'" not in where_num_year

    with pytest.raises(RuntimeError):
        cmd_pit_diff._build_refs_diff_query(
            refs_expr="refs",
            provision_ref="1992/734/7",
            t1="2020-01-01",
            t2="2024",
        )


def test_pit_diff_refs_like_keeps_underscore_and_percent_literal() -> None:
    """``7_1`` does not match ``7X1``, and ``7%1`` does not match ``7Y1``."""
    duckdb = pytest.importorskip("duckdb")
    underscore = cmd_pit_diff._refs_source_scope("1992/734/7_1")
    percent = cmd_pit_diff._refs_source_scope("1992/734/7%1")
    assert r"LIKE '1992/734/7\_1/%' ESCAPE '\'" in underscore
    assert r"LIKE '1992/734/7\%1/%' ESCAPE '\'" in percent
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE refs AS
        SELECT * FROM (VALUES
            ('1992/734', '1992/734/7_1'),
            ('1992/734', '1992/734/7_1/2'),
            ('1992/734', '1992/734/7X1/2'),
            ('1992/734', '1992/734/7%1'),
            ('1992/734', '1992/734/7%1/2'),
            ('1992/734', '1992/734/7Y1/2')
        ) t(source_statute_id, source_provision_ref_str)
        """
    )
    underscore_rows = con.execute(
        f"SELECT source_provision_ref_str FROM refs WHERE {underscore} ORDER BY 1"
    ).fetchall()
    percent_rows = con.execute(
        f"SELECT source_provision_ref_str FROM refs WHERE {percent} ORDER BY 1"
    ).fetchall()
    con.close()
    assert underscore_rows == [("1992/734/7_1",), ("1992/734/7_1/2",)]
    assert percent_rows == [("1992/734/7%1",), ("1992/734/7%1/2",)]


def test_pit_diff_refs_year_window_reads_a_date_column() -> None:
    """A DATE validity column uses its ISO year. 2020 and 2024 stay in; 2019 stays out."""
    duckdb = pytest.importorskip("duckdb")
    sql = cmd_pit_diff._build_refs_diff_query(
        refs_expr="refs",
        provision_ref="1992/734/7",
        t1="2020",
        t2="2024",
    )
    assert "CAST(SPLIT_PART(CAST(valid_at_start AS VARCHAR), '-', 1) AS INTEGER)" in sql
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE refs AS SELECT * FROM (VALUES
            ('1992/734', '1992/734/7', 'IN', 'internal', 'exact', DATE '2020-01-01', NULL::DATE),
            ('1992/734', '1992/734/7', 'END', 'internal', 'exact', NULL::DATE, DATE '2024-12-31'),
            ('1992/734', '1992/734/7', 'OUT', 'internal', 'exact', DATE '2019-12-31', NULL::DATE)
        ) t(
            source_statute_id, source_provision_ref_str, target_provision_ref_str,
            cite_kind, cite_confidence, valid_at_start, valid_at_end
        )
        """
    )
    rows = con.execute(sql).fetchall()
    con.close()
    targets = sorted(row[2] for row in rows)
    assert targets == ["END", "IN"]


def test_pit_diff_refs_rows_keep_section_descendants_only(
    tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """Emitted ref rows: 7 excludes 8 and 70; 8 excludes 7; the statute has both."""
    duckdb = pytest.importorskip("duckdb")
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE ops AS
        SELECT * FROM (VALUES
            ('1992/734', '2020/1', 'amend', 'section', '7', '', '')
        ) t(
            statute_id, amendment_id, op_type, target_kind,
            target_section, target_chapter, target_paragraph
        )
        """
    )
    con.execute(
        """
        CREATE TABLE refs AS
        SELECT * FROM (VALUES
            ('1992/734', '1992/734/7', 'SEVEN', 'internal', 'exact', '2020-01-01', NULL),
            ('1992/734', '1992/734/7/1', 'CHILD', 'internal', 'exact', '2021-06-01', NULL),
            ('1992/734', '1992/734/8', 'EIGHT', 'internal', 'exact', '2022-01-01', NULL),
            ('1992/734', '1992/734/70', 'SEVENTY', 'internal', 'exact', '2023-01-01', NULL),
            ('1992/734', '1992/734/71', 'SEVENTYONE', 'internal', 'exact', '2023-02-01', NULL),
            ('1992/734', '1992/734/7', 'ENDYEAR', 'internal', 'exact', NULL, '2024-12-31'),
            ('1992/734', '1992/734/7', 'OUTSIDE', 'internal', 'exact', '2019-12-31', NULL),
            ('1992/734', '1992/734/7', 'AFTER', 'internal', 'exact', '2025-01-01', NULL),
            ('2001/1', '2001/1/7', 'OTHER', 'internal', 'exact', '2020-01-01', NULL)
        ) t(
            source_statute_id, source_provision_ref_str, target_provision_ref_str,
            cite_kind, cite_confidence, valid_at_start, valid_at_end
        )
        """
    )
    con.execute(f"COPY ops TO '{tmp_path / 'ops.parquet'}' (FORMAT PARQUET)")
    con.execute(f"COPY refs TO '{tmp_path / 'fi_refs.parquet'}' (FORMAT PARQUET)")
    con.close()

    def emitted(provision: str) -> str:
        capsys.readouterr()
        cmd_pit_diff.run_pit_diff(
            provision=provision,
            t1="2020",
            t2="2024",
            include_refs=True,
            data_dir=str(tmp_path),
            output_format="json",
        )
        return capsys.readouterr().out

    section_7 = emitted("1992/734/7")
    assert '"target_provision_ref_str": "SEVEN"' in section_7
    assert '"target_provision_ref_str": "CHILD"' in section_7
    assert '"target_provision_ref_str": "ENDYEAR"' in section_7
    assert '"source_provision_ref_str": "1992/734/7"' in section_7
    assert '"source_provision_ref_str": "1992/734/7/1"' in section_7
    for excluded in ("EIGHT", "SEVENTY", "SEVENTYONE", "OUTSIDE", "AFTER", "OTHER"):
        assert excluded not in section_7
    assert '"source_provision_ref_str": "1992/734/8"' not in section_7
    assert '"source_provision_ref_str": "1992/734/70"' not in section_7
    assert '"source_provision_ref_str": "1992/734/71"' not in section_7

    section_8 = emitted("1992/734/8")
    assert '"target_provision_ref_str": "EIGHT"' in section_8
    assert '"target_provision_ref_str": "SEVEN"' not in section_8
    assert '"source_provision_ref_str": "1992/734/7"' not in section_8

    section_70 = emitted("1992/734/70")
    assert '"target_provision_ref_str": "SEVENTY"' in section_70
    assert '"target_provision_ref_str": "SEVEN"' not in section_70
    assert '"target_provision_ref_str": "CHILD"' not in section_70
    assert '"source_provision_ref_str": "1992/734/7"' not in section_70

    whole = emitted("1992/734")
    for included in ("SEVEN", "CHILD", "EIGHT", "SEVENTY", "SEVENTYONE", "ENDYEAR"):
        assert f'"target_provision_ref_str": "{included}"' in whole
    for excluded in ("OUTSIDE", "AFTER", "OTHER"):
        assert excluded not in whole


def test_pit_diff_non_finland_exits_before_date_precision() -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_pit_diff.run_pit_diff(
            provision="1992/734/7",
            t1="2020-01-01",
            t2="2024-01-01",
            jurisdiction="uk",
        )
    assert exc.value.code == 1


def test_include_text_matches_section_key_exactly_and_labels_projection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    where = cmd_pit_diff._include_text_section_where("1992/734/7")
    assert "section_key = 'section:7'" in where
    assert "section_key LIKE '%/section:7' ESCAPE '\\'" in where
    assert "section_key = '7'" not in where
    assert "LIKE '%7%'" not in where

    queries: list[str] = []

    class _Result:
        def __init__(self, columns: list[str], rows: list[tuple[Any, ...]]) -> None:
            self.description = [(name,) for name in columns]
            self._rows = rows

        def fetchall(self) -> list[tuple[Any, ...]]:
            return self._rows

    class _Con:
        def execute(self, query: str) -> _Result:
            queries.append(query)
            if "current_projection" in query:
                return _Result(
                    ["text_basis", "statute_id", "section_key", "replay_text"],
                    [("current_projection", "1992/734", "7", "NOW")],
                )
            return _Result(
                [
                    "amendment_id",
                    "op_type",
                    "target_kind",
                    "target_section",
                    "target_chapter",
                    "target_paragraph",
                    "statute_id",
                ],
                [("2020/1", "amend", "section", "7", "", "", "1992/734")],
            )

        def close(self) -> None:
            return None

    class _Duck:
        def connect(self, *_a: Any, **_k: Any) -> _Con:
            return _Con()

    def fake_source(_data_dir: str, name: str) -> str | None:
        if name in {"ops", "sections"}:
            return f"{name}.parquet"
        return None

    monkeypatch.setattr(cmd_pit_diff, "find_source_file", fake_source)
    monkeypatch.setattr(cmd_pit_diff, "source_expr_for_path", lambda path: path)
    monkeypatch.setattr(cmd_pit_diff, "require_duckdb", lambda: _Duck())
    cmd_pit_diff.run_pit_diff(
        provision="1992/734/7",
        t1="2018",
        t2="2022",
        include_text=True,
        data_dir="unused",
    )
    out = capsys.readouterr().out
    assert any(
        "section_key = 'section:7'" in query and "LIKE '%/section:7'" in query
        for query in queries
    )
    assert "Current projection section text (not the t1/t2 state)" in out
    assert "current_projection" in out


def test_include_text_section_leaf_keeps_chapter_paths_and_drops_neighbors() -> None:
    """``7`` reads ``section:7`` and ``chapter:1/section:7``, not ``section:70``."""
    duckdb = pytest.importorskip("duckdb")
    where = cmd_pit_diff._include_text_section_where("1992/734/7_1")
    assert r"LIKE '%/section:7\_1' ESCAPE '\'" in where
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE sections AS SELECT * FROM (VALUES
            ('1992/734', 'section:7', 'SEVEN'),
            ('1992/734', 'chapter:1/section:7', 'CH7'),
            ('1992/734', 'chapter:2/section:7', 'CH2'),
            ('1992/734', 'section:70', 'SEVENTY'),
            ('1992/734', 'chapter:1/section:70', 'CH70'),
            ('1992/734', 'section:7a', 'SEVENA'),
            ('1992/734', 'section:17', 'SEVENTEEN'),
            ('1992/734', 'section:7_1', 'UNDERSCORE'),
            ('1992/734', 'chapter:1/section:7_1', 'CH_UNDERSCORE'),
            ('1992/734', 'section:7X1', 'WILDCARD'),
            ('2001/1', 'section:7', 'OTHER')
        ) t(statute_id, section_key, replay_text)
        """
    )
    seven = cmd_pit_diff._include_text_section_where("1992/734/7")
    underscore = cmd_pit_diff._include_text_section_where("1992/734/7_1")
    seven_rows = con.execute(
        f"SELECT replay_text FROM sections WHERE {seven} ORDER BY 1"
    ).fetchall()
    underscore_rows = con.execute(
        f"SELECT replay_text FROM sections WHERE {underscore} ORDER BY 1"
    ).fetchall()
    con.close()
    assert seven_rows == [("CH2",), ("CH7",), ("SEVEN",)]
    assert underscore_rows == [("CH_UNDERSCORE",), ("UNDERSCORE",)]


def test_topic_and_telos_as_of_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_topic.run_topic(topic="kadmium", as_of="2020-01-01")
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        cmd_telos.run_telos(statute="711/2022", as_of="2020-01-01")
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "LAWVM_TOPIC_AS_OF_UNSUPPORTED" in err
    assert "LAWVM_TELOS_AS_OF_UNSUPPORTED" in err
    assert "Using projections" not in err


def test_topic_fts_total_failure_exits_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "empty.duckdb"
    db.write_text("", encoding="utf-8")

    class _Mod:
        class Error(Exception):
            pass

        def connect(self, *_a: Any, **_k: Any) -> _Mod:
            return self

        def execute(self, _sql: str) -> None:
            raise _Mod.Error("Catalog Error: Table with name fts_main_sections does not exist")

        def close(self) -> None:
            return None

    monkeypatch.setattr(cmd_topic, "require_duckdb", lambda: _Mod())
    with pytest.raises(SystemExit) as exc:
        cmd_topic._run_fts_query(
            db_path=str(db),
            topic="kadmium",
            source_filter_kind="statutes",
        )
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert err.count("LAWVM_TOPIC_FTS_LANE_FAILURE") == 3
    assert "Catalog Error: Table with name fts_main_sections does not exist" in err
    assert "every requested FTS lane failed" in err
    assert "fallback" not in err.lower()


def test_topic_fts_does_not_swallow_non_duckdb_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    db = tmp_path / "empty.duckdb"
    db.write_text("", encoding="utf-8")

    class _Mod:
        class Error(Exception):
            pass

        def connect(self, *_a: Any, **_k: Any) -> _Mod:
            return self

        def execute(self, _sql: str) -> None:
            raise RuntimeError("not a duckdb error")

        def close(self) -> None:
            return None

    monkeypatch.setattr(cmd_topic, "require_duckdb", lambda: _Mod())
    with pytest.raises(RuntimeError, match="not a duckdb error"):
        cmd_topic._run_fts_query(db_path=str(db), topic="kadmium", source_filter_kind="hes")


def test_us_bench_rejects_unforwarded_mode(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(_argv: list[str]) -> int:
        raise AssertionError("US bench must not run")

    monkeypatch.setattr("lawvm.us_federal.bench.main", boom)
    code = _run_cli(monkeypatch, ["lawvm", "bench", "-j", "us", "--mode", "legal_pit"])
    assert code == 2
    err = capsys.readouterr().err
    assert "LAWVM_US_BENCH_FLAG_UNSUPPORTED" in err
    assert "--mode" in err


def test_us_bench_forwards_copied_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, list[str]] = {}

    def fake_main(argv: list[str]) -> int:
        seen["argv"] = argv
        return 0

    monkeypatch.setattr("lawvm.us_federal.bench.main", fake_main)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "bench", "-j", "us", "--corpus", "corpus.csv", "--json"],
    )
    assert code == 0
    assert seen["argv"] == ["--corpus", "corpus.csv", "--json"]


def test_explain_ee_rejects_unread_flags_but_not_defaults(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    called: list[str] = []

    def fake_main(args: Any) -> None:
        called.append(args.oracle_id)

    monkeypatch.setattr("lawvm.tools.ee_explain.main", fake_main)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "explain", "-j", "ee", "2020/1", "--oracle-id", "OID", "--section", "1"],
    )
    assert code == 2
    assert "LAWVM_EE_EXPLAIN_FLAG_UNSUPPORTED" in capsys.readouterr().err
    assert called == []
    code = _run_cli(
        monkeypatch,
        ["lawvm", "explain", "-j", "ee", "2020/1", "--oracle-id", "OID"],
    )
    assert code is None
    assert called == ["OID"]


def test_uk_diff_rejects_unread_flags_and_error_marker(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, Any] = {}

    def fake_dump(statute_id: str, *, compact: bool, section_filter: str | None, db_path: Any) -> str:
        seen.update(
            statute_id=statute_id,
            compact=compact,
            section_filter=section_filter,
            db_path=db_path,
        )
        if seen.get("marker"):
            return "=== ukpga/2020/1 — UK structural review ERROR ===\n"
        return "uk review\n"

    monkeypatch.setattr("lawvm.tools.uk_structural_review.dump_uk_statute", fake_dump)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "diff", "-j", "uk", "ukpga/2020/1", "--mode", "legal_pit"],
    )
    assert code == 2
    assert "LAWVM_UK_DIFF_FLAG_UNSUPPORTED" in capsys.readouterr().err
    assert seen == {}

    code = _run_cli(
        monkeypatch,
        ["lawvm", "diff", "-j", "uk", "ukpga/2020/1", "--address", "section:1", "--all"],
    )
    assert code is None
    assert seen["compact"] is False
    assert seen["section_filter"] == "section:1"
    assert capsys.readouterr().out == "uk review\n"

    seen["marker"] = True
    code = _run_cli(monkeypatch, ["lawvm", "diff", "-j", "uk", "ukpga/2020/1"])
    assert code == 2


def test_uk_replay_show_text_exits_before_uk_replay(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def boom(_args: Any) -> None:
        raise AssertionError("UK replay must not run")

    monkeypatch.setattr("lawvm.tools.uk_replay.main", boom)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "replay", "-j", "uk", "ukpga/2020/1", "--as-of", "2020-01-01", "--show-text"],
    )
    assert code == 2
    assert "LAWVM_REPLAY_UK_SHOW_TEXT_UNSUPPORTED" in capsys.readouterr().err


def test_fi_replay_without_tree_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_replay_xml(*, request: Any, sinks: Any = None) -> Any:
        return SimpleNamespace(title="", ir=None, timelines={})

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    code = _run_cli(
        monkeypatch,
        ["lawvm", "replay", "2013/588", "--as-of", "2026-10-08", "--json"],
    )
    assert code == 2
    assert "LAWVM_REPLAY_TREE_UNAVAILABLE" in capsys.readouterr().err
    code = _run_cli(
        monkeypatch,
        ["lawvm", "replay", "2013/588", "--as-of", "2026-10-08"],
    )
    assert code == 2
    assert capsys.readouterr().err.count("LAWVM_REPLAY_TREE_UNAVAILABLE") == 1


def test_pit_timeline_slashless_ref_matches_statute_id_only() -> None:
    """A ref with no slash is a statute id. ``7`` does not match section 17 or 70."""
    duckdb = pytest.importorskip("duckdb")
    bare = cmd_pit_timeline._build_timeline_query(ops_expr="ops", provision_ref="7")
    section = cmd_pit_timeline._build_timeline_query(
        ops_expr="ops", provision_ref="1992/734/7"
    )
    assert "LIKE" not in bare
    assert "statute_id = '7'" in bare
    where = bare.split(" WHERE ", 1)[1]
    assert "target_section" not in where
    assert "target_section = '7'" in section
    assert "LIKE" not in section
    con = duckdb.connect()
    con.execute(
        """
        CREATE TABLE ops AS SELECT * FROM (VALUES
            ('1992/734', '2020/1', 'amend', 'section', '7', '', ''),
            ('1992/734', '2020/2', 'amend', 'section', '17', '', ''),
            ('1992/734', '2020/3', 'amend', 'section', '70', '', ''),
            ('7', '2020/4', 'amend', 'section', '1', '', '')
        ) t(
            statute_id, amendment_id, op_type, target_kind,
            target_section, target_chapter, target_paragraph
        )
        """
    )
    bare_rows = con.execute(bare).fetchall()
    section_rows = con.execute(section).fetchall()
    con.close()
    assert [row[0] for row in bare_rows] == ["2020/4"]
    assert [row[0] for row in section_rows] == ["2020/1"]


def test_include_amendments_is_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cmd_pit_timeline.run_pit_timeline(
            provision="1992/734/7",
            include_amendments=True,
        )
    assert exc.value.code == 2
    assert "LAWVM_PIT_TIMELINE_INCLUDE_AMENDMENTS_UNSUPPORTED" in capsys.readouterr().err


def test_recipes_use_live_pit_flags() -> None:
    history = next(row for row in cmd_recipes.RECIPES if "pit-timeline" in row["commands"])
    text = "\n".join(history["examples"])
    assert "--provision 1992/734/7" in text
    assert "--since 2018" in text
    assert "--until 2022" in text
    assert "--since 2018-01-01" not in text
    assert "--until 2022-12-31" not in text
    assert "--t1 2018" in text
    assert "--t2 2022" in text
    assert "--address" not in text
    assert "--from-amendment" not in text
    assert "--to-amendment" not in text
    assert "--include-amendments" not in text
