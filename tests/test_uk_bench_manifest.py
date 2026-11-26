import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from farchive import Farchive

from lawvm.corpus_store import resolve_farchive_path
from lawvm.tools import cli, uk_bench
from lawvm.uk_legislation.effects import (
    UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID,
    UKEffectFeedCapture,
    UKEffectFeedPageRevision,
    load_effects_for_statute_from_archive,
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
_CLML = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
  <Primary><Body><P1 id="section-1"><Pnumber>1</Pnumber>
    <P1para><Text>Provision text.</Text></P1para>
  </P1></Body></Primary>
</Legislation>"""


def _feed(
    page: int, pages: int, total: int, effect_id: str = "", *, next_query: str = "",
) -> bytes:
    entry = f'<entry><ukm:Effect EffectId="{effect_id}"/></entry>' if effect_id else ""
    next_link = f'<link rel="next" href="{next_query.replace("&", "&amp;")}"/>' if next_query else ""
    return f"""<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:leg="http://www.legislation.gov.uk/namespaces/legislation"
        xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata"
        xmlns:os="http://a9.com/-/spec/opensearch/1.1/">
      <leg:page>{page}</leg:page><leg:totalPages>{pages}</leg:totalPages>
      <os:totalResults>{total}</os:totalResults>{next_link}{entry}
    </feed>""".encode()


@pytest.mark.parametrize(
    ("violation", "detail"),
    [
        ("missing", "missing pages 2"),
        ("wrong-link", "next link"),
        ("wrong-page", "page number does not match"),
        ("wrong-total", "totalResults does not match"),
        ("duplicate", "duplicate effect ID"),
        ("unbound-revision", "pinned page revision is missing"),
    ],
)
def test_manifest_refuses_bad_capture_before_replay(
    tmp_path, monkeypatch, capsys, violation, detail,
) -> None:
    db = tmp_path / "archive.farchive"
    original = f"{_LEG}/{_SID}/enacted/data.xml"
    current = f"{_LEG}/{_SID}/data.xml"
    with Farchive(db) as archive:
        archive.store(original, _CLML)
        archive.store(current, _CLML)
        first = archive.store(
            _FIRST, _feed(1, 2, 2, "one", next_query=_SECOND if violation != "wrong-link" else _FIRST),
        )
        second = archive.store(
            _SECOND if violation != "unbound-revision" else _BARE,
            _feed(
                1 if violation == "wrong-page" else 2, 2, 3 if violation == "wrong-total" else 2,
                "one" if violation == "duplicate" else "two",
            ),
        )
    pages = [{"url": _FIRST, "sha256": first}]
    if violation != "missing":
        pages.append({"url": _SECOND, "sha256": second})
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"sources": [{
        "id": _SID,
        "artifacts": [{"url": original}, {"url": current}],
        "effect_feed_capture": pages,
    }]}))
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "bench", "-j", "uk", "--manifest", str(manifest), "--db", str(db),
        "--replay", "--source-first-candidate", "--no-save", "--parallel", "1",
    ])

    cli.main()

    out = capsys.readouterr().out
    assert "declared=1 scored=0 withheld=1" in out
    assert detail in out.split(f"{_SID} [ukpga] withheld:")[1]


def test_empty_pinned_capture_reaches_replay_after_archive_refresh(tmp_path, monkeypatch, capsys) -> None:
    db = tmp_path / "archive.farchive"
    original = f"{_LEG}/{_SID}/enacted/data.xml"
    current = f"{_LEG}/{_SID}/data.xml"
    with Farchive(db) as archive:
        archive.store(original, _CLML)
        archive.store(current, _CLML)
        pinned = archive.store(
            _FIRST, _feed(1, 0, 0), observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        archive.store(
            _FIRST, _feed(1, 2, 2, "new", next_query=_SECOND),
            observed_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
        )
        archive.store(_BARE, _feed(1, 1, 1, "other"))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"sources": [{
        "id": _SID,
        "artifacts": [{"url": original}, {"url": current}],
        "effect_feed_capture": [{"url": _FIRST, "sha256": pinned}],
    }]}))
    monkeypatch.setattr(sys, "argv", [
        "lawvm", "bench", "-j", "uk", "--manifest", str(manifest), "--db", str(db),
        "--replay", "--source-first-candidate", "--require-source-closure",
        "--no-save", "--parallel", "1",
    ])

    cli.main()

    out = capsys.readouterr().out
    assert "statuses={'not_required': 1}" in out
    assert "declared=1 scored=1 withheld=0" in out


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
    assert rows[0]["rule_id"] == UK_EFFECT_FEED_GENERATION_INCOMPLETE_RULE_ID
    assert rows[0]["strict_disposition"] == "block"
    assert rows[0]["observed_pages"] == (1, 2)
    assert rows[0]["missing_pages"] == ()
    assert rows[0]["declared_total_results"] == 85
    errors = rows[0]["capture_errors"]
    assert isinstance(errors, tuple)
    assert any("outside the selected query family" in error for error in errors)
    assert any("totalResults does not match page one" in error for error in errors)
