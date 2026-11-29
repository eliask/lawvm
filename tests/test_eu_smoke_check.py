from pathlib import Path
from argparse import Namespace
from types import SimpleNamespace
import importlib.util
import json
import sys
import pytest

from lawvm.core.apply_seam import apply_op
from lawvm.core.ir import LegalAddress
from lawvm.core.mutation_boundary_proof import PerOpMutationBoundaryAudit
from lawvm.core.temporal import TemporalEvent, TemporalOperationSelector, TemporalScope
from lawvm.eu import cellar, pipeline
from lawvm.tools import eu_replay

def _load_smoke_module():
    module_path = Path(__file__).resolve().parents[1] / "scripts" / "eu_replay_smoke_check.py"
    spec = importlib.util.spec_from_file_location("eu_replay_smoke_check", module_path)
    if spec is None or spec.loader is None:  # pragma: no cover
        raise RuntimeError("Unable to load eu_replay_smoke_check module")
    module = importlib.util.module_from_spec(spec)
    sys.modules["eu_replay_smoke_check"] = module
    spec.loader.exec_module(module)
    return module


def test_parse_last_json_line_prefers_final_payload() -> None:
    smoke = _load_smoke_module()

    raw = "DEBUG: fetching\n{\"ok\": true}\n{not-json}\n{\"final\": 1}"
    assert smoke._parse_last_json_line(raw) == {"final": 1}


def test_validate_markdown_output_contract() -> None:
    smoke = _load_smoke_module()

    valid_markdown = "\n".join(
        [
            "# EU Replay Report",
            "",
            "## Summary",
            "",
            "| Metric | Value |",
            "| --- | ---: |",
            "| CELEX | 32016R0679 |",
            "| Ops | 0 |",
            "| Adjudications | 0 |",
        ]
    )
    smoke._validate_markdown_output(valid_markdown)

    invalid_markdown = "\n".join(["No header", "## Summary", "| Metric | Value |"])
    with pytest.raises(AssertionError):
        smoke._validate_markdown_output(invalid_markdown)


def test_run_offline_smoke_supports_markdown_and_text_formats(tmp_path, monkeypatch) -> None:
    smoke = _load_smoke_module()
    calls: list[str] = []

    def _fake_capture(
        _celex: str,
        _cache_dir: object,
        output_format: str,
        pit_date: str | None = None,
    ) -> str:
        calls.append(output_format)
        if output_format == "json":
            return '{"celex":"32016R0679","ops":0,"adjudications":1,"adjudication_kinds":{"eu_replay_parent_not_found":1},"text_duplication_phases":[],"adjudications_data":[{"kind":"eu_replay_parent_not_found","message":"","source_statute":"2026/1","op_id":"op","detail":{}}]}'
        if output_format == "markdown":
            return "# EU Replay Report\n\n## Summary\n\n| Metric | Value |\n| --- | ---: |\n| CELEX | 32016R0679 |\n| Ops | 0 |\n| Adjudications | 1 |\n"
        if output_format == "text":
            return "EU Replay\nCELEX: 32016R0679\nOps: 0\nAdjudications: 1\nKinds:\n  eu_replay_parent_not_found: 1\n"
        raise AssertionError(f"unexpected format: {output_format}")

    monkeypatch.setattr(smoke, "_run_eu_replay_capture", _fake_capture)
    payload = smoke.run_offline_smoke("32016R0679", tmp_path, output_format="markdown")
    assert payload["ops"] == 0
    assert payload["adjudications"] == 1
    assert calls == ["json", "markdown"]

    payload = smoke.run_offline_smoke("32016R0679", tmp_path, output_format="text")
    assert payload["adjudications_data"][0]["kind"] == "eu_replay_parent_not_found"
    assert calls[-1] == "text"


def test_parse_expected_kinds() -> None:
    smoke = _load_smoke_module()

    assert smoke._parse_expected_kinds(["eu_replay_target_not_found=2", "eu_replay_parent_not_found=0"]) == {
        "eu_replay_target_not_found": 2,
        "eu_replay_parent_not_found": 0,
    }

    with pytest.raises(ValueError):
        smoke._parse_expected_kinds(["bad-format"])

    with pytest.raises(ValueError):
        smoke._parse_expected_kinds(["=2"])

    with pytest.raises(ValueError):
        smoke._parse_expected_kinds(["eu_replay_target_not_found=bad"])


def test_parse_expected_kinds_rejects_negative_count() -> None:
    smoke = _load_smoke_module()

    with pytest.raises(ValueError):
        smoke._parse_expected_kinds(["eu_replay_parent_not_found=-1"])


def test_parse_expected_kinds_tolerates_whitespace_around_count() -> None:
    smoke = _load_smoke_module()

    assert smoke._parse_expected_kinds(["eu_replay_target_not_found = 3 "]) == {
        "eu_replay_target_not_found": 3,
    }


def test_main_forwards_cache_dir_argument(monkeypatch, tmp_path) -> None:
    smoke = _load_smoke_module()
    captured: dict[str, object] = {}

    def _fake_capture(
        _celex: str,
        cache_dir: object,
        output_format: str,
        pit_date: str | None = None,
    ) -> str:
        captured["cache_dir"] = str(cache_dir)
        assert output_format == "json"
        assert pit_date is None
        return (
            "{\"celex\":\"32016R0679\",\"ops\":0,\"adjudications\":1,"
            "\"adjudication_kinds\":{\"eu_replay_parent_not_found\":1},"
            "\"text_duplication_phases\":[],"
            "\"adjudications_data\":[{\"kind\":\"eu_replay_parent_not_found\",\"message\":\"parent missing\","
            "\"source_statute\":\"2026/1\",\"op_id\":\"op\",\"detail\":{}}]}"
        )

    monkeypatch.setattr(smoke, "_run_eu_replay_capture", _fake_capture)

    custom_cache = tmp_path / "custom-smoke-cache"
    smoke.main([
        "--celex",
        "32016R0679",
        "--format",
        "json",
        "--cache-dir",
        str(custom_cache),
    ])

    assert captured["cache_dir"] == str(custom_cache)


@pytest.mark.parametrize(
    "output_format,expected_calls",
    [
        ("json", [("32016R0679", "json")]),
        ("markdown", [("32016R0679", "json"), ("32016R0679", "markdown")]),
        ("text", [("32016R0679", "json"), ("32016R0679", "text")]),
    ],
)
def test_main_forwards_expect_kind_cli_to_runner_for_all_formats(
    tmp_path, monkeypatch, output_format: str, expected_calls: list[tuple[str, str]]
) -> None:
    smoke = _load_smoke_module()

    fixture = {
        "json": (
            '{"celex":"32016R0679","ops":0,"adjudications":1,'
            '"adjudication_kinds":{"eu_replay_parent_not_found":1},'
            '"text_duplication_phases":[],'
            '"adjudications_data":[{"kind":"eu_replay_parent_not_found",'
            '"message":"parent missing","source_statute":"2026/1","op_id":"op",'
            '"detail":{"parent_kind":"section"}}]}'
        ),
        "markdown": "# EU Replay Report\n\n## Summary\n\n| Metric | Value |\n| --- | ---: |\n| CELEX | 32016R0679 |\n| Ops | 0 |\n| Adjudications | 1 |\n",
        "text": "EU Replay\nCELEX: 32016R0679\nOps: 0\nAdjudications: 1\nKinds:\n  eu_replay_parent_not_found: 1\n",
    }

    capture_calls: list[tuple[str, str]] = []

    def _fake_capture(
        celex: str,
        cache_dir: object,
        output_format: str,
        pit_date: str | None = None,
    ) -> str:
        assert cache_dir == tmp_path
        assert pit_date is None
        capture_calls.append((celex, output_format))
        return fixture[output_format]

    monkeypatch.setattr(smoke, "_run_eu_replay_capture", _fake_capture)

    exit_code = smoke.main(
        [
            "--celex",
            "32016R0679",
            "--cache-dir",
            str(tmp_path),
            "--format",
            output_format,
            "--expect-kind",
            "eu_replay_parent_not_found=1",
        ]
    )

    assert exit_code == 0
    assert capture_calls == expected_calls


@pytest.mark.parametrize(
    "expect_kind_value,expected_fragment",
    [
        ("bad-format", "--expect-kind expects KIND=COUNT format"),
        ("eu_replay_parent_not_found=not-an-int", "expected integer count"),
        ("=1", "non-empty kind"),
        ("eu_replay_parent_not_found=-1", "non-negative count"),
    ],
)
def test_main_rejects_invalid_expect_kind_cli(
    expect_kind_value: str,
    expected_fragment: str,
    tmp_path,
    monkeypatch,
) -> None:
    smoke = _load_smoke_module()

    def _fake_capture(
        _celex: str,
        _cache_dir: object,
        output_format: str,
        pit_date: str | None = None,
    ) -> str:
        return (
            '{"celex":"32016R0679","ops":0,"adjudications":0,'
            '"adjudication_kinds":{},"text_duplication_phases":[],'
            '"adjudications_data":[]}'
        )

    monkeypatch.setattr(smoke, "_run_eu_replay_capture", _fake_capture)

    with pytest.raises(SystemExit) as exc:
        smoke.main(["--expect-kind", expect_kind_value, "--cache-dir", str(tmp_path)])
    assert expected_fragment in str(exc.value)


def test_run_offline_smoke_forwards_custom_cache_across_formats(tmp_path, monkeypatch) -> None:
    smoke = _load_smoke_module()
    calls: list[str] = []
    captured_cache: list[object] = []

    def _fake_capture(
        _celex: str,
        cache_dir: object,
        output_format: str,
        pit_date: str | None = None,
    ) -> str:
        calls.append(output_format)
        captured_cache.append(cache_dir)
        assert pit_date is None
        if output_format == "json":
            return '{"celex":"32016R0679","ops":0,"adjudications":0,"adjudication_kinds":{},"text_duplication_phases":[],"adjudications_data":[]}'
        if output_format == "markdown":
            return "# EU Replay Report\n\n## Summary\n\n| Metric | Value |\n| --- | ---: |\n| CELEX | 32016R0679 |\n| Ops | 0 |\n| Adjudications | 0 |\n"
        if output_format == "text":
            return "EU Replay\nCELEX: 32016R0679\nOps: 0\nAdjudications: 0\n"
        raise AssertionError(f"unexpected format: {output_format}")

    monkeypatch.setattr(smoke, "_run_eu_replay_capture", _fake_capture)

    custom_cache = tmp_path / "custom-eu-smoke-cache"
    smoke.run_offline_smoke("32016R0679", custom_cache, output_format="json")
    smoke.run_offline_smoke("32016R0679", custom_cache, output_format="markdown")
    smoke.run_offline_smoke("32016R0679", custom_cache, output_format="text")

    assert calls == ["json", "json", "markdown", "json", "text"]
    assert len(captured_cache) == 5
    assert all(str(path) == str(custom_cache) for path in captured_cache)


def test_run_offline_smoke_forwards_pit_date(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()
    captured: dict[str, object] = {}

    class _FakePipeline:
        def __init__(self, cache_dir: Path) -> None:
            self.cache_dir = cache_dir

        def replay_statute(self, celex: str, cutoff_date: str | None = None) -> object:
            captured["celex"] = celex
            captured["pit_date"] = cutoff_date
            return SimpleNamespace(
                celex=celex,
                ops=[],
                adjudications=[],
                timelines={},
                replayed=object(),
            )

    monkeypatch.setattr(smoke.eu_pipeline, "EUReplayPipeline", _FakePipeline)

    smoke.run_offline_smoke("32016R0679", tmp_path, output_format="json", pit_date="2024-12-31")

    assert captured["celex"] == "32016R0679"
    assert captured["pit_date"] == "2024-12-31"


def test_run_offline_smoke_validates_expected_kind_counts(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()

    class _FakePipeline:
        def __init__(self, cache_dir: Path) -> None:
            self.cache_dir = cache_dir

        def replay_statute(self, celex: str, cutoff_date: str | None = None) -> object:
            return SimpleNamespace(
                celex=celex,
                ops=[1, 2],
                adjudications=[
                    SimpleNamespace(
                        kind="eu_replay_parent_not_found",
                        message="parent missing",
                        source_statute="2026/2",
                        op_id="insert-1",
                        blocking=True,
                        phase="replay",
                        detail={"parent_kind": "section", "parent_label": "7"},
                    ),
                    SimpleNamespace(
                        kind="eu_replay_parent_not_found",
                        message="parent missing",
                        source_statute="2026/3",
                        op_id="insert-2",
                        blocking=True,
                        phase="replay",
                        detail={"parent_kind": "section", "parent_label": "8"},
                    ),
                ],
                timelines={"section:1": None},
                replayed=object(),
            )

    monkeypatch.setattr(smoke.eu_pipeline, "EUReplayPipeline", _FakePipeline)

    payload = smoke.run_offline_smoke(
        "32016R0679",
        tmp_path,
        output_format="json",
        expected_kinds={"eu_replay_parent_not_found": 2},
    )
    assert payload["adjudication_kinds"]["eu_replay_parent_not_found"] == 2

    with pytest.raises(AssertionError):
        smoke.run_offline_smoke(
            "32016R0679",
            tmp_path,
            output_format="json",
            expected_kinds={"eu_replay_parent_not_found": 1},
        )


def test_run_offline_smoke_validates_zero_expected_kind(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()

    class _FakePipeline:
        def __init__(self, cache_dir: Path) -> None:
            self.cache_dir = cache_dir

        def replay_statute(self, celex: str, cutoff_date: str | None = None) -> object:
            return SimpleNamespace(
                celex=celex,
                ops=[1],
                adjudications=[
                    SimpleNamespace(
                        kind="eu_replay_parent_not_found",
                        message="parent missing",
                        source_statute="2026/1",
                        op_id="insert-1",
                        blocking=True,
                        phase="replay",
                        detail={"parent_kind": "section", "parent_label": "7"},
                    )
                ],
                timelines={"section:1": None},
                replayed=object(),
            )

    monkeypatch.setattr(smoke.eu_pipeline, "EUReplayPipeline", _FakePipeline)

    payload = smoke.run_offline_smoke(
        "32016R0679",
        tmp_path,
        output_format="json",
        expected_kinds={"eu_replay_target_not_found": 0},
    )
    assert payload["adjudication_kinds"].get("eu_replay_parent_not_found") == 1

    with pytest.raises(AssertionError):
        smoke.run_offline_smoke(
            "32016R0679",
            tmp_path,
            output_format="json",
            expected_kinds={"eu_replay_parent_not_found": 0},
        )


def test_run_offline_smoke_validates_expected_kinds_with_markdown_output(tmp_path, monkeypatch) -> None:
    smoke = _load_smoke_module()
    calls: list[str] = []

    def _fake_capture(
        _celex: str,
        _cache_dir: object,
        output_format: str,
        pit_date: str | None = None,
    ) -> str:
        calls.append(output_format)
        if output_format == "json":
            return (
                "{\"celex\":\"32016R0679\",\"ops\":1,\"adjudications\":1,"
                "\"adjudication_kinds\":{\"eu_replay_parent_not_found\":1},"
                "\"text_duplication_phases\":[],\"adjudications_data\":[{\"kind\":\"eu_replay_parent_not_found\","
                "\"message\":\"parent missing\",\"source_statute\":\"2026/1\",\"op_id\":\"insert-1\","
                "\"detail\":{\"parent_kind\":\"section\",\"parent_label\":\"7\"}}]}"
            )
        return (
            "# EU Replay Report\n\n## Summary\n\n| Metric | Value |\n| --- | ---: |\n| CELEX | 32016R0679 |\n| Ops | 1 |\n| Adjudications | 1 |\n"
        )

    monkeypatch.setattr(smoke, "_run_eu_replay_capture", _fake_capture)

    payload = smoke.run_offline_smoke(
        "32016R0679",
        tmp_path,
        output_format="markdown",
        expected_kinds={"eu_replay_parent_not_found": 1},
    )

    assert calls == ["json", "markdown"]
    assert payload["adjudication_kinds"]["eu_replay_parent_not_found"] == 1


def test_main_exits_non_zero_on_expected_kind_mismatch(monkeypatch) -> None:
    smoke = _load_smoke_module()

    def _fake_capture(_celex: str, _cache_dir: object, output_format: str, pit_date: str | None = None) -> str:
        assert output_format == "json"
        assert pit_date is None
        return (
            "{\"celex\":\"32016R0679\",\"ops\":0,\"adjudications\":1,"
            "\"adjudication_kinds\":{\"eu_replay_parent_not_found\":1},"
            "\"text_duplication_phases\":[],\"adjudications_data\":[{\"kind\":\"eu_replay_parent_not_found\","
            "\"message\":\"parent missing\",\"source_statute\":\"2026/1\",\"op_id\":\"insert-1\","
            "\"detail\":{\"parent_kind\":\"section\",\"parent_label\":\"7\"}}]}"
        )

    monkeypatch.setattr(smoke, "_run_eu_replay_capture", _fake_capture)

    with pytest.raises(SystemExit) as exc:
        smoke.main([
            "--celex",
            "32016R0679",
            "--expect-kind",
            "eu_replay_parent_not_found=0",
        ])
    assert exc.value.code != 0


def test_run_offline_smoke_returns_expected_contract(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()
    payload = smoke.run_offline_smoke("32016R0679", tmp_path)

    assert payload["celex"] == "32016R0679"
    assert payload["ops"] == 0
    assert payload["timelines"] == 4
    assert payload["adjudications"] >= 0
    assert "adjudication_kinds" in payload
    assert set(payload.keys()) >= {
        "celex",
        "ops",
        "adjudications",
        "adjudication_kinds",
        "text_duplication_phases",
        "adjudications_data",
    }


_BASE = "32016R0044"
_AMENDER = "32017R0001"
_REPLACEMENT_FORMEX = b"""<ACT><ENACTING.TERMS>
  <ARTICLE><TI.ART>Article 1</TI.ART><ALINEA>
    <P>Article 2 of Regulation (EU) 2016/44 is replaced by the following:</P>
    <QUOT.S><P>Replacement text for Article 2.</P></QUOT.S>
  </ALINEA></ARTICLE>
</ENACTING.TERMS></ACT>"""
_CORRIGENDUM_XHTML = b"<html><body><p>Article 2 is replaced.</p></body></html>"


def _offline_cellar(
    monkeypatch, base, base_payload, *, amender=_AMENDER, amender_payload=None, formats=("xhtml", "fmx4"),
):
    smoke = _load_smoke_module()
    relations = (
        f"<AMENDED_BY_WORK><URI><IDENTIFIER>{amender}</IDENTIFIER></URI></AMENDED_BY_WORK>"
        if amender_payload is not None else ""
    )

    def notice(request):
        return smoke._manifestation_notice(
            request.celex, formats, relations if request.celex == base else "",
        ), {}

    fetched = []

    def fetch(url, *, accept):
        celex, fmt = url.rsplit("/", 1)[-1].split(".")
        assert fmt == formats[-1]
        fetched.append((celex, fmt))
        assert celex in {base, amender}
        return (base_payload if celex == base else amender_payload), {}

    monkeypatch.setattr(pipeline, "_request_notice", notice)
    monkeypatch.setattr(cellar, "_request_url", fetch)
    return fetched


def _run_replay_cli(celex, cache_dir, *, pit_date=None):
    eu_replay.main(Namespace(celex=celex, cache_dir=str(cache_dir), format="json", pit_date=pit_date))


def test_formex_amender_reaches_cli_and_dated_replay(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()
    fetched = _offline_cellar(monkeypatch, _BASE, smoke._BASELINE_FORMEX, amender_payload=_REPLACEMENT_FORMEX)
    _run_replay_cli(_BASE, tmp_path)
    payload = json.loads(capsys.readouterr().out)
    assert fetched == [(_BASE, "fmx4"), (_AMENDER, "fmx4")]
    assert payload["ops"] == 1
    assert payload["adjudication_kinds"] == {"missing_operation_date": 1}
    with pytest.raises(RuntimeError, match="cannot answer a dated query"):
        _run_replay_cli(_BASE, tmp_path, pit_date="2017-02-01")

    event = TemporalEvent(
        event_id="application",
        kind="commence",
        scope=TemporalScope(target_statute=_BASE),
        target_operation=TemporalOperationSelector(
            source_statute=_AMENDER, operation_id=f"{_AMENDER}-1",
        ),
        effective="2017-02-01",
    )
    replay = pipeline.EUReplayPipeline(cache_dir=tmp_path)
    for date, expected in [
        ("2017-01-31", "Article 2 baseline text."),
        ("2017-02-01", "Replacement text for Article 2."),
    ]:
        result = replay.replay_statute(_BASE, cutoff_date=date, temporal_events=(event,))
        assert result.error is None
        assert result.replayed is not None
        chapter = result.replayed.body.children[0]
        assert chapter.label == "CHAPTER I"
        assert [(article.label, article.text) for article in chapter.children] == [
            ("1", "Article 1 baseline text."), ("2", expected),
        ]
        assert result.ops[0].target == LegalAddress(path=(("article", "2"),))


def test_formex_annex_replacement_reaches_dated_replay(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()
    base = smoke._BASELINE_FORMEX.replace(
        b"</ACT>",
        b"<ANNEX><TITLE><TI>ANNEX II</TI></TITLE><CONTENTS><P>Original II.</P></CONTENTS></ANNEX>"
        b"<ANNEX><TITLE><TI>ANNEX VI</TI></TITLE><CONTENTS><P>Original VI.</P></CONTENTS></ANNEX></ACT>",
    )
    amender = b"""<ACT><ENACTING.TERMS><ARTICLE><TI.ART>Article 1</TI.ART><ALINEA>
      <P>Regulation (EU) 2016/44 is amended as follows:</P>
      <LIST><ITEM><NP><NO.P>(1)</NO.P>
        <TXT>Annex VI is replaced by the text in Annex II to this Regulation.</TXT>
      </NP></ITEM></LIST>
    </ALINEA></ARTICLE></ENACTING.TERMS>
    <ANNEX><TITLE><TI>ANNEX II</TI></TITLE><CONTENTS><P>New text for VI.</P></CONTENTS></ANNEX></ACT>"""
    _offline_cellar(monkeypatch, _BASE, base, amender_payload=amender)

    _run_replay_cli(_BASE, tmp_path)
    payload = json.loads(capsys.readouterr().out)
    assert payload["ops"] == 1
    assert payload["adjudication_kinds"] == {"missing_operation_date": 1}

    annex_vi = LegalAddress(path=(("annex", "VI"),), root="supplements")
    event = TemporalEvent(
        event_id="annex-application",
        kind="commence",
        scope=TemporalScope(target_statute=_BASE, exact_addresses=(annex_vi,)),
        target_operation=TemporalOperationSelector(
            source_statute=_AMENDER, operation_id=f"{_AMENDER}-1.1",
        ),
        effective="2017-02-01",
    )
    observed = []

    def capture_apply(state, op, **kwargs):
        result = apply_op(state, op, **kwargs)
        observed.append((op.target, result))
        return result

    # Supply the existing typed date input at the CLI's replay boundary.
    # Capture that same run's statute since the CLI prints a summary.
    replay_statute = pipeline.EUReplayPipeline.replay_statute
    replays = []

    def replay_with_application_date(self, celex, *, cutoff_date):
        result = replay_statute(self, celex, cutoff_date=cutoff_date, temporal_events=(event,))
        replays.append(result)
        return result

    monkeypatch.setattr(pipeline, "apply_op", capture_apply)
    monkeypatch.setattr(pipeline.EUReplayPipeline, "replay_statute", replay_with_application_date)
    for date, expected in [("2017-01-31", "Original VI."), ("2017-02-01", "New text for VI.")]:
        _run_replay_cli(_BASE, tmp_path, pit_date=date)
        payload = json.loads(capsys.readouterr().out)
        assert (payload["ops"], payload["adjudication_kinds"]) == (1, {})
        result = replays.pop()
        assert result.error is None
        assert [op.target for op in result.ops] == [annex_vi]
        assert result.replayed is not None
        assert result.replayed.body == result.baseline.body
        assert [(node.label, node.text) for node in result.replayed.supplements] == [
            ("II", "Original II."), ("VI", expected),
        ]
        (bound_target, applied), = observed
        observed.clear()
        assert bound_target == annex_vi
        assert applied.applied
        account = applied.invariant_account
        assert account.authorization_assessment_status == "positive_assessment"
        assert account.mutation_boundary_status == "proved"
        proof = account.mutation_boundary_proof
        assert isinstance(proof, PerOpMutationBoundaryAudit)
        # Formex lowers the payload as a schedule. A key-changing replacement
        # is observed at the parent by the shared tree metric.
        assert proof.verdict.changed_paths == ("lawvm_root:supplements",)

    _offline_cellar(monkeypatch, _BASE, base)
    _run_replay_cli(_BASE, tmp_path / "control", pit_date="2017-02-01")
    payload = json.loads(capsys.readouterr().out)
    assert (payload["ops"], payload["adjudication_kinds"]) == (0, {})
    control = replays.pop()
    assert observed == []
    assert control.replayed is not None
    assert control.replayed.body == control.baseline.body
    assert [(node.label, node.text) for node in control.replayed.supplements] == [
        ("II", "Original II."), ("VI", "Original VI."),
    ]


def test_selected_formex_without_operations_is_refused(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()
    fetched = _offline_cellar(monkeypatch, _BASE, smoke._BASELINE_FORMEX, amender_payload=smoke._BASELINE_FORMEX)
    with pytest.raises(RuntimeError, match="eu_replay_empty_operative_extraction"):
        _run_replay_cli(_BASE, tmp_path)
    assert fetched == [(_BASE, "fmx4"), (_AMENDER, "fmx4")]


def test_formex_consolidation_cannot_be_the_replay_baseline(monkeypatch, tmp_path) -> None:
    fetched = _offline_cellar(monkeypatch, _BASE, b"<CONS.ACT><CONS.DOC/></CONS.ACT>")
    result = pipeline.EUReplayPipeline(cache_dir=tmp_path).replay_statute(_BASE)
    assert result.replayed is None
    assert "Refusing to graft consolidation" in result.adjudications[0].message
    assert fetched == [(_BASE, "fmx4")]


def test_formex_consolidation_cannot_supply_amending_operations(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()
    base = smoke._BASELINE_FORMEX.replace(
        b"</ACT>",
        b"<ANNEX><TITLE><TI>ANNEX VI</TI></TITLE><CONTENTS><P>Enacted text.</P></CONTENTS></ANNEX></ACT>",
    )
    # A numbered annex could otherwise take the standalone annex extraction path.
    consolidation = (
        b"<CONS.ACT><CONS.DOC><ANNEX><TITLE><TI>ANNEX VI</TI></TITLE>"
        b"<CONTENTS><P>Consolidated text.</P></CONTENTS></ANNEX></CONS.DOC></CONS.ACT>"
    )
    fetched = _offline_cellar(monkeypatch, _BASE, base, amender_payload=consolidation)
    rule = "eu_fmx4_grammar_consolidation_not_amending_act"

    result = pipeline.EUReplayPipeline(cache_dir=tmp_path).replay_statute(_BASE)
    assert fetched == [(_BASE, "fmx4"), (_AMENDER, "fmx4")]
    assert result.ops == []
    assert result.replayed is None
    assert result.timelines is None
    (finding,) = [row for row in result.adjudications if row.kind == rule]
    assert (finding.source_statute, finding.phase, finding.blocking) == (_AMENDER, "extraction", True)
    assert finding.detail["detail"] == {"source_excerpt": "CONS.ACT"}
    with pytest.raises(RuntimeError, match=rule):
        _run_replay_cli(_BASE, tmp_path)


def test_formex_amender_with_unresolved_instruction_refuses_partial_replay(
    monkeypatch, tmp_path
) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()
    data = _REPLACEMENT_FORMEX.replace(
        b"</ENACTING.TERMS>",
        b"<ARTICLE><TI.ART>Article 3</TI.ART><P>Article 1 is replaced by the following:</P></ARTICLE>"
        b"</ENACTING.TERMS>",
    )
    _offline_cellar(monkeypatch, _BASE, smoke._BASELINE_FORMEX, amender_payload=data)
    with pytest.raises(RuntimeError, match="eu_fmx4_grammar_replace_missing_quoted_block"):
        _run_replay_cli(_BASE, tmp_path)


def test_xhtml_only_baseline_and_residual_still_use_legacy_route(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    base = b'<html><body><p class="oj-ti-art">Article 2</p><p>Legacy baseline.</p></body></html>'
    _offline_cellar(monkeypatch, _BASE, base, formats=("xhtml",))
    _run_replay_cli(_BASE, tmp_path)
    assert json.loads(capsys.readouterr().out)["timelines"] == 2

    fetched = _offline_cellar(monkeypatch, _BASE, base, amender_payload=_CORRIGENDUM_XHTML, formats=("xhtml",))
    with pytest.raises(RuntimeError, match="eu_replay_regex_residual_non_executable"):
        _run_replay_cli(_BASE, tmp_path)
    assert fetched == [(_AMENDER, "xhtml")]


@pytest.mark.parametrize(
    ("celex", "chapter", "section", "article"),
    [
        ("32016R0679", "CHAPTER III", "Section 1", "12"),
        ("32024R1689", "CHAPTER III", "SECTION 1", "6"),
    ],
)
def test_archived_formex_topology_reaches_replay(monkeypatch, tmp_path, celex, chapter, section, article) -> None:
    from farchive import Farchive

    path = Path("data/eu_cellar.farchive")
    if not path.is_file():
        pytest.skip("EU Formex archive unavailable")
    with Farchive(str(path), readonly=True) as archive:
        data = archive.get(f"cellar://celex/{celex}/enacted/eng/fmx4")
    if data is None:
        pytest.skip(f"Archived Formex unavailable for {celex}")
    _offline_cellar(monkeypatch, celex, data)
    result = pipeline.EUReplayPipeline(cache_dir=tmp_path).replay_statute(celex)
    assert result.replayed is not None
    third_chapter = next(node for node in result.replayed.body.children if node.label == chapter)
    first_section = next(node for node in third_chapter.children if node.label == section)
    assert first_section.children[0].label == article
    assert first_section.attrs["heading"]


def test_archived_formex_amendment_agrees_with_dated_consolidation(monkeypatch, tmp_path, capsys) -> None:
    from farchive import Farchive

    from lawvm.core.ir_helpers import irnode_to_text
    from lawvm.core.xml_parse import parse_corpus_xml

    base_celex, amender_celex = "32010R1093", "32018R1717"
    path = Path("data/eu_cellar.farchive")
    if not path.is_file():
        pytest.skip("EU Formex archive unavailable")
    with Farchive(str(path), readonly=True) as archive:
        base = archive.get(f"cellar://celex/{base_celex}/enacted/eng/fmx4")
        amender = archive.get(f"cellar://celex/{amender_celex}/enacted/eng/fmx4")
        consolidation = archive.get(f"cellar://celex/{base_celex}/20190330/eng/fmx4")
    if not (base and amender and consolidation):
        pytest.skip("Archived enacted, amending or consolidated Formex is unavailable")
    _offline_cellar(monkeypatch, base_celex, base, amender=amender_celex, amender_payload=amender)
    _run_replay_cli(base_celex, tmp_path)
    assert json.loads(capsys.readouterr().out)["ops"] == 1

    sentence = "The Authority shall have its seat in Paris, France."
    source = parse_corpus_xml(amender)
    assert "This Regulation shall apply from 30 March 2019" in " ".join(
        " ".join(str(text) for text in source.itertext()).split()
    )
    oracle = parse_corpus_xml(consolidation)
    oracle_article = next(
        el for el in oracle.iter("ARTICLE") if "Article 7" == " ".join(str(el.findtext("TI.ART")).split())
    )
    assert sentence in " ".join("".join(str(text) for text in oracle_article.itertext()).split())
    event = TemporalEvent(
        event_id="application",
        kind="commence",
        scope=TemporalScope(target_statute=base_celex),
        target_operation=TemporalOperationSelector(source_statute=amender_celex, operation_id="32018R1717-1"),
        effective="2019-03-30",
    )
    result = pipeline.EUReplayPipeline(cache_dir=tmp_path).replay_statute(
        base_celex, cutoff_date="2019-03-30", temporal_events=(event,),
    )
    assert result.replayed is not None
    (final_article,) = [
        a for a in result.adjudications if a.kind == "eu_fmx4_grammar_own_final_provision"
    ]
    assert not final_article.blocking and final_article.source_statute == amender_celex
    excerpt = final_article.detail["detail"]["source_excerpt"]
    assert "This Regulation shall apply from 30 March 2019" in " ".join(excerpt.split())
    assert result.temporal_events == (event,)
    assert sentence in irnode_to_text(result.replayed.body)
    assert sentence not in irnode_to_text(result.baseline.body)


def test_run_offline_smoke_stabilizes_adjudication_summary(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("LAWVM_EU_FARCHIVE_DB", raising=False)
    smoke = _load_smoke_module()

    class _FakePipeline:
        def __init__(self, cache_dir: Path) -> None:
            self.cache_dir = cache_dir

        def replay_statute(self, celex: str, cutoff_date: str | None = None) -> object:
            return SimpleNamespace(
                celex=celex,
                ops=[1, 2],
                adjudications=[
                    SimpleNamespace(
                        kind="eu_replay_target_not_found",
                        message="target missing",
                        source_statute="2026/1",
                        op_id="replace-1",
                        blocking=True,
                        phase="replay",
                        detail={"target": "section:9"},
                    ),
                    SimpleNamespace(
                        kind="eu_replay_parent_not_found",
                        message="parent missing",
                        source_statute="2026/2",
                        op_id="insert-1",
                        blocking=True,
                        phase="replay",
                        detail={"parent_kind": "section", "parent_label": "7"},
                    ),
                    SimpleNamespace(
                        kind="eu_replay_target_not_found",
                        message="target missing",
                        source_statute="2026/3",
                        op_id="replace-2",
                        blocking=True,
                        phase="replay",
                        detail={"target": "section:10"},
                    ),
                ],
                timelines={"section:1": None},
                replayed=object(),
            )

    monkeypatch.setattr(smoke.eu_pipeline, "EUReplayPipeline", _FakePipeline)
    payload = smoke.run_offline_smoke("32016R0679", tmp_path)

    assert payload["ops"] == 2
    assert payload["adjudications"] == 3
    assert payload["adjudication_kinds"] == {
        "eu_replay_parent_not_found": 1,
        "eu_replay_target_not_found": 2,
    }
    assert payload["text_duplication_phases"] == []
    assert payload["adjudications_data"][0]["op_id"] == "replace-1"
