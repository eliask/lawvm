"""Exercise the explicit Estonia pair through the production CLI and Farchive opener."""

from collections.abc import Iterator
import json
import os
import sys
from pathlib import Path

import pytest
from farchive import Farchive

from lawvm.estonia import fetch
from lawvm.runtime_frame_reserve import cli_main


def _url(revision: str) -> str:
    return f"https://www.riigiteataja.ee/akt/{revision}.xml"


def _replay(
    monkeypatch: pytest.MonkeyPatch,
    archive: Path,
    base: str,
    group: str,
    edition: str,
    day: str,
) -> None:
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "replay", "-j", "ee", base, "--as-of", day, "--archive", str(archive),
        "--archive-only-pair", group, edition, "--json", "--show-text",
    ])
    cli_main()


@pytest.fixture(autouse=True)
def _no_transport(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    attempts: list[str] = []

    def forbidden(url: str, archive: Farchive) -> None:
        attempts.append(url)
        raise AssertionError(f"unexpected outbound fetch: {url}")

    monkeypatch.setattr(fetch, "_curl", forbidden)
    yield
    assert not attempts


# Small RT-shaped editions; amendment 103 is intentionally absent. The bodies
# differ so a fallback to either input would be visible at the CLI consumer.
def _edition(
    revision: str,
    *,
    group: str = "10",
    start: str = "2020-01-01",
    end: str = "2020-01-01+02:00",
    refs: str = "",
    body: bool = True,
) -> bytes:
    sisu = f"<sisu><paragrahv><paragrahvNr>1</paragrahvNr><sisuTekst><tavatekst>Edition {revision}</tavatekst></sisuTekst></paragrahv></sisu>"
    return f"""<oigusakt xmlns="maarus_1_10.02.2010">
      <metaandmed>
        <globaalID>{revision}</globaalID><avaldamismarge><aktViide>{revision}</aktViide></avaldamismarge>
        <terviktekstiGrupiID>{group}</terviktekstiGrupiID><tekstiliik>terviktekst</tekstiliik>
        <kehtivus><kehtivuseAlgus>{start}</kehtivuseAlgus><kehtivuseLopp>{end}</kehtivuseLopp></kehtivus>
      </metaandmed>
      <aktinimi><nimi><pealkiri>Reader test</pealkiri></nimi></aktinimi>
      {refs}{sisu if body else ''}
    </oigusakt>""".encode()


_REF = """<muutmismarge><aktikuupaev>2020-01-01</aktikuupaev><joustumine>2020-01-02</joustumine>
<avaldamismarge><aktViide>103</aktViide></avaldamismarge></muutmismarge>"""
_BASE = _edition("101")
_NEXT = _edition("102", start="2020-01-02", end="2020-01-04", refs=_REF)


@pytest.mark.parametrize(
    ("base_xml", "comparison_xml", "day", "error"),
    [
        pytest.param(None, _NEXT, "2020-01-02", "ee_archive_pair_missing_source: " + _url("101"), id="missing-base"),
        pytest.param(_BASE, None, "2020-01-02", "ee_archive_pair_missing_source: " + _url("102"), id="missing-edition"),
        pytest.param(_BASE, _NEXT, "2020-01-02", "ee_archive_pair_missing_source: " + _url("103"), id="missing-amendment"),
        pytest.param(_BASE, _NEXT, "2020-01-01", "ee_archive_pair_inapplicable_edition", id="future-edition"),
        pytest.param(_BASE, _NEXT, "2020-01-05", "ee_archive_pair_inapplicable_edition", id="expired-edition"),
        pytest.param(_BASE, _edition("102", group="20"), "2020-01-01", "ee_archive_pair_group_mismatch", id="wrong-group"),
        pytest.param(_BASE, _edition("104"), "2020-01-01", "ee_archive_pair_revision_mismatch", id="miskeyed-edition"),
        pytest.param(_BASE, _edition("102", start="2020-01-03", end="2020-01-04"), "2020-01-03",
                     "ee_archive_pair_nonadjacent_editions", id="missing-predecessor"),
        pytest.param(_BASE, _edition("102", start="2020-01-02", end="2020-01-04", body=False), "2020-01-02",
                     "ee_archive_pair_missing_body", id="missing-comparison-body"),
        pytest.param(_BASE, _edition("102", start="2020-01-02", end="2020-01-04", refs=_REF.replace(
            "2020-01-02", "2020-99-02",
        )), "2020-01-02", "ee_archive_pair_invalid_date", id="invalid-reference-date"),
    ],
)
def test_archive_only_reader_refuses_incomplete_or_unbound_sources(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    base_xml: bytes | None,
    comparison_xml: bytes | None,
    day: str,
    error: str,
) -> None:
    path = tmp_path / "sources.farchive"
    with Farchive(path) as archive:
        for revision, xml in (("101", base_xml), ("102", comparison_xml)):
            if xml is not None:
                archive.store(_url(revision), xml)
    with pytest.raises(SystemExit) as exc:
        _replay(monkeypatch, path, "101", "10", "102", day)
    assert error in str(exc.value.code)
    assert not capsys.readouterr().out


def test_archive_only_reader_refuses_missing_historical_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    path = tmp_path / "sources.farchive"
    with Farchive(path) as archive:
        archive.store(_url("101"), _edition("101", refs=_REF.replace("2020-01-02", "2020-01-01")))
    with pytest.raises(SystemExit) as exc:
        _replay(monkeypatch, path, "101", "10", "101", "2020-01-01")
    assert f"ee_archive_pair_missing_source: {_url('103')}" in str(exc.value.code)
    assert not capsys.readouterr().out


@pytest.mark.parametrize("options", [["-j", "ee"], ["-j", "fi", "--archive", "sources.farchive"]])
def test_archive_only_pair_requires_estonia_and_an_archive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], options: list[str],
) -> None:
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "replay", "101", "--as-of", "2020-01-01", "--archive-only-pair", "10", "101", *options,
    ])
    with pytest.raises(SystemExit) as exc:
        cli_main()
    assert exc.value.code == 2
    assert "--archive-only-pair requires -j ee and --archive DB" in capsys.readouterr().err


@pytest.fixture
def rt_archive_path() -> Path:
    # The environment override permits the same test against a separately mounted archive.
    path = Path(os.environ.get("LAWVM_EE_REPLAY_ARCHIVE", str(fetch._DEFAULT_RT_DB)))
    if not path.is_file():
        pytest.skip("Riigi Teataja archive unavailable")
    return path


def test_riigi_teataja_dated_body_comparison(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], rt_archive_path: Path,
) -> None:
    for day, edition, expected, applied in (
        ("2011-12-29", "109092011004", "230 843 357", []),
        ("2011-12-30", "127122011011", "229 843 357", ["127122011008"]),
    ):
        _replay(monkeypatch, rt_archive_path, "109092011004", "1000762", edition, day)
        result = json.loads(capsys.readouterr().out)
        assert result["oracle"]["id"] == edition
        assert result["consistency"]["divergence_count"] == 0
        assert result["applied_amendments"] == applied
        assert f"Toetusfondi vahendid summas {expected} eurot" in result["replayed_text"]
        assert "Tasandusfondi vahendid summas 72 316 030 eurot" in result["replayed_text"]
        if applied:
            assert any(
                row["kind"] == "ee_replay_meta_non_body_skipped"
                and row["source_statute"] == "ee/127122011008"
                and row["blocking"]
                for row in result["adjudications"]
            )


def test_archive_only_reader_compares_but_does_not_copy_edition_wording(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], rt_archive_path: Path, tmp_path: Path,
) -> None:
    path = tmp_path / "comparison-control.farchive"
    with fetch.open_rt_archive(rt_archive_path, readonly=True) as real, Farchive(path) as control:
        for revision in ("109092011004", "127122011008", "127122011011"):
            xml = real.get(_url(revision))
            assert xml is not None
            if revision == "127122011011":
                assert b"229 843 357" in xml
                xml = xml.replace(b"229 843 357", b"229 843 358")
            control.store(_url(revision), xml)
    _replay(monkeypatch, path, "109092011004", "1000762", "127122011011", "2011-12-30")
    result = json.loads(capsys.readouterr().out)
    assert "Toetusfondi vahendid summas 229 843 357 eurot" in result["replayed_text"]
    assert "229 843 358" not in result["replayed_text"]
    assert any("229 843 358" in (row["oracle_text"] or "") for row in result["divergences"])
