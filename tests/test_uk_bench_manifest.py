import csv
import json
import sys
from dataclasses import fields, is_dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.tools import cli, uk_bench
from lawvm.uk_legislation import uk_amendment_replay
from lawvm.uk_legislation.effects import (
    UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID,
    UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID,
    UK_EFFECT_FEED_GENERATION_PAGE_COUNT_MISSING_RULE_ID,
    UKEffectFeedCapture,
    UKEffectFeedCaptureRequiredError,
    UKEffectFeedCutoffDiagnostic,
    UKEffectFeedCutoffDiagnosticError,
    UKEffectFeedPageRevision,
    load_effects_for_statute_from_archive,
    select_effect_feed_for_cutoff,
)

_REPRESENTATIVE = Path(__file__).resolve().parents[1] / (
    "jurisdictions/uk/manifests/corpus_representative.json"
)
_UK_ARCHIVE = resolve_farchive_path(
    "uk_legislation.farchive", explicit_env="LAWVM_UK_LEGISLATION_FARCHIVE_DB",
)[0]
_LEG = "https://www.legislation.gov.uk"
_SID = "ukpga/2000/1"
_BARE = f"{_LEG}/changes/affected/{_SID}/data.feed"
_FIRST = _BARE + "?results-count=50&sort=modified"
_SECOND = _FIRST + "&page=2"
_THIRD = _FIRST + "&page=3"
_ORIGINAL = f"{_LEG}/{_SID}/enacted/data.xml"
_CURRENT = f"{_LEG}/{_SID}/data.xml"
_CLML = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
  <Primary><Body><P1 id="section-1"><Pnumber>1</Pnumber>
    <P1para><Text>Provision text.</Text></P1para>
  </P1></Body></Primary>
</Legislation>"""


def _feed(
    page: int, pages: int, total: int, effect_id: str = "", *, next_query: str = "",
    extra_entries: str = "", extra_next_query: str = "",
) -> bytes:
    entry = f'<entry><ukm:Effect EffectId="{effect_id}"/></entry>' if effect_id else ""
    next_links = "".join(
        f'<link rel="next" href="{query.replace("&", "&amp;")}"/>'
        for query in (next_query, extra_next_query) if query
    )
    return f"""<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation"
        xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"
        xmlns:os="http://a9.com/-/spec/opensearch/1.1/">
      <leg:page>{page}</leg:page><leg:totalPages>{pages}</leg:totalPages>
      <os:totalResults>{total}</os:totalResults>{next_links}{entry}{extra_entries}
    </feed>""".encode()


def _base_xml_pins(archive: Farchive, *, observed_at: datetime | None = None) -> list[dict[str, str]]:
    return [
        {"url": url, "sha256": archive.store(url, _CLML, observed_at=observed_at)}
        for url in (_ORIGINAL, _CURRENT)
    ]


def _manifest_args(
    tmp_path: Path,
    *,
    artifacts: list[dict[str, str]],
    pages: list[dict[str, str]],
) -> list[str]:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"sources": [{
        "id": _SID,
        "artifacts": artifacts,
        "effect_feed_capture": pages,
    }]}), encoding="utf-8")
    return [
        "lawvm", "bench", "-j", "uk", "--manifest", str(manifest),
        "--db", str(tmp_path / "archive.farchive"), "--no-save", "--parallel", "1",
    ]


_PAGE_ONE = (_FIRST, _feed(1, 2, 2, "one", next_query=_SECOND))
_PAGE_TWO = (_SECOND, _feed(2, 2, 2, "two"))
_BASE_PAIR = (_PAGE_ONE, _PAGE_TWO)


@pytest.mark.parametrize(
    ("published", "detail", "rule"),
    [
        pytest.param((_PAGE_ONE,), "missing pages 2", None, id="missing"),
        pytest.param(
            ((_FIRST, _feed(1, 2, 2, "one", next_query=_FIRST)), _PAGE_TWO),
            "next link", None, id="next-page-number",
        ),
        pytest.param(
            ((_FIRST, _feed(1, 2, 2, "one", next_query=_BARE + "?page=2")), _PAGE_TWO),
            "next link", None, id="next-query-family",
        ),
        pytest.param(
            ((_FIRST, _feed(1, 2, 2, "one", next_query=_SECOND, extra_next_query=_SECOND)), _PAGE_TWO),
            "next link", None, id="multiple-next-links",
        ),
        pytest.param(
            ((_BARE, _feed(1, 2, 2, "one", next_query=_BARE + "?page=2")), _PAGE_TWO),
            "locator is outside the selected query family", UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID,
            id="mixed-query-family",
        ),
        pytest.param((_PAGE_TWO, _PAGE_ONE), "first locator does not select page one", None, id="page-two-first"),
        pytest.param(
            ((_FIRST.replace("/2000/1/", "/2000/2/"), _feed(1, 1, 1, "one")),),
            "first locator does not select page one", UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID,
            id="wrong-statute-locator",
        ),
        pytest.param(
            ((_FIRST, _PAGE_ONE[1].replace(b"<feed ", b'<other:feed xmlns:other="urn:other" ')
              .replace(b"</feed>", b"</other:feed>")), _PAGE_TWO),
            "page payload is not an Atom feed", None, id="not-atom",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(1, 2, 2, "two"))),
            "page number does not match", None, id="page-number",
        ),
        pytest.param(
            (*_BASE_PAIR, (_THIRD, _feed(3, 2, 2))),
            "page number does not match", None, id="page-outside-sequence",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(2, 3, 2, "two"))),
            "totalPages does not match page one", None, id="total-pages",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(2, 2, 3, "two"))),
            "totalResults does not match page one", None, id="total-results",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(2, 2, 2, "two", next_query=_THIRD))),
            "final page advertises a next link", None, id="final-next",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(2, 2, 2, "one"))),
            "duplicate effect ID", None, id="duplicate-id",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(2, 2, 2, "two", extra_entries="<entry/>"))),
            "entry must contain one effect with a valid ID", None, id="missing-effect",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(2, 2, 2, " ", extra_entries='<entry><ukm:Effect EffectId="two"/></entry>'))),
            "entry must contain one effect with a valid ID", None, id="blank-effect-id",
        ),
        pytest.param(
            (_PAGE_ONE, (_SECOND, _feed(2, 2, 2, extra_entries=(
                '<entry><ukm:Effect EffectId="two"/><ukm:Effect EffectId="also-two"/></entry>'
            )))),
            "entry must contain one effect with a valid ID", None, id="multiple-effects",
        ),
        pytest.param(
            ((_FIRST, _feed(1, 2, 3, "one", next_query=_SECOND)), (_SECOND, _feed(2, 2, 3, "two"))),
            "declares 3 results but the capture has 2 unique effect IDs", None, id="unique-count",
        ),
        pytest.param(
            ((_FIRST, _feed(1, 0, 1, "one")),),
            "zero-page feed must declare zero results", None, id="nonempty-zero-page",
        ),
        pytest.param(
            ((_FIRST, _feed(1, 1, 1, "one").replace(b"<os:totalResults>1</os:totalResults>", b"")),),
            "did not declare a valid totalResults", None, id="missing-total-results",
        ),
        pytest.param(
            ((_FIRST, _feed(1, 1, 1, "one").replace(b"<leg:totalPages>1</leg:totalPages>", b"")),),
            "did not declare a valid totalPages", UK_EFFECT_FEED_GENERATION_PAGE_COUNT_MISSING_RULE_ID,
            id="missing-total-pages",
        ),
        pytest.param(
            (*_BASE_PAIR, (_FIRST + "&page=1", _PAGE_ONE[1])),
            "duplicate or invalid page locators", UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID, id="duplicate-page",
        ),
        pytest.param(
            (*_BASE_PAIR, (_FIRST + "&page=invalid", _PAGE_TWO[1])),
            "duplicate or invalid page locators", UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID, id="invalid-page",
        ),
        pytest.param((), "no exact effect feed page revisions", None, id="empty-capture"),
    ],
)
def test_manifest_refuses_bad_capture_before_replay(tmp_path, monkeypatch, capsys, published, detail, rule) -> None:
    with Farchive(tmp_path / "archive.farchive") as archive:
        artifacts = _base_xml_pins(archive)
        # Keep an unpinned page two available for the missing-page control.
        archive.store(*_PAGE_TWO)
        pages = [{"url": url, "sha256": archive.store(url, body)} for url, body in published]
    args = _manifest_args(tmp_path, artifacts=artifacts, pages=pages)
    monkeypatch.setattr(sys, "argv", [*args, "--replay", "--source-first-candidate"])

    cli.main()

    out = capsys.readouterr().out
    assert "declared=1 scored=0 withheld=1" in out
    assert detail in out.split(f"{_SID} [ukpga] withheld:")[1]
    assert f"Effect-feed rejection rules: {rule or UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID}=1" in out


def test_manifest_refuses_revision_bound_only_to_another_locator(tmp_path, monkeypatch, capsys) -> None:
    with Farchive(tmp_path / "archive.farchive") as archive:
        artifacts = _base_xml_pins(archive)
        first = archive.store(*_PAGE_ONE)
        wrong_locator = archive.store(_BARE, _PAGE_TWO[1])
    args = _manifest_args(tmp_path, artifacts=artifacts, pages=[
        {"url": _FIRST, "sha256": first}, {"url": _SECOND, "sha256": wrong_locator},
    ])
    monkeypatch.setattr(sys, "argv", [*args, "--replay", "--source-first-candidate"])

    cli.main()

    out = capsys.readouterr().out
    assert "declared=1 scored=0 withheld=1" in out
    assert "pinned page revision is missing" in out.split(f"{_SID} [ukpga] withheld:")[1]


def test_empty_pinned_capture_reaches_replay_after_archive_refresh(tmp_path, monkeypatch, capsys) -> None:
    with Farchive(tmp_path / "archive.farchive") as archive:
        artifacts = _base_xml_pins(archive)
        pinned = archive.store(
            _FIRST, _feed(1, 0, 0), observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        archive.store(
            _FIRST, _feed(1, 1, 1, extra_entries=(
                '<entry><ukm:Effect EffectId="new" Type="words substituted" Applied="true" '
                'AffectedURI="http://www.legislation.gov.uk/id/ukpga/2000/1" AffectedProvisions="s. 1" '
                'AffectingURI="http://www.legislation.gov.uk/id/ukpga/2001/1" '
                'AffectingProvisions="s. 1"/></entry>'
            )),
            observed_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
        )
        assert [e.effect_id for e in load_effects_for_statute_from_archive(_SID, archive)] == ["new"]
    args = _manifest_args(tmp_path, artifacts=artifacts, pages=[{"url": _FIRST, "sha256": pinned}])
    monkeypatch.setattr(sys, "argv", [*args, "--replay", "--source-first-candidate", "--require-source-closure"])

    preloaded_effect_ids = []
    reloaded_effect_ids = []
    compile_ops = uk_amendment_replay.UKReplayPipeline.compile_ops_for_statute

    def record_compile_input(pipeline, *args: Any, **kwargs: Any) -> Any:
        effects = kwargs["preloaded_effects"]
        if effects is not None:
            preloaded_effect_ids.append(tuple(effect.effect_id for effect in effects))
        return compile_ops(pipeline, *args, **kwargs)

    def record_compile_reload(*args: Any, **kwargs: Any) -> Any:
        effects = load_effects_for_statute_from_archive(*args, **kwargs)
        reloaded_effect_ids.extend(effect.effect_id for effect in effects)
        return effects

    monkeypatch.setattr(uk_amendment_replay.UKReplayPipeline, "compile_ops_for_statute", record_compile_input)
    monkeypatch.setattr(uk_amendment_replay, "load_effects_for_statute_from_archive", record_compile_reload)

    cli.main()

    out = capsys.readouterr().out
    assert "statuses={'not_required': 1}" in out
    assert "declared=1 scored=1 withheld=0" in out
    assert preloaded_effect_ids == [()]
    assert reloaded_effect_ids == []


@pytest.mark.parametrize(("locator", "side"), [(_ORIGINAL, "enacted"), (_CURRENT, "oracle")])
def test_manifest_base_xml_refresh_fails_source_closure(tmp_path, monkeypatch, capsys, locator, side) -> None:
    with Farchive(tmp_path / "archive.farchive") as archive:
        artifacts = _base_xml_pins(archive, observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        archive.store(
            locator, _CLML.replace(b"Provision text.", b"Changed provision text."),
            observed_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
        )
        pinned = archive.store(_FIRST, _feed(1, 0, 0))
    args = _manifest_args(tmp_path, artifacts=artifacts, pages=[{"url": _FIRST, "sha256": pinned}])
    replay_args = [*args, "--replay", "--source-first-candidate"]
    monkeypatch.setattr(sys, "argv", [*replay_args, "--require-source-closure"])

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert exc.value.code == 2
    gate = capsys.readouterr()
    assert f"{side}_source_hash_mismatch" in gate.err
    assert "Source-closure gate: PASS" not in gate.out
    monkeypatch.setattr(sys, "argv", replay_args)

    cli.main()

    out = capsys.readouterr().out
    assert "declared=1 scored=0 withheld=1" in out
    assert f"revision mismatch in archive ({locator})" in out


def test_manifest_routes_json_only_through_manifest_flag(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "bench", "-j", "uk", "--corpus", str(tmp_path / "manifest.json"),
    ])

    with pytest.raises(SystemExit) as exc:
        cli.main()

    assert exc.value.code == 2
    assert "use --manifest" in capsys.readouterr().err


def test_enacted_manifest_reports_capture_refusal_and_unfiltered_fallback(tmp_path, monkeypatch, capsys) -> None:
    with Farchive(tmp_path / "archive.farchive") as archive:
        artifacts = _base_xml_pins(archive)
        pinned = archive.store(*_PAGE_ONE)
    args = _manifest_args(tmp_path, artifacts=artifacts, pages=[{"url": _FIRST, "sha256": pinned}])
    monkeypatch.setattr(sys, "argv", args)

    cli.main()

    out = capsys.readouterr().out
    assert "No enacted comparisons were available." in out
    assert "Enacted comparison summary" not in out
    assert "Scored OK: 0" in out
    assert "declared=1 scored=0 withheld=1" in out
    assert (
        f"{_SID} [ukpga] withheld: The selected UK effect feed capture is missing pages 2."
        " (unfiltered fallback enacted EID score 100.0%)"
    ) in out

    monkeypatch.setattr(sys, "argv", [*args, "--no-commencement"])

    cli.main()

    out = capsys.readouterr().out
    assert "Enacted comparison summary (unfiltered EIDs)" in out
    assert "declared=1 scored=1 withheld=0" in out
    assert f"{_SID} [ukpga] scored (enacted EIDs: unfiltered) — effect feed unavailable" in out


@pytest.mark.parametrize("has_lens_column", [True, False], ids=["current-csv", "earlier-csv"])
def test_saved_manifest_keeps_commencement_score_and_withheld_disposition(
    tmp_path, monkeypatch, capsys, has_lens_column,
) -> None:
    withheld_id = "ukpga/2000/2"
    withheld_query = _FIRST.replace(_SID, withheld_id)
    withheld_feed = _feed(1, 2, 2, "only-page-one", next_query=_SECOND.replace(_SID, withheld_id))
    commencement = _feed(1, 1, 1, extra_entries=(
        '<entry><ukm:Effect EffectId="commence-one" Type="coming into force" Applied="true" '
        'AffectedProvisions="s. 1"><ukm:InForceDates><ukm:InForce Date="2000-07-01" '
        'Applied="true"/></ukm:InForceDates></ukm:Effect></entry>'
    ))
    extra_section = b'<P1 id="section-2"><Pnumber>2</Pnumber><P1para><Text>Second provision.</Text></P1para></P1>'
    manifest = tmp_path / "manifest.json"
    archive_path = tmp_path / "archive.farchive"
    with Farchive(archive_path) as archive:
        sources = []
        for statute_id, enacted, current, feed, query in (
            (_SID, _CLML.replace(b"</Body>", extra_section + b"</Body>"), _CLML, commencement, _FIRST),
            (
                withheld_id, _CLML, _CLML.replace(b'section-1"><Pnumber>1', b'section-3"><Pnumber>3'),
                withheld_feed, withheld_query,
            ),
        ):
            artifacts = [
                {"url": url, "sha256": archive.store(url, body)}
                for url, body in (
                    (f"{_LEG}/{statute_id}/enacted/data.xml", enacted),
                    (f"{_LEG}/{statute_id}/data.xml", current),
                )
            ]
            sources.append({
                "id": statute_id,
                "artifacts": artifacts,
                "effect_feed_capture": [{"url": query, "sha256": archive.store(query, feed)}],
            })
    manifest.write_text(json.dumps({"sources": sources}), encoding="utf-8")

    monkeypatch.setattr(uk_bench, "_BENCH_DIR", tmp_path / "runs")
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", tmp_path / "history.csv")
    cli_args = ["lawvm", "bench", "-j", "uk"]
    monkeypatch.setattr(sys, "argv", [
        *cli_args, "--manifest", str(manifest), "--db", str(archive_path),
        "--label", "manifest-roundtrip", "--parallel", "1",
    ])
    cli.main()
    live = capsys.readouterr().out
    assert "declared=2 scored=1 withheld=1" in live
    withheld_line = (
        f"  {withheld_id} [ukpga] withheld: The selected UK effect feed capture is missing pages 2."
        " (unfiltered fallback enacted EID score 0.0%)"
    )
    assert withheld_line in live
    diagnostic_rows = [
        json.loads(line)
        for line in uk_bench._bench_diagnostics_path("manifest-roundtrip").read_text(encoding="utf-8").splitlines()
    ]
    rejection = next(
        row["record"] for row in diagnostic_rows
        if row["statute_id"] == withheld_id and row["diagnostic_lane"] == "effect_feed"
    )
    assert rejection["missing_pages"] == [2]
    assert rejection["page_revisions"] == [{
        "locator": withheld_query,
        "sha256": sha256(withheld_feed).hexdigest(),
    }]

    monkeypatch.setattr(sys, "argv", [*cli_args, "--history"])
    cli.main()
    history = capsys.readouterr().out
    assert "manifest-roundtrip: score=100.0% mode=commencement ok=1/2" in history
    assert "perfect=1 raw=50.0%" in history

    if not has_lens_column:
        run_csv = tmp_path / "runs" / "manifest-roundtrip.csv"
        with run_csv.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            del row["manifest_enacted_lens"]
        with run_csv.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    monkeypatch.setattr(sys, "argv", [*cli_args, "--show", "manifest-roundtrip"])
    cli.main()
    show = capsys.readouterr().out
    assert "Total: 2, Scored OK: 1" in show
    assert "declared=2 scored=1 withheld=1" in show
    assert "Enacted comparison summary (in-force EIDs)" in show
    assert "Enacted comparison summary (unfiltered fallback EIDs)" not in show
    assert "Worst 1 core rows (by unfiltered EID score):" in show
    worst_rows = show.split("Worst 1 core rows", 1)[1].split("\n\n", 1)[0]
    assert f"{_SID} " in worst_rows
    assert withheld_id not in worst_rows
    assert show.count(withheld_line) == 1

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "manifest-roundtrip", "manifest-roundtrip"])
    cli.main()
    compare = capsys.readouterr().out
    assert "Score mode: commencement -> commencement" in compare
    assert "Common statutes: 1" in compare
    assert "Average: 100.0% -> 100.0%" in compare
    assert "declared=2 scored=1 withheld=1" in compare
    assert withheld_line in compare


def test_saved_manifest_compare_refuses_cross_lens_and_compares_same_lens(
    tmp_path, monkeypatch, capsys,
) -> None:
    manifest = tmp_path / "manifest.json"
    archive_path = tmp_path / "archive.farchive"
    commencement = _feed(1, 1, 1, extra_entries=(
        '<entry><ukm:Effect EffectId="commence-one" Type="coming into force" Applied="true" '
        'AffectedProvisions="s. 1"><ukm:InForceDates><ukm:InForce Date="2000-07-01" '
        'Applied="true"/></ukm:InForceDates></ukm:Effect></entry>'
    ))
    extra_section = b'<P1 id="section-2"><Pnumber>2</Pnumber><P1para><Text>Second provision.</Text></P1para></P1>'
    with Farchive(archive_path) as archive:
        artifacts = [
            {"url": url, "sha256": archive.store(url, body)}
            for url, body in (
                (f"{_LEG}/{_SID}/enacted/data.xml", _CLML.replace(b"</Body>", extra_section + b"</Body>")),
                (f"{_LEG}/{_SID}/data.xml", _CLML),
            )
        ]
        pages = [{"url": _FIRST, "sha256": archive.store(_FIRST, commencement)}]
    manifest.write_text(json.dumps({
        "sources": [{"id": _SID, "artifacts": artifacts, "effect_feed_capture": pages}],
    }), encoding="utf-8")

    monkeypatch.setattr(uk_bench, "_BENCH_DIR", tmp_path / "runs")
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", tmp_path / "history.csv")
    cli_args = ["lawvm", "bench", "-j", "uk"]
    monkeypatch.setattr(sys, "argv", [
        *cli_args, "--manifest", str(manifest), "--db", str(archive_path),
        "--no-commencement", "--label", "raw-baseline", "--parallel", "1",
    ])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(sys, "argv", [
        *cli_args, "--manifest", str(manifest), "--db", str(archive_path),
        "--label", "inforce-current", "--parallel", "1",
    ])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(sys, "argv", [
        *cli_args, "--manifest", str(manifest), "--db", str(archive_path),
        "--label", "inforce-second", "--parallel", "1",
    ])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "raw-baseline", "inforce-current"])
    cli.main()
    cross_lens = capsys.readouterr().out
    assert "ERROR:" in cross_lens
    assert "Average:" not in cross_lens
    assert "Improved:" not in cross_lens

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "inforce-current", "inforce-second"])
    cli.main()
    same_lens = capsys.readouterr().out
    assert "ERROR:" not in same_lens
    assert "Average: 100.0% -> 100.0%" in same_lens
    assert "Common statutes: 1" in same_lens


def test_saved_manifest_compare_refuses_cross_lens_replay_and_allows_mixed_common_lanes(
    tmp_path, monkeypatch, capsys,
) -> None:
    manifest = tmp_path / "manifest.json"
    archive_path = tmp_path / "archive.farchive"
    commencement = _feed(1, 1, 1, extra_entries=(
        '<entry><ukm:Effect EffectId="commence-one" Type="coming into force" Applied="true" '
        'AffectedProvisions="s. 1"><ukm:InForceDates><ukm:InForce Date="2000-07-01" '
        'Applied="true"/></ukm:InForceDates></ukm:Effect></entry>'
    ))
    with Farchive(archive_path) as archive:
        artifacts = [
            {"url": url, "sha256": archive.store(url, _CLML)}
            for url in (f"{_LEG}/{_SID}/enacted/data.xml", f"{_LEG}/{_SID}/data.xml")
        ]
        pages = [{"url": _FIRST, "sha256": archive.store(_FIRST, commencement)}]
    manifest.write_text(json.dumps({
        "sources": [{"id": _SID, "artifacts": artifacts, "effect_feed_capture": pages}],
    }), encoding="utf-8")

    monkeypatch.setattr(uk_bench, "_BENCH_DIR", tmp_path / "runs")
    monkeypatch.setattr(uk_bench, "_HISTORY_CSV", tmp_path / "history.csv")
    cli_args = ["lawvm", "bench", "-j", "uk"]
    monkeypatch.setattr(sys, "argv", [
        *cli_args, "--manifest", str(manifest), "--db", str(archive_path),
        "--label", "base-inforce", "--parallel", "1",
    ])
    cli.main()
    capsys.readouterr()

    base_csv = tmp_path / "runs" / "base-inforce.csv"
    with base_csv.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        base_rows = list(reader)

    def _write_run(label: str, rows: list[dict[str, str]]) -> None:
        all_fields = list(dict.fromkeys([*fieldnames, *(key for row in rows for key in row)]))
        with (tmp_path / "runs" / f"{label}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=all_fields)
            writer.writeheader()
            writer.writerows(rows)

    replay_inforce = [dict(base_rows[0], replay_score="0.80", replay_commencement_score="0.90", manifest_enacted_lens="in-force")]
    replay_raw = [dict(base_rows[0], replay_score="0.75", replay_commencement_score="", manifest_enacted_lens="in-force")]
    _write_run("replay-inforce", replay_inforce)
    _write_run("replay-raw", replay_raw)

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "replay-inforce", "replay-raw"])
    cli.main()
    replay_mismatch = capsys.readouterr().out
    assert "ERROR: incompatible comparison lanes across common statutes" in replay_mismatch
    assert f"{_SID} (replay-commencement/in-force vs replay-raw/unfiltered)" in replay_mismatch
    assert "Average:" not in replay_mismatch
    assert "Improved:" not in replay_mismatch

    # Same score row (n_commenced_eids=0 enacted fallback + positive replay_commencement_score)
    # encoded in both legacy and manifest CSVs must compare cleanly as replay-commencement/in-force.
    replay_comm_zero_enacted_legacy = uk_bench._BenchResult(
        statute_id=_SID,
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=2,
        n_oracle_eids=1,
        n_common=1,
        score=0.50,
        commencement_score=-1.0,
        n_commenced_eids=0,
        replay_score=0.75,
        replay_commencement_score=0.85,
        bench_status="OK",
    )
    uk_bench._save_results([replay_comm_zero_enacted_legacy], "legacy-replay-comm-zero-enacted")
    capsys.readouterr()
    _write_run(
        "manifest-replay-comm-zero-enacted",
        [
            dict(
                base_rows[0],
                score="0.5000",
                raw_score="0.5000",
                n_commenced_eids="0",
                replay_score="0.7500",
                replay_commencement_score="0.8500",
                manifest_enacted_lens="unfiltered fallback",
            )
        ],
    )
    for left, right in (
        ("legacy-replay-comm-zero-enacted", "manifest-replay-comm-zero-enacted"),
        ("manifest-replay-comm-zero-enacted", "legacy-replay-comm-zero-enacted"),
    ):
        monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", left, right])
        cli.main()
        replay_comm_same = capsys.readouterr().out
        assert "ERROR:" not in replay_comm_same
        assert "Common statutes: 1" in replay_comm_same
        assert "Average: 85.0% -> 85.0%" in replay_comm_same

    extra_raw = dict(
        base_rows[0],
        statute_id="ukpga/1999/1",
        score="0.50",
        raw_score="0.50",
        n_commenced_eids="0",
        manifest_enacted_lens="unfiltered fallback",
    )
    _write_run("mixed-inforce", [dict(base_rows[0]), extra_raw])

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "mixed-inforce", "base-inforce"])
    cli.main()
    mixed_ok = capsys.readouterr().out
    assert "ERROR:" not in mixed_ok
    assert "Score mode: mixed -> commencement" in mixed_ok
    assert "Common statutes: 1" in mixed_ok
    assert "Average: 100.0% -> 100.0%" in mixed_ok

    legacy_fields = [
        name for name in fieldnames
        if name not in {"manifest_disposition", "manifest_withheld_reason", "manifest_enacted_lens", "raw_score"}
    ]
    all_legacy_fields = list(dict.fromkeys([*legacy_fields, "replay_score", "replay_commencement_score"]))
    legacy_common_replay = {k: v for k, v in replay_inforce[0].items() if k in set(all_legacy_fields)}
    legacy_extra_raw = {k: v for k, v in extra_raw.items() if k in set(all_legacy_fields)}
    legacy_extra_raw.update({"score": "0.50", "replay_score": "", "replay_commencement_score": ""})
    with (tmp_path / "runs" / "legacy-mixed-replay.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=all_legacy_fields)
        writer.writeheader()
        writer.writerows([legacy_common_replay, legacy_extra_raw])

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "legacy-mixed-replay", "replay-inforce"])
    cli.main()
    legacy_ok = capsys.readouterr().out
    assert "ERROR:" not in legacy_ok
    assert "Score mode: mixed replay/raw -> replay-primary" in legacy_ok
    assert "Common statutes: 1" in legacy_ok
    assert "Average: 90.0% -> 90.0%" in legacy_ok

    manifest_extra_raw = dict(extra_raw, replay_score="", replay_commencement_score="")
    _write_run("manifest-with-extra-raw", [dict(replay_inforce[0]), manifest_extra_raw])
    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "legacy-mixed-replay", "manifest-with-extra-raw"])
    cli.main()
    shared_mixed_err = capsys.readouterr().out
    assert "ERROR: baseline mixes replay-primary rows" in shared_mixed_err
    assert "Average:" not in shared_mixed_err

    # Writer -> loader -> comparator roundtrip: a legacy commencement CSV with
    # n_commenced_eids=0 (raw fallback under a raw_score column) must not masquerade
    # as in-force against a manifest in-force run, while two --no-commencement runs match.
    legacy_commenced = uk_bench._BenchResult(
        statute_id="ukpga/1999/1",
        act_type="ukpga",
        year=1999,
        n_effects=1,
        n_enacted_eids=2,
        n_oracle_eids=2,
        n_common=2,
        score=0.80,
        commencement_score=0.80,
        n_commenced_eids=2,
        bench_status="OK",
    )
    legacy_fallback = uk_bench._BenchResult(
        statute_id=_SID,
        act_type="ukpga",
        year=2000,
        n_effects=1,
        n_enacted_eids=2,
        n_oracle_eids=1,
        n_common=1,
        score=0.50,
        commencement_score=-1.0,
        n_commenced_eids=0,
        bench_status="OK",
    )
    uk_bench._save_results([legacy_commenced, legacy_fallback], "legacy-writer-fallback")
    capsys.readouterr()

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "legacy-writer-fallback", "base-inforce"])
    cli.main()
    fallback_refused = capsys.readouterr().out
    assert f"ERROR: incompatible comparison lanes across common statutes ({_SID} (raw/unfiltered vs commencement/in-force))" in fallback_refused
    assert "Average:" not in fallback_refused

    uk_bench._save_results([legacy_fallback], "legacy-writer-unfiltered")
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", [
        *cli_args, "--manifest", str(manifest), "--db", str(archive_path),
        "--no-commencement", "--label", "manifest-nocomm", "--parallel", "1",
    ])
    cli.main()
    capsys.readouterr()

    monkeypatch.setattr(sys, "argv", [*cli_args, "--compare", "legacy-writer-unfiltered", "manifest-nocomm"])
    cli.main()
    both_unfiltered = capsys.readouterr().out
    assert "ERROR:" not in both_unfiltered
    assert "Common statutes: 1" in both_unfiltered
    assert "Average: 50.0% -> 100.0%" in both_unfiltered


def test_selected_capture_parses_pages_in_numbered_order(tmp_path: Path) -> None:
    third = _FIRST + "&page=3"
    with Farchive(tmp_path / "archive.farchive") as archive:
        capture = UKEffectFeedCapture((
            UKEffectFeedPageRevision(
                _FIRST, archive.store(_FIRST, _feed(1, 3, 3, "one", next_query=_SECOND)),
            ),
            UKEffectFeedPageRevision(third, archive.store(third, _feed(3, 3, 3, "three"))),
            UKEffectFeedPageRevision(
                _SECOND, archive.store(_SECOND, _feed(2, 3, 3, "two", next_query=third)),
            ),
        ))
        effects = load_effects_for_statute_from_archive(_SID, archive, capture=capture)

    assert [effect.effect_id for effect in effects] == ["one", "two", "three"]


def _explicit_capture(diagnostic: UKEffectFeedCutoffDiagnostic) -> UKEffectFeedCapture:
    """State a diagnostic's observed page bytes as an exact capture.

    The selector never hands its result to the ordinary loader. A caller that
    wants effect rows from archived bytes names those bytes here, exactly as a
    manifest capture does, and owns the claim that these pins are the ones it
    reads. The selector's observation stays a diagnostic either way.
    """
    return UKEffectFeedCapture(tuple(
        UKEffectFeedPageRevision(item.locator, item.sha256)
        for item in diagnostic.observations
    ))


def _ordinary_captures(value: Any) -> list[UKEffectFeedCapture]:
    """Collect every UKEffectFeedCapture a value exposes through its declared fields."""
    found: list[UKEffectFeedCapture] = []
    seen: set[int] = set()

    def walk(item: Any) -> None:
        if id(item) in seen:
            return
        seen.add(id(item))
        if isinstance(item, UKEffectFeedCapture):
            found.append(item)
        elif is_dataclass(item) and not isinstance(item, type):
            for declared in fields(item):
                walk(getattr(item, declared.name))
        elif type(item) is tuple:
            for element in item:
                walk(element)
        elif type(item) is dict:
            for element in item.values():
                walk(element)

    walk(value)
    return found


class _UntouchedArchive:
    """An archive stand-in that fails the test on any use of it."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"ordinary loading touched the archive attribute {name!r}")


def test_effect_feed_cutoff_immediately_before_unix_epoch(tmp_path: Path) -> None:
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    cutoff = epoch - timedelta(microseconds=1)
    with Farchive(tmp_path / "epoch-cutoff.farchive") as archive:
        previous = archive.store(
            _FIRST, _feed(1, 1, 1, "previous"), observed_at=epoch - timedelta(milliseconds=1),
        )
        successor = archive.store(_FIRST, _feed(1, 1, 1, "successor"), observed_at=epoch)

        historical = select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)
        assert historical.observations[0].sha256 == previous
        assert historical.observations[0].observed_until == epoch
        effects = load_effects_for_statute_from_archive(
            _SID, archive, capture=_explicit_capture(historical),
        )
        assert [effect.effect_id for effect in effects] == ["previous"]

        at_epoch = select_effect_feed_for_cutoff(_SID, archive, cutoff=epoch)
        assert at_epoch.observations[0].sha256 == successor
        assert at_epoch.observations[0].observed_from == epoch


def test_effect_feed_selection_carrier_enforces_half_open_interval(tmp_path: Path) -> None:
    start = datetime(2026, 6, 1, tzinfo=timezone.utc)
    end = start + timedelta(seconds=1)
    with Farchive(tmp_path / "selection-interval.farchive") as archive:
        archive.store(_FIRST, _feed(1, 1, 1, "first"), observed_at=start)
        archive.store(_FIRST, _feed(1, 1, 1, "next"), observed_at=end)
        diagnostic = select_effect_feed_for_cutoff(_SID, archive, cutoff=start)

    assert diagnostic.observations[0].observed_from == start
    assert diagnostic.observations[0].observed_until == end
    replace(diagnostic, cutoff=end - timedelta(microseconds=1))
    with pytest.raises(ValueError, match="observation does not contain the cutoff"):
        replace(diagnostic, cutoff=end)
    with pytest.raises(ValueError, match="observation does not contain the cutoff"):
        replace(diagnostic, cutoff=start - timedelta(microseconds=1))


def test_effect_feed_only_validates_locators_active_at_cutoff(tmp_path: Path) -> None:
    cutoff = datetime(2026, 6, 1, tzinfo=timezone.utc)
    future = cutoff + timedelta(seconds=3)
    malformed = _FIRST + "&page=not-a-page"
    with Farchive(tmp_path / "future-page.farchive") as archive:
        archive.store(_FIRST, _feed(1, 1, 1, "historical"), observed_at=cutoff)
        before = select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)

        archive.store(malformed, _feed(1, 1, 1, "invalid"), observed_at=future)
        after = select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)
        assert after == before
        effects = load_effects_for_statute_from_archive(
            _SID, archive, capture=_explicit_capture(after),
        )
        assert [effect.effect_id for effect in effects] == ["historical"]

        with pytest.raises(UKEffectFeedCutoffDiagnosticError, match="invalid effect feed page locator") as failure:
            select_effect_feed_for_cutoff(_SID, archive, cutoff=future)
        assert malformed in str(failure.value)


def test_effect_feed_cutoff_refuses_overlapping_spans(tmp_path: Path) -> None:
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    cutoff = epoch + timedelta(seconds=1)
    with Farchive(tmp_path / "overlap.farchive") as archive:
        old = archive.store(_FIRST, _feed(1, 1, 1, "old"), observed_at=epoch)
        new = archive.store(_FIRST, _feed(1, 1, 1, "new"), observed_at=cutoff)
        # Corrupt the scratch index so both spans cover the cutoff.
        archive._conn.execute(
            "UPDATE locator_span SET observed_until = ? WHERE locator = ? AND digest = ?",
            (2000, _FIRST, old),
        )
        with pytest.raises(UKEffectFeedCutoffDiagnosticError, match="ambiguous overlapping"):
            select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)

        diagnostic = select_effect_feed_for_cutoff(_SID, archive, cutoff=epoch + timedelta(seconds=2))
        assert diagnostic.observations[0].sha256 == new


def test_effect_feed_cutoff_refuses_active_page_alias(tmp_path: Path) -> None:
    cutoff = datetime(2026, 6, 1, tzinfo=timezone.utc)
    with Farchive(tmp_path / "alias.farchive") as archive:
        body = _feed(1, 1, 1, "aliased")
        archive.store(_FIRST, body, observed_at=cutoff)
        archive.store(_FIRST + "&page=1", body, observed_at=cutoff)
        with pytest.raises(UKEffectFeedCutoffDiagnosticError) as failure:
            select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)

    assert failure.value.certificate is not None
    assert failure.value.certificate.duplicate_pages == (1,)


@pytest.mark.parametrize(
    ("bad_payload", "diagnostic"),
    [(None, "payload is missing"), (b"not the selected bytes", "payload digest conflicts")],
)
def test_effect_feed_cutoff_refuses_unreadable_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_payload: bytes | None, diagnostic: str,
) -> None:
    cutoff = datetime(2026, 6, 1, tzinfo=timezone.utc)
    with Farchive(tmp_path / "unreadable-pin.farchive") as archive:
        historical = archive.store(_FIRST, _feed(1, 1, 1, "historical"), observed_at=cutoff)
        archive.store(_FIRST, _feed(1, 1, 1, "latest"), observed_at=cutoff + timedelta(seconds=1))
        read = Farchive.read

        def read_with_bad_pin(self: Farchive, digest: str) -> bytes | None:
            return bad_payload if digest == historical else read(self, digest)

        monkeypatch.setattr(Farchive, "read", read_with_bad_pin)
        with pytest.raises(UKEffectFeedCutoffDiagnosticError, match=diagnostic):
            select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)


def test_same_count_revision_after_cutoff_is_not_substituted(tmp_path: Path) -> None:
    cutoff = datetime(2026, 6, 1, tzinfo=timezone.utc)
    observed_at_cutoff = datetime(2026, 5, 31, 23, 59, 59, tzinfo=timezone.utc)
    observed_after_cutoff = datetime(2026, 6, 1, 0, 0, 1, tzinfo=timezone.utc)
    second = _FIRST + "&page=2"
    with Farchive(tmp_path / "same-count.farchive") as archive:
        original = _feed(1, 2, 2, "original", next_query=second)
        later = _feed(1, 2, 2, "later", next_query=second)
        original_digest = archive.store(_FIRST, original, observed_at=observed_at_cutoff)
        archive.store(second, _feed(2, 2, 2, "second"), observed_at=observed_at_cutoff)
        later_digest = archive.store(_FIRST, later, observed_at=observed_after_cutoff)

        diagnostic = select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)
        assert diagnostic.certificate.complete
        assert diagnostic.observations[0].sha256 == original_digest
        assert diagnostic.observations[0].sha256 != later_digest
        selected_effects = load_effects_for_statute_from_archive(
            _SID, archive, capture=_explicit_capture(diagnostic),
        )
        assert [record.effect_id for record in selected_effects] == ["original", "second"]


def test_effect_feed_cutoff_diagnostic_stays_inspectable_and_is_not_replay_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cutoff = datetime(2026, 6, 1, tzinfo=timezone.utc)
    diagnostic: UKEffectFeedCutoffDiagnostic
    with Farchive(tmp_path / "mixed-generation.farchive") as archive:
        # Page one and page two are read from two different publisher readings of
        # the same feed.  Both declare two pages and two results, and page one
        # links page two, so the page-set certificate is complete and cannot tell
        # the two generations apart.  That is the witness: a complete head is not
        # a generation.
        page_one = archive.store(
            _FIRST,
            _feed(1, 2, 2, "generation-a-page-1", next_query=_SECOND),
            observed_at=cutoff,
        )
        page_two = archive.store(
            _SECOND, _feed(2, 2, 2, "generation-b-page-2"), observed_at=cutoff,
        )

        diagnostic = select_effect_feed_for_cutoff(_SID, archive, cutoff=cutoff)

        assert diagnostic.certificate.complete
        assert diagnostic.certificate.declared_page_count == 2
        # No ordinary capture is reachable from the selection at any depth: the
        # certificate carries the pinned revisions as evidence, not a capture.
        assert not hasattr(diagnostic, "capture")
        assert not hasattr(diagnostic.certificate, "capture")
        assert _ordinary_captures(diagnostic) == []
        assert _ordinary_captures(diagnostic.certificate) == []
        assert [(item.locator, item.sha256) for item in diagnostic.observations] == [
            (_FIRST, page_one),
            (_SECOND, page_two),
        ]
        assert [
            (page.locator, page.sha256) for page in diagnostic.certificate.pages
        ] == [(_FIRST, page_one), (_SECOND, page_two)]
        # The same pins become an ordinary capture only when a caller states it.
        explicit = _explicit_capture(diagnostic)
        assert _ordinary_captures(explicit) == [explicit]

        readout = diagnostic.readout()
        assert readout.count("sha256") == 2
        for locator, digest in ((_FIRST, page_one), (_SECOND, page_two)):
            assert locator in readout
            assert digest in readout
        assert cutoff.isoformat() in readout
        # A diagnostic reports archived pages, never parsed effect rows.
        assert "generation-a-page-1" not in readout
        assert "generation-b-page-2" not in readout

        rejections: list[dict[str, object]] = []
        accounts: list[Any] = []
        page_reads: list[str] = []
        read_digest = Farchive.read

        def read_counted(self: Farchive, digest: str) -> bytes | None:
            page_reads.append(digest)
            return read_digest(self, digest)

        monkeypatch.setattr(Farchive, "read", read_counted)
        # The selector's own output is offered where an exact capture is
        # required; the ordinary loader refuses it before reading any page.
        with pytest.raises(UKEffectFeedCaptureRequiredError):
            load_effects_for_statute_from_archive(
                _SID,
                archive,
                # ty: ignore[invalid-argument-type]
                capture=diagnostic,
                parse_rejections_out=rejections,
                account_out=accounts,
            )
        assert page_reads == []
        assert rejections == []
        assert accounts == []

    # The refusal is the loader's first act: it happens before the archive is
    # used at all, so no page can be read and no account head can be emitted.
    with pytest.raises(UKEffectFeedCaptureRequiredError):
        load_effects_for_statute_from_archive(
            _SID,
            _UntouchedArchive(),
            # ty: ignore[invalid-argument-type]
            capture=diagnostic,
            parse_rejections_out=[],
            account_out=[],
        )


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_effect_feed_selection_uses_certified_revisions_at_utc_cutoff() -> None:
    statute_id = "ukpga/2023/55"
    cutoff = datetime(2026, 6, 1, tzinfo=timezone.utc)
    with Farchive(_UK_ARCHIVE, readonly=True) as archive:
        diagnostic = select_effect_feed_for_cutoff(statute_id, archive, cutoff=cutoff)
        assert diagnostic.cutoff == cutoff
        assert diagnostic.statute_id == statute_id
        assert len(diagnostic.observations) == 24
        assert diagnostic.certificate.complete
        assert diagnostic.certificate.declared_page_count == 24
        assert all(
            item.observed_from <= cutoff
            and (item.observed_until is None or cutoff < item.observed_until)
            for item in diagnostic.observations
        )
        pins = [
            {"url": item.locator, "sha256": item.sha256} for item in diagnostic.observations
        ]
        # Commitment over all locator/digest pairs, in page order.
        pin_bytes = json.dumps(pins, sort_keys=True, separators=(",", ":")).encode("utf-8")
        assert sha256(pin_bytes).hexdigest() == (
            "616368022ad441f29d669c3fd576271d62770d8079683e21210273153728df62"
        )

        # The pinned bytes still parse to the published row count under an
        # explicit capture.  That is a parse control over the 24 named pages,
        # not a dated answer derived from the selection.
        rejections: list[dict[str, object]] = []
        effects = load_effects_for_statute_from_archive(
            statute_id,
            archive,
            capture=_explicit_capture(diagnostic),
            parse_rejections_out=rejections,
        )
        assert len(effects) == 1174
        assert rejections == []


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_representative_captures_bind_the_real_page_revisions() -> None:
    expected = {
        "ukpga/1998/42": (86, ()),
        "ukpga/1972/68": (109, ()),
        "uksi/2020/350": (0, (2, 3, 4)),
        "asp/2000/6": (68, ()),
        "asc/2020/1": (150, ()),
        "nia/2000/1": (2, ()),
        "eur/2016/679": (0, tuple(range(2, 11))),
    }
    entries = uk_bench._load_corpus_manifest(_REPRESENTATIVE)
    assert [entry["statute_id"] for entry in entries] == list(expected)
    with Farchive(_UK_ARCHIVE, readonly=True) as archive:
        for entry in entries:
            sid = entry["statute_id"]
            capture = entry["manifest_effect_feed_capture"]
            count, missing = expected[sid]
            rows: list[dict[str, object]] = []
            accounts = []
            effects = load_effects_for_statute_from_archive(
                sid, archive, capture=capture, parse_rejections_out=rows, account_out=accounts,
            )
            assert len(effects) == len({effect.effect_id for effect in effects}) == count
            assert accounts[0].generation.capture == capture
            assert accounts[0].integrity_valid
            assert accounts[0].complete == (not missing)
            if missing:
                assert rows[0]["rule_id"] == UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID
                assert rows[0]["missing_pages"] == missing
                assert rows[0]["strict_disposition"] == "block"
            else:
                assert rows == []
                assert accounts[0].generation.declared_result_count == count


@pytest.mark.skipif(not _UK_ARCHIVE.exists(), reason="UK farchive is not available")
def test_human_rights_act_rejects_bare_85_result_page_mixed_with_sorted_86_result_feed() -> None:
    sid = "ukpga/1998/42"
    entry = uk_bench._load_corpus_manifest(_REPRESENTATIVE)[0]
    sorted_capture = entry["manifest_effect_feed_capture"]
    bare_revision = UKEffectFeedPageRevision(
        f"{_LEG}/changes/affected/{sid}/data.feed",
        "021fc777aff71b6df4546fc3f7b397c056d20d148885812fa1a16caa3617c35b",
    )
    mixed_capture = UKEffectFeedCapture((bare_revision, sorted_capture.pages[1]))
    rows: list[dict[str, object]] = []
    with Farchive(_UK_ARCHIVE, readonly=True) as archive:
        assert load_effects_for_statute_from_archive(
            sid, archive, capture=mixed_capture, parse_rejections_out=rows,
        ) == []
    assert rows[0]["rule_id"] == UK_EFFECT_FEED_GENERATION_AMBIGUOUS_RULE_ID
    assert rows[0]["strict_disposition"] == "block"
    assert rows[0]["observed_pages"] == (1, 2)
    assert rows[0]["missing_pages"] == ()
    assert rows[0]["declared_total_results"] == 85
    errors = rows[0]["capture_errors"]
    assert isinstance(errors, tuple)
    assert any("outside the selected query family" in error for error in errors)
    assert any("totalResults does not match page one" in error for error in errors)
