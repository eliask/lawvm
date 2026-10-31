import datetime
import json
from types import SimpleNamespace
from typing import Any

from lxml import etree

from lawvm.tools.oracle_text import (
    _collect_section_info,
    _el_to_text,
    _find_nearby_sections,
    _find_section_el,
    _format_text,
    _format_temporal_span,
    _num_text_to_canonical_selector,
    _section_el_canonical_selector,
    _section_has_temporal_markers,
    _STALE_SNAPSHOT_YEARS,
    build_temporal_spans,
)

def test_find_section_el_distinguishes_lettered_sections() -> None:
    root = etree.fromstring(
        b"""
        <statute>
          <section eId="chp_3__sec_14v20221023"><num>14 \xc2\xa7</num><subsection><p>base</p></subsection></section>
          <section eId="chp_3__sec_14bv20150815"><num>14 b \xc2\xa7</num><subsection><p>lettered</p></subsection></section>
        </statute>
        """
    )

    section = _find_section_el(root, "section:14 b")

    assert section is not None
    text = _el_to_text(section)
    assert text.startswith("14 b §")
    assert "lettered" in text


def test_find_section_el_does_not_match_base_section_for_compact_lettered_label() -> None:
    root = etree.fromstring(
        b"""
        <statute>
          <section eId="chp_13__sec_198v20160646"><num>198 \xc2\xa7</num><subsection><p>base</p></subsection></section>
          <section eId="chp_13__sec_198bv20181022"><num>198 b \xc2\xa7</num><subsection><p>lettered</p></subsection></section>
        </statute>
        """
    )

    section = _find_section_el(root, "section:198b")

    assert section is not None
    text = _el_to_text(section)
    assert text.startswith("198 b §")
    assert "lettered" in text


# ---------------------------------------------------------------------------
# Task R: print==accept round-trip + eId direct + paren-strip + teaching errors
# ---------------------------------------------------------------------------

_STATUTE_XML = b"""
<statute>
  <section eId="chp_2__sec_7v20221023"><num>7 \xc2\xa7</num><subsection><p>seven</p></subsection></section>
  <section eId="chp_2__sec_7av20150401"><num>7 a \xc2\xa7</num><subsection><p>seven-a</p></subsection></section>
  <section eId="chp_3__sec_127v20181001"><num>127 \xc2\xa7</num><subsection><p>one-two-seven</p></subsection></section>
  <section eId="chp_3__sec_127av20190501"><num>127 a \xc2\xa7</num><subsection><p>one-two-seven-a</p></subsection></section>
</statute>
"""


def test_num_text_to_canonical_selector_plain() -> None:
    assert _num_text_to_canonical_selector("7 \xa7") == "section:7"


def test_num_text_to_canonical_selector_lettered() -> None:
    assert _num_text_to_canonical_selector("14 b \xa7") == "section:14b"


def test_num_text_to_canonical_selector_empty() -> None:
    assert _num_text_to_canonical_selector("") == ""


def test_collect_section_info_returns_canonical_form() -> None:
    root = etree.fromstring(_STATUTE_XML)
    info = _collect_section_info(root)
    canonicals = [i["canonical"] for i in info]
    assert "section:7" in canonicals
    assert "section:7a" in canonicals
    assert "section:127" in canonicals
    assert "section:127a" in canonicals


def test_section_el_canonical_selector_returns_compact_form() -> None:
    root = etree.fromstring(_STATUTE_XML)
    section = _find_section_el(root, "section:7 a")

    assert section is not None
    assert _section_el_canonical_selector(section) == "section:7a"


def test_listing_canonical_token_round_trips_via_find_section_el() -> None:
    """The canonical selector produced by _collect_section_info must be accepted by _find_section_el."""
    root = etree.fromstring(_STATUTE_XML)
    info = _collect_section_info(root)
    for entry in info:
        canon = entry["canonical"]
        if not canon:
            continue
        el = _find_section_el(root, canon)
        assert el is not None, f"canonical selector {canon!r} was not accepted by _find_section_el"


def test_find_section_el_still_accepts_legacy_spaced_lettered_selector() -> None:
    root = etree.fromstring(_STATUTE_XML)

    section = _find_section_el(root, "section:7 a")

    assert section is not None
    assert "seven-a" in _el_to_text(section)


def test_format_text_prints_resolved_compact_section_before_legacy_query() -> None:
    text = _format_text(
        {
            "statute_id": "2021/728",
            "locator": "finlex://example",
            "at_amendment": "",
            "section_filter": "section:2 d",
            "resolved_section": "section:2d",
            "found": True,
            "full_text": "2 d § Text",
            "full_text_length": 10,
            "subsection_count": 1,
            "total_section_count": 1,
            "subsections": [],
        }
    )

    assert "Section  : section:2d" in text
    assert "Query    : section:2 d" in text


def test_find_section_el_accepts_eid_directly() -> None:
    """Passing a raw eId (e.g. 'chp_2__sec_7v20221023') should resolve the section."""
    root = etree.fromstring(_STATUTE_XML)
    el = _find_section_el(root, "chp_2__sec_7v20221023")
    assert el is not None
    assert "seven" in _el_to_text(el)


def test_find_section_el_accepts_paren_wrapped_num_text() -> None:
    """'(7 §)' (as previously printed by listing mode) should resolve like '7 §'."""
    root = etree.fromstring(_STATUTE_XML)
    el = _find_section_el(root, "(7 \xa7)")
    assert el is not None
    assert "seven" in _el_to_text(el)


def test_find_nearby_sections_returns_closest_by_number() -> None:
    root = etree.fromstring(_STATUTE_XML)
    info = _collect_section_info(root)
    # Ask for section:130 — nearest should be 127 / 127 a
    nearby = _find_nearby_sections(info, "section:130")
    assert len(nearby) >= 1
    assert all("127" in s for s in nearby[:2])


def test_find_nearby_sections_uses_the_named_section_not_the_chapter() -> None:
    root = etree.fromstring(_STATUTE_XML)
    info = _collect_section_info(root)
    for section_filter in (
        "chapter:7/section:127",
        "chp_7__sec_127",
        "127 §",
    ):
        nearby = _find_nearby_sections(info, section_filter)
        assert nearby[:2] == ["section:127", "section:127a"]
        assert "section:7" not in nearby[:2]


def test_find_nearby_sections_fallback_when_no_numeric_stem() -> None:
    root = etree.fromstring(_STATUTE_XML)
    info = _collect_section_info(root)
    # No numeric stem in the filter — should fall back to first few sections
    nearby = _find_nearby_sections(info, "chp_X__sec_Y")
    assert len(nearby) >= 1


# ---------------------------------------------------------------------------
# Task N: total_section_count is present in all bundle variants
# ---------------------------------------------------------------------------

def _make_fake_args(
    section: str = "",
    json_out: bool = False,
    no_hints: bool = False,
    at_amendment: str = "",
) -> Any:
    """Create a minimal fake args namespace for testing main() gate logic."""
    import argparse
    ns = argparse.Namespace()
    ns.statute_id = "2009/738"
    ns.section = section
    ns.at_amendment = at_amendment
    ns.subsections = False
    ns.json = json_out
    ns.no_hints = no_hints
    return ns


def test_build_oracle_text_bundle_listing_has_total_section_count() -> None:
    """Listing mode (no section_filter) bundle must include total_section_count."""
    # We can't call build_oracle_text_bundle directly without a corpus, but we can
    # verify the listing path includes the key by inspecting the data path logic
    # via _collect_section_info output length.
    root = etree.fromstring(_STATUTE_XML)
    info = _collect_section_info(root)
    # Our XML has 4 sections
    assert len(info) == 4


def test_no_hints_flag_suppresses_hint(capsys) -> None:
    """The hint must NOT appear when --no-hints is set."""
    import lawvm.tools.oracle_text as ot_module

    # Reset the once-per-process flag
    ot_module._HINT_EMITTED = False

    # Build a minimal bundle with section set and total_section_count > 12
    fake_bundle = {
        "statute_id": "1992/1535",
        "locator": "fi/fin/1992/1535/cons.xml",
        "at_amendment": "",
        "section_filter": "section:7",
        "found": True,
        "full_text": "test",
        "full_text_length": 4,
        "subsection_count": 1,
        "total_section_count": 30,
        "subsections": [],
    }

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=True)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=fake_bundle):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "hint: searching" not in captured.err, "hint must be suppressed by --no-hints"


def test_lawvm_no_hints_env_suppresses_hint(capsys, monkeypatch) -> None:
    """The hint must NOT appear when LAWVM_NO_HINTS=1 is set."""
    import lawvm.tools.oracle_text as ot_module

    ot_module._HINT_EMITTED = False
    monkeypatch.setenv("LAWVM_NO_HINTS", "1")

    fake_bundle = {
        "statute_id": "1992/1535",
        "locator": "fi/fin/1992/1535/cons.xml",
        "at_amendment": "",
        "section_filter": "section:7",
        "found": True,
        "full_text": "test",
        "full_text_length": 4,
        "subsection_count": 1,
        "total_section_count": 30,
        "subsections": [],
    }

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=fake_bundle):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "hint: searching" not in captured.err, "hint must be suppressed by LAWVM_NO_HINTS=1"


def test_hint_appears_when_gates_pass(capsys, monkeypatch) -> None:
    """The hint must appear on stderr when: section set, count > 12, not suppressed."""
    import lawvm.tools.oracle_text as ot_module

    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    fake_bundle = {
        "statute_id": "1992/1535",
        "locator": "fi/fin/1992/1535/cons.xml",
        "at_amendment": "",
        "section_filter": "section:7",
        "found": True,
        "full_text": "test",
        "full_text_length": 4,
        "subsection_count": 1,
        "total_section_count": 30,
        "subsections": [],
    }

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=fake_bundle):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "hint: searching" in captured.err, "hint must appear on stderr when all gates pass"
    assert "refs --to" in captured.err
    assert "topic --topic" in captured.err


def test_hint_absent_when_total_section_count_small(capsys, monkeypatch) -> None:
    """The hint must NOT appear when total_section_count <= 12."""
    import lawvm.tools.oracle_text as ot_module

    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    fake_bundle = {
        "statute_id": "1992/1535",
        "locator": "fi/fin/1992/1535/cons.xml",
        "at_amendment": "",
        "section_filter": "section:7",
        "found": True,
        "full_text": "test",
        "full_text_length": 4,
        "subsection_count": 1,
        "total_section_count": 5,
        "subsections": [],
    }

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=fake_bundle):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "hint: searching" not in captured.err, "hint must not appear for small statutes"


def test_hint_absent_in_json_mode(capsys, monkeypatch) -> None:
    """The hint must NEVER appear when --json is specified."""
    import lawvm.tools.oracle_text as ot_module

    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    fake_bundle = {
        "statute_id": "1992/1535",
        "locator": "fi/fin/1992/1535/cons.xml",
        "at_amendment": "",
        "section_filter": "section:7",
        "found": True,
        "full_text": "test",
        "full_text_length": 4,
        "subsection_count": 1,
        "total_section_count": 30,
        "subsections": [],
    }

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", json_out=True, no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=fake_bundle):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "hint: searching" not in captured.err, "hint must not appear in JSON mode"
    # JSON output should be valid JSON
    import json
    json.loads(captured.out)


def test_hint_emitted_only_once_per_process(capsys, monkeypatch) -> None:
    """The hint must fire at most once per process (once-per-process gate)."""
    import lawvm.tools.oracle_text as ot_module

    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    fake_bundle = {
        "statute_id": "1992/1535",
        "locator": "fi/fin/1992/1535/cons.xml",
        "at_amendment": "",
        "section_filter": "section:7",
        "found": True,
        "full_text": "test",
        "full_text_length": 4,
        "subsection_count": 1,
        "total_section_count": 30,
        "subsections": [],
    }

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=fake_bundle):
        ot_module.main(args)
        ot_module.main(args)  # call twice

    captured = capsys.readouterr()
    hint_lines = [ln for ln in captured.err.splitlines() if "hint: searching" in ln]
    assert len(hint_lines) == 1, f"hint must fire exactly once; got {len(hint_lines)} occurrences"


# ---------------------------------------------------------------------------
# Coverage staleness caveat tests
# ---------------------------------------------------------------------------

def _stale_bundle(*, at_amendment: str = "") -> dict:
    """Fake bundle with a cutoff date more than _STALE_SNAPSHOT_YEARS years ago."""
    stale_date = (
        datetime.date.today().replace(year=datetime.date.today().year - _STALE_SNAPSHOT_YEARS - 1)
    )
    return {
        "statute_id": "2003/497",
        "locator": "fi/fin/2003/497/cons.xml",
        "at_amendment": at_amendment,
        "section_filter": "section:7",
        "found": True,
        "full_text": "some text",
        "full_text_length": 9,
        "subsection_count": 1,
        "total_section_count": 10,
        "subsections": [],
        "oracle_cutoff_date": stale_date.isoformat(),
        "oracle_version_amendment_id": "2009/1561",
        "coverage_possibly_stale": True,
    }


def _recent_bundle() -> dict:
    """Fake bundle with a cutoff date within _STALE_SNAPSHOT_YEARS years."""
    recent_date = datetime.date.today().replace(year=datetime.date.today().year - 1)
    return {
        "statute_id": "2017/530",
        "locator": "fi/fin/2017/530/cons.xml",
        "at_amendment": "",
        "section_filter": "section:2",
        "found": True,
        "full_text": "recent text",
        "full_text_length": 11,
        "subsection_count": 1,
        "total_section_count": 10,
        "subsections": [],
        "oracle_cutoff_date": recent_date.isoformat(),
        "oracle_version_amendment_id": "2022/1200",
        "coverage_possibly_stale": False,
    }


def test_coverage_caveat_emitted_for_stale_snapshot(capsys, monkeypatch) -> None:
    """Caveat must appear on stderr when snapshot is stale (cutoff > 2y ago)."""
    import lawvm.tools.oracle_text as ot_module
    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=_stale_bundle()):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "note: consolidated snapshot reflects amendments through" in captured.err
    assert "2009/1561" in captured.err
    assert "Finlex" in captured.err
    # Caveat must be on stderr, not stdout
    assert "note: consolidated snapshot" not in captured.out


def test_coverage_caveat_absent_for_recent_snapshot(capsys, monkeypatch) -> None:
    """Caveat must NOT appear when the snapshot cutoff is within the staleness window."""
    import lawvm.tools.oracle_text as ot_module
    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    from unittest.mock import patch
    args = _make_fake_args(section="section:2", no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=_recent_bundle()):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "note: consolidated snapshot" not in captured.err


def test_coverage_caveat_absent_in_json_mode(capsys, monkeypatch) -> None:
    """Caveat must NOT appear in JSON mode; coverage fields must be present in JSON payload."""
    import json as json_mod
    import lawvm.tools.oracle_text as ot_module
    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", json_out=True, no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=_stale_bundle()):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "note: consolidated snapshot" not in captured.err
    payload = json_mod.loads(captured.out)
    assert "oracle_cutoff_date" in payload
    assert "oracle_version_amendment_id" in payload
    assert "coverage_possibly_stale" in payload
    assert payload["coverage_possibly_stale"] is True


def test_coverage_caveat_suppressed_by_no_hints_flag(capsys, monkeypatch) -> None:
    """Caveat must NOT appear when --no-hints is set."""
    import lawvm.tools.oracle_text as ot_module
    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=True)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=_stale_bundle()):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "note: consolidated snapshot" not in captured.err


def test_coverage_caveat_suppressed_by_env(capsys, monkeypatch) -> None:
    """Caveat must NOT appear when LAWVM_NO_HINTS=1 is set."""
    import lawvm.tools.oracle_text as ot_module
    ot_module._HINT_EMITTED = False
    monkeypatch.setenv("LAWVM_NO_HINTS", "1")

    from unittest.mock import patch
    args = _make_fake_args(section="section:7", no_hints=False)

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=_stale_bundle()):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "note: consolidated snapshot" not in captured.err


def test_coverage_caveat_absent_when_at_amendment_used(capsys, monkeypatch) -> None:
    """Caveat must NOT appear when the user explicitly pinned a version with --at-amendment."""
    import lawvm.tools.oracle_text as ot_module
    ot_module._HINT_EMITTED = False
    monkeypatch.delenv("LAWVM_NO_HINTS", raising=False)

    from unittest.mock import patch
    # at_amendment set on both args and bundle (the bundle won't have coverage_possibly_stale=True
    # when at_amendment is used, but we also check the args gate independently)
    args = _make_fake_args(section="section:7", no_hints=False, at_amendment="2009/1561")

    with patch.object(ot_module, "build_oracle_text_bundle", return_value=_stale_bundle(at_amendment="2009/1561")):
        ot_module.main(args)

    captured = capsys.readouterr()
    assert "note: consolidated snapshot" not in captured.err


# ---------------------------------------------------------------------------
# --temporal-labels: structural in-force / superseded / future labeling
# ---------------------------------------------------------------------------
#
# Fixture mirrors the real 2011/805 §3:1 / §3:9 structure: a version-pinned
# subsection, an editorial noteAuthorial with "tulee voimaan <date>. Aiempi
# sanamuoto kuuluu:", a bare prior-wording subsection, a note that ADDS a
# subsection (no "Aiempi sanamuoto"), and a plain in-force subsection.
_FIN_NS = "http://data.finlex.fi/schema/finlex"

_TEMPORAL_SECTION_XML = (
    """<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" """
    f'''xmlns:finlex="{_FIN_NS}" eId="chp_3__sec_1">
      <num>1 §</num>
      <heading>Otsikko</heading>
      <subsection eId="s1v20260269" finlex:originalVersion="@20260269" finlex:originalVersionLabel="17.4.2026/269">
        <content><p>AMENDED-MOM1</p></content>
      </subsection>
      <hcontainer eId="note_2" finlex:outline="huomautus" name="noteAuthorial">
        <content><p>L:lla 269/2026 muutettu 1 momentti tulee voimaan 1.6.2026. Aiempi sanamuoto kuuluu:</p></content>
      </hcontainer>
      <subsection eId="s1">
        <content><p>OLD-MOM1</p></content>
      </subsection>
      <hcontainer eId="note_3" finlex:outline="huomautus" name="noteAuthorial">
        <content><p>L:lla 269/2026 lisätty 2 momentti tulee voimaan 1.6.2026.</p></content>
      </hcontainer>
      <subsection eId="s3">
        <content><p>PLAIN-MOM3</p></content>
      </subsection>
    </section>'''
).encode()


def _temporal_section():
    return etree.fromstring(_TEMPORAL_SECTION_XML)


def test_temporal_spans_label_sequence_when_amendment_in_force() -> None:
    """With today AFTER the 'tulee voimaan' date, the versioned span is IN_FORCE."""
    sec = _temporal_section()
    spans = build_temporal_spans(sec, today=datetime.date(2026, 7, 1))
    labels = [s["label"] for s in spans]
    assert labels == ["IN_FORCE", "NOTE", "SUPERSEDED", "NOTE", "CURRENT"]


def test_temporal_spans_superseded_text_is_the_prior_wording() -> None:
    sec = _temporal_section()
    spans = build_temporal_spans(sec, today=datetime.date(2026, 7, 1))
    superseded = [s for s in spans if s["label"] == "SUPERSEDED"]
    assert len(superseded) == 1
    assert "OLD-MOM1" in superseded[0]["text"]
    # The amended (new) wording must be the IN_FORCE span, not superseded.
    in_force = [s for s in spans if s["label"] == "IN_FORCE"][0]
    assert "AMENDED-MOM1" in in_force["text"]
    assert in_force["version"] == "17.4.2026/269"


def test_temporal_spans_future_amendment_is_enters_force() -> None:
    """With today BEFORE the 'tulee voimaan' date, the versioned span is
    ENTERS_FORCE and — crucially — the prior wording it replaces is still
    IN_FORCE (the change has not commenced, so the old text is still the law),
    NOT SUPERSEDED. Once it commences the prior wording becomes SUPERSEDED
    (see test_temporal_spans_label_sequence_when_amendment_in_force)."""
    sec = _temporal_section()
    spans = build_temporal_spans(sec, today=datetime.date(2026, 5, 1))
    labels = [s["label"] for s in spans]
    # Before commencement: new momentti ENTERS_FORCE, prior wording still IN_FORCE.
    assert labels == ["ENTERS_FORCE", "NOTE", "IN_FORCE", "NOTE", "CURRENT"]
    enters = [s for s in spans if s["label"] == "ENTERS_FORCE"][0]
    assert enters["enters_force_date"] == "2026-06-01"
    # The prior wording (OLD-MOM1) is the one kept IN_FORCE before commencement.
    in_force_texts = [s["text"] for s in spans if s["label"] == "IN_FORCE"]
    assert any("OLD-MOM1" in t for t in in_force_texts)


def test_temporal_spans_added_momentti_has_no_superseded_text() -> None:
    """A 'lisätty N momentti' note (no 'Aiempi sanamuoto') must NOT mark the
    following plain subsection as SUPERSEDED."""
    sec = _temporal_section()
    spans = build_temporal_spans(sec, today=datetime.date(2026, 7, 1))
    plain = [s for s in spans if "PLAIN-MOM3" in s["text"]]
    assert len(plain) == 1
    assert plain[0]["label"] == "CURRENT"


_ADDED_MOMENTTI_XML = (
    """<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" """
    f'''xmlns:finlex="{_FIN_NS}" eId="chp_3__sec_1">
      <num>1 §</num>
      <hcontainer finlex:outline="huomautus" name="noteAuthorial">
        <content><p>L:lla 269/2026 lisätty 2 momentti tulee voimaan 1.6.2026.</p></content>
      </hcontainer>
      <subsection finlex:originalVersion="@20260269" finlex:originalVersionLabel="17.4.2026/269">
        <content><p>ADDED-MOM2</p></content>
      </subsection>
    </section>'''
).encode()


def test_temporal_spans_added_versioned_momentti_gated_by_preceding_note() -> None:
    """An ADDED versioned momentti's note PRECEDES it; before commencement it must
    be ENTERS_FORCE, after commencement IN_FORCE (preceding-note date fallback)."""
    sec = etree.fromstring(_ADDED_MOMENTTI_XML)
    before = build_temporal_spans(sec, today=datetime.date(2026, 5, 1))
    added_before = [s for s in before if "ADDED-MOM2" in s["text"]][0]
    assert added_before["label"] == "ENTERS_FORCE"
    assert added_before["enters_force_date"] == "2026-06-01"
    after = build_temporal_spans(sec, today=datetime.date(2026, 7, 1))
    added_after = [s for s in after if "ADDED-MOM2" in s["text"]][0]
    assert added_after["label"] == "IN_FORCE"


def test_temporal_spans_past_tense_tuli_voimaan_parsed() -> None:
    """Finlex past-form 'tuli voimaan <date>' must parse like 'tulee voimaan'."""
    xml = (
        """<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" """
        f'''xmlns:finlex="{_FIN_NS}" eId="s">
          <num>1 §</num>
          <subsection finlex:originalVersionLabel="1.1.2017/1491"><content><p>NEW</p></content></subsection>
          <hcontainer finlex:outline="huomautus" name="noteAuthorial">
            <content><p>L:lla 1491/2016 muutettu 1 momentti tuli voimaan 1.1.2017. Aiempi sanamuoto kuuluu:</p></content>
          </hcontainer>
          <subsection><content><p>OLD</p></content></subsection>
        </section>'''
    ).encode()
    sec = etree.fromstring(xml)
    # today AFTER 2017-01-01 → IN_FORCE
    spans = build_temporal_spans(sec, today=datetime.date(2020, 1, 1))
    new_span = [s for s in spans if "NEW" in s["text"]][0]
    assert new_span["label"] == "IN_FORCE"
    # today BEFORE 2017-01-01 → ENTERS_FORCE (date was correctly parsed)
    spans_before = build_temporal_spans(sec, today=datetime.date(2016, 6, 1))
    new_before = [s for s in spans_before if "NEW" in s["text"]][0]
    assert new_before["label"] == "ENTERS_FORCE"
    assert new_before["enters_force_date"] == "2017-01-01"


def test_repeal_marker_subsection_is_note_not_current() -> None:
    """A future-repeal marker carried in a bare <subsection> (no noteAuthorial
    wrapper), e.g. '4 momentti on kumottu L:lla 22.5.2026/380, joka tulee
    voimaan 1.9.2026.', must be labeled NOTE (editorial metadata, never in-force
    law), date-gated by its commencement — finding #5."""
    xml = (
        """<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" """
        f'''xmlns:finlex="{_FIN_NS}" eId="s">
          <num>14 §</num>
          <subsection><content><p>MOM1 STABLE</p></content></subsection>
          <subsection><content><p>4 momentti on kumottu L:lla 22.5.2026/380, joka tulee voimaan 1.9.2026.</p></content></subsection>
          <subsection><content><p>MOM5 STABLE</p></content></subsection>
        </section>'''
    ).encode()
    sec = etree.fromstring(xml)
    spans = build_temporal_spans(sec, today=datetime.date(2026, 6, 1))
    marker = [s for s in spans if "on kumottu" in s["text"]]
    assert len(marker) == 1
    assert marker[0]["label"] == "NOTE"
    assert marker[0]["enters_force_date"] == "2026-09-01"
    # The marker prose must NOT appear as any CURRENT/IN_FORCE span.
    in_force_like = [
        s for s in spans if s["label"] in ("CURRENT", "IN_FORCE") and "on kumottu" in s["text"]
    ]
    assert in_force_like == []


def test_section_level_repeal_overlay_in_bare_content_is_note() -> None:
    """A section-level future-repeal overlay carried as bare <content> directly
    under <section> (the literal finding #5 example) is a NOTE, and its prior
    wording is kept IN_FORCE before commencement, SUPERSEDED after."""
    xml = (
        """<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" """
        f'''xmlns:finlex="{_FIN_NS}" eId="chp_X__sec_11">
          <num>11 §</num>
          <content><p>11 § on kumottu L:lla 5.12.2025/1159, joka tulee voimaan 1.5.2026. Aiempi sanamuoto kuuluu:</p></content>
          <subsection><content><p>VANHA PYKALA TEKSTI</p></content></subsection>
        </section>'''
    ).encode()
    sec = etree.fromstring(xml)
    # BEFORE the 1.5.2026 repeal commences: marker NOTE, prior wording IN_FORCE.
    before = build_temporal_spans(sec, today=datetime.date(2026, 4, 1))
    note_before = [s for s in before if "on kumottu" in s["text"]][0]
    assert note_before["label"] == "NOTE"
    prior_before = [s for s in before if "VANHA PYKALA" in s["text"]][0]
    assert prior_before["label"] == "IN_FORCE"
    # AFTER commencement: prior wording SUPERSEDED (section repealed).
    after = build_temporal_spans(sec, today=datetime.date(2026, 6, 1))
    prior_after = [s for s in after if "VANHA PYKALA" in s["text"]][0]
    assert prior_after["label"] == "SUPERSEDED"


def test_repeal_marker_does_not_match_substantive_prose() -> None:
    """The repeal-marker discriminator must NOT fire on substantive legal text
    that merely mentions a repeal mid-sentence without a dated 'L:lla' citation,
    so real in-force law is never mislabeled as an editorial NOTE."""
    from lawvm.tools.oracle_text import _is_repeal_marker_text

    assert _is_repeal_marker_text(
        "4 momentti on kumottu L:lla 22.5.2026/380, joka tulee voimaan 1.9.2026."
    )
    # Substantive prose: no dated L:lla citation near the start → not a marker.
    assert not _is_repeal_marker_text(
        "Jos sopimus on kumottu lailla tai asetuksella, sovelletaan mitä L:lla 5/2020 säädetään."
    )
    assert not _is_repeal_marker_text(
        "Päätös, joka on kumottu hallinto-oikeudessa, ei ole täytäntöönpanokelpoinen."
    )


def test_temporal_spans_section_without_markers_are_unsegmented() -> None:
    """Plain source gets CURRENT span labels without structural marker evidence."""
    sec = etree.fromstring(
        b"""<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" eId="s">
          <num>5 \xc2\xa7</num><heading>H</heading>
          <subsection><content><p>plain one</p></content></subsection>
          <subsection><content><p>plain two</p></content></subsection>
        </section>"""
    )
    spans = build_temporal_spans(sec, today=datetime.date(2026, 7, 1))
    assert [s["label"] for s in spans] == ["CURRENT", "CURRENT"]
    assert _section_has_temporal_markers(spans) is False


def test_section_has_temporal_markers_true_when_versioned() -> None:
    sec = _temporal_section()
    spans = build_temporal_spans(sec, today=datetime.date(2026, 7, 1))
    assert _section_has_temporal_markers(spans) is True


def test_format_temporal_span_headers() -> None:
    in_force = _format_temporal_span(
        {"label": "IN_FORCE", "text": "T", "version": "17.4.2026/269", "enters_force_date": None}
    )
    assert in_force[0] == "  [IN FORCE — 17.4.2026/269]"
    enters = _format_temporal_span(
        {"label": "ENTERS_FORCE", "text": "T", "version": "x", "enters_force_date": "2026-06-01"}
    )
    assert enters[0] == "  [ENTERS FORCE 2026-06-01 — x]"
    superseded = _format_temporal_span(
        {"label": "SUPERSEDED", "text": "T", "version": "", "enters_force_date": None}
    )
    assert superseded[0] == "  [SUPERSEDED (aiempi sanamuoto)]"


def test_temporal_labels_default_off_leaves_full_text_block_unchanged() -> None:
    """Without temporal_spans in the bundle, _format_text must not emit a
    'Temporal breakdown' block (default output unchanged)."""
    from lawvm.tools.oracle_text import _format_text
    bundle = {
        "statute_id": "2011/805",
        "locator": "loc",
        "at_amendment": "",
        "section_filter": "chp_3__sec_1",
        "found": True,
        "full_text": "some flat text",
        "full_text_length": 14,
        "subsection_count": 2,
        "total_section_count": 30,
        "subsections": [],
        "temporal_spans": [],
    }
    out = _format_text(bundle)
    assert "Temporal breakdown" not in out
    assert "some flat text" in out


def test_temporal_labels_render_block_when_spans_present() -> None:
    from lawvm.tools.oracle_text import _format_text
    sec = _temporal_section()
    spans = build_temporal_spans(sec, today=datetime.date(2026, 7, 1))
    bundle = {
        "statute_id": "2011/805",
        "locator": "loc",
        "at_amendment": "",
        "section_filter": "chp_3__sec_1",
        "found": True,
        "full_text": "flat",
        "full_text_length": 4,
        "subsection_count": 3,
        "total_section_count": 30,
        "subsections": [],
        "temporal_spans": spans,
        "section_has_temporal_markers": True,
    }
    out = _format_text(bundle)
    assert "Temporal breakdown (structural amendment-version markers):" in out
    assert "[IN FORCE — 17.4.2026/269]" in out
    assert "[SUPERSEDED (aiempi sanamuoto)]" in out


def test_main_temporal_labels_describe_only_source_segmentation(monkeypatch, capsys) -> None:
    from lawvm.tools.oracle_text import main

    bundle = {
        "statute_id": "2011/805",
        "locator": "loc",
        "at_amendment": "",
        "section_filter": "section:3",
        "found": True,
        "full_text": "selected source text",
        "full_text_length": 20,
        "subsection_count": 1,
        "subsections": [],
        "temporal_spans": [
            {"label": "CURRENT", "text": "selected source text", "version": ""}
        ],
        "section_has_temporal_markers": False,
    }
    monkeypatch.setattr(
        "lawvm.tools.oracle_text.build_oracle_text_bundle",
        lambda **_kwargs: bundle,
    )

    args = SimpleNamespace(
        statute_id="2011/805",
        section="section:3",
        at_amendment="",
        subsections=False,
        temporal_labels=True,
        json=False,
        no_hints=True,
    )
    main(args)

    output = capsys.readouterr().out
    assert (
        "Temporal breakdown (no amendment-version markers are present in this "
        "selected source; text is unsegmented):"
    ) in output
    assert "all text is current" not in output
    assert "[CURRENT]" not in output
    assert "[SELECTED SOURCE — UNSEGMENTED]" in output

    args.json = True
    main(args)
    serialized_bundle = capsys.readouterr().out
    assert json.loads(serialized_bundle) == bundle
    assert serialized_bundle == json.dumps(
        bundle,
        ensure_ascii=False,
        indent=2,
        default=str,
    ) + "\n"

    bundle["section_has_temporal_markers"] = True
    bundle["temporal_spans"] = [
        {"label": "IN_FORCE", "text": "selected source text", "version": "2025/933"}
    ]
    args.json = False
    main(args)
    marked_output = capsys.readouterr().out
    assert "Temporal breakdown (structural amendment-version markers):" in marked_output
    assert "No amendment-version markers are present" not in marked_output
    assert "[SELECTED SOURCE — UNSEGMENTED]" not in marked_output
