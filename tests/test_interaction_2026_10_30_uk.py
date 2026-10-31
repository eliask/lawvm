"""Synthetic witnesses for the 2026-10-30 UK interaction fixes.

These tests call the owned helpers directly. They are not a corpus replay.
"""

from __future__ import annotations

import io
from dataclasses import replace
from pathlib import Path
from typing import Any

from lawvm.core.ir import IRNode, IRStatute
from lawvm.core.semantic_types import IRNodeKind
from lawvm.uk_legislation.affecting_act_commencement import (
    _provision_kind_for_id,
    _start_date_witness_index_by_sha256,
    affecting_provision_in_force,
    affecting_provision_start_date_witnesses,
    clear_start_date_witness_index_cache,
)
from lawvm.uk_legislation.effects import UKEffectRecord
from lawvm.uk_legislation.pdf_layout_uk import (
    last_pdf_page_read_failures,
    segment_uk_pdf_layout,
)
from lawvm.uk_legislation.replay_executor import UKReplayExecutor
from lawvm.uk_legislation.replay_grounding import _grounding_node_full_text
from lawvm.uk_legislation.replay_text_apply import (
    _compile_definition_entry_range_pattern,
    _compile_definition_entry_start_pattern,
    _compile_insert_after_definition_start_pattern,
)
from lawvm.uk_legislation.table_sources import (
    _UK_CARRIED_PARAGRAPH_DESCENDANT_TOKEN_RE,
    _compile_explicit_section_descendant_ref,
)
from lawvm.uk_legislation.source_adjudication import _normalize_uk_source_container_eid
from lawvm.uk_legislation.uk_amendment_replay import UKReplayPipeline
from lawvm.uk_legislation.uk_grafter import parse_uk_statute_ir_bytes

_NS = "http://www.legislation.gov.uk/namespaces/legislation"


def _prospective_effect() -> UKEffectRecord:
    return UKEffectRecord(
        effect_id="uk_interaction_prospective",
        effect_type="inserted",
        applied=True,
        requires_applied=False,
        modified="2024-01-01",
        affected_uri="/id/ukpga/2000/10",
        affected_class="UnitedKingdomPublicGeneralAct",
        affected_year="2000",
        affected_number="10",
        affected_provisions="s. 57",
        affecting_uri="/id/ukpga/1996/46",
        affecting_class="UnitedKingdomPublicGeneralAct",
        affecting_year="1996",
        affecting_number="46",
        affecting_provisions="s. 17",
        affecting_title="Affecting Act",
        in_force_dates=[{"date": "2020-01-01", "prospective": "true"}],
    )


def _section_xml(*, status: str, pit_attrs: str = "") -> bytes:
    return f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Body>
    <P1 id="section-1" Status="{status}" {pit_attrs}>
      <Pnumber>1</Pnumber>
      <P1para><Text>Still in the enacted base.</Text></P1para>
    </P1>
  </Body>
</Legislation>
""".encode()


def test_latest_replay_keeps_prospective_and_repealed_text() -> None:
    prospective = parse_uk_statute_ir_bytes(
        _section_xml(status="Prospective"),
        statute_id="ukpga/2000/1",
        pit_date=None,
    )
    repealed = parse_uk_statute_ir_bytes(
        _section_xml(status="Repealed"),
        statute_id="ukpga/2000/1",
        pit_date=None,
    )
    assert [node.label for node in prospective.body.children] == ["1"]
    assert "Still in the enacted base." in (prospective.body.children[0].text or "")
    assert [node.label for node in repealed.body.children] == ["1"]

    hidden = parse_uk_statute_ir_bytes(
        _section_xml(status="Prospective", pit_attrs='RestrictStartDate="2026-12-01"'),
        statute_id="ukpga/2000/1",
        pit_date="2020-01-01",
    )
    assert hidden.body.children == ()


def test_section_id_does_not_match_a_longer_path_token() -> None:
    assert _provision_kind_for_id(
        "http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
    ) == ("section", "17")
    longer = _provision_kind_for_id(
        "http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/1"
    )
    assert longer == ("subsection", "17/1")
    assert longer != ("section", "17")
    assert _provision_kind_for_id(
        "http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/1/a"
    ) == ("paragraph", "17/1/a")
    assert (
        _provision_kind_for_id(
            "http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/1/a/i"
        )
        is None
    )


def test_body_date_and_disagreeing_exact_dates_are_not_commencement() -> None:
    body_xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Body RestrictStartDate="2001-01-01">
    <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/2024/1/section/2"/>
  </Body>
</Legislation>
""".encode()
    assert affecting_provision_start_date_witnesses("s. 2", body_xml) == ()
    assert affecting_provision_in_force("s. 2", body_xml, as_of="2026-01-01") is None

    split_xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
      RestrictStartDate="2009-10-31"/>
  <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
      RestrictStartDate="2099-01-01"/>
</Legislation>
""".encode()
    assert affecting_provision_in_force("s. 17", split_xml, as_of="2026-05-30") is None


def test_unresolved_section_range_is_not_in_force() -> None:
    xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
      RestrictStartDate="2009-10-31"/>
</Legislation>
""".encode()
    assert affecting_provision_in_force("s. 17", xml, as_of="2026-05-30") is True
    assert affecting_provision_in_force("ss. 17-19", xml, as_of="2026-05-30") is None


def test_pit_document_admits_and_current_xml_does_not(monkeypatch) -> None:
    effect = _prospective_effect()
    pit_xml = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
               RestrictStartDate="2009-10-31"/>
    </Legislation>
    """
    current_xml = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
               RestrictStartDate="2009-10-31"/>
    </Legislation>
    """

    class _Archive:
        def __init__(self, blobs: dict[str, bytes]) -> None:
            self.blobs = blobs

        def get(self, locator: str) -> bytes | None:
            return self.blobs.get(locator)

    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.load_effects_for_statute_from_archive",
        lambda _sid, _archive: [effect],
    )
    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.extract_provision_element_from_bytes",
        lambda _xml, _prov, **_kwargs: None,
    )
    compiled: list[str] = []

    def _compile(effect: UKEffectRecord, _el, sequence: int = 0, **_kwargs: Any) -> list:
        del sequence
        compiled.append(effect.effect_id)
        return []

    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.compile_effect_to_ir_ops",
        _compile,
    )
    pipeline = UKReplayPipeline(Path("."))

    current_diagnostics: list[dict[str, Any]] = []
    lowering: list[dict[str, Any]] = []
    assert (
        pipeline.compile_ops_for_statute(
            "ukpga/2000/10",
            pit_date="2026-05-31",
            archive=_Archive(
                {
                    "https://www.legislation.gov.uk/ukpga/1996/46/data.xml": current_xml,
                }
            ),
            effect_diagnostics_out=current_diagnostics,
            lowering_rejections_out=lowering,
        )
        == []
    )
    assert compiled == []
    unresolved = next(
        row
        for row in current_diagnostics
        if row["rule_id"] == "uk_effect_pit_prospective_commencement_unresolved"
    )
    assert unresolved["commencement_status"] == "unresolved"
    assert "prospective feed date is not a commenced effective date" in unresolved["reason"]
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_unresolved"
        for row in lowering
    )
    assert effect.effective_date == "2020-01-01"

    compiled.clear()
    pit_diagnostics: list[dict[str, Any]] = []
    assert (
        pipeline.compile_ops_for_statute(
            "ukpga/2000/10",
            pit_date="2026-05-31",
            archive=_Archive(
                {
                    "https://www.legislation.gov.uk/ukpga/1996/46/2026-05-31/data.xml": pit_xml,
                }
            ),
            effect_diagnostics_out=pit_diagnostics,
        )
        == []
    )
    assert compiled == ["uk_interaction_prospective"]
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_in_force"
        for row in pit_diagnostics
    )


def test_subsection_cite_is_not_admitted_by_the_parent_section_date(monkeypatch) -> None:
    effect = replace(_prospective_effect(), affecting_provisions="s. 17(2)")
    parent_only = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
               RestrictStartDate="2009-10-31"/>
    </Legislation>
    """
    subsection_dated = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
               RestrictStartDate="2009-10-31">
        <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2"
            RestrictStartDate="2015-06-01"/>
      </P1group>
    </Legislation>
    """

    class _Archive:
        def __init__(self, blobs: dict[str, bytes]) -> None:
            self.blobs = blobs

        def get(self, locator: str) -> bytes | None:
            return self.blobs.get(locator)

    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.load_effects_for_statute_from_archive",
        lambda _sid, _archive: [effect],
    )
    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.extract_provision_element_from_bytes",
        lambda _xml, _prov, **_kwargs: None,
    )
    compiled: list[str] = []

    def _compile(effect: UKEffectRecord, _el, sequence: int = 0, **_kwargs: Any) -> list:
        del sequence
        compiled.append(effect.effect_id)
        return []

    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.compile_effect_to_ir_ops",
        _compile,
    )
    pipeline = UKReplayPipeline(Path("."))
    pit_locator = "https://www.legislation.gov.uk/ukpga/1996/46/2026-05-31/data.xml"
    unresolved_rows: list[dict[str, Any]] = []
    assert (
        pipeline.compile_ops_for_statute(
            "ukpga/2000/10",
            pit_date="2026-05-31",
            archive=_Archive({pit_locator: parent_only}),
            effect_diagnostics_out=unresolved_rows,
            lowering_rejections_out=unresolved_rows,
        )
        == []
    )
    assert compiled == []
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_unresolved"
        for row in unresolved_rows
    )
    admitted_rows: list[dict[str, Any]] = []
    assert (
        pipeline.compile_ops_for_statute(
            "ukpga/2000/10",
            pit_date="2026-05-31",
            archive=_Archive({pit_locator: subsection_dated}),
            effect_diagnostics_out=admitted_rows,
        )
        == []
    )
    assert compiled == ["uk_interaction_prospective"]
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_in_force"
        for row in admitted_rows
    )


def test_incomplete_cited_scope_does_not_admit_a_prospective_effect(monkeypatch) -> None:
    compiled: list[str] = []
    holder: dict[str, UKEffectRecord] = {}

    class _Archive:
        def __init__(self, blobs: dict[str, bytes]) -> None:
            self.blobs = blobs

        def get(self, locator: str) -> bytes | None:
            return self.blobs.get(locator)

    def _compile(effect: UKEffectRecord, _el, sequence: int = 0, **_kwargs: Any) -> list:
        del sequence
        compiled.append(effect.effect_id)
        return []

    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.load_effects_for_statute_from_archive",
        lambda _sid, _archive: [holder["effect"]],
    )
    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.extract_provision_element_from_bytes",
        lambda _xml, _prov, **_kwargs: None,
    )
    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.compile_effect_to_ir_ops",
        _compile,
    )
    pipeline = UKReplayPipeline(Path("."))
    pit_locator = "https://www.legislation.gov.uk/ukpga/1996/46/2026-05-31/data.xml"

    def _run(provisions: str, xml: bytes) -> list[dict[str, Any]]:
        compiled.clear()
        holder["effect"] = replace(_prospective_effect(), affecting_provisions=provisions)
        rows: list[dict[str, Any]] = []
        assert (
            pipeline.compile_ops_for_statute(
                "ukpga/2000/10",
                pit_date="2026-05-31",
                archive=_Archive({pit_locator: xml}),
                effect_diagnostics_out=rows,
            )
            == []
        )
        return rows

    section_only = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/1"
          RestrictStartDate="2009-10-31"/>
    </Legislation>
    """
    admitted = _run("s. 1", section_only)
    assert compiled == ["uk_interaction_prospective"]
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_in_force"
        for row in admitted
    )
    for provisions in ("s. 1, s. 2", "ss. 1, 2"):
        withheld = _run(provisions, section_only)
        assert compiled == []
        assert any(
            row["rule_id"] == "uk_effect_pit_prospective_commencement_unresolved"
            for row in withheld
        )

    paragraph_later = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2"
          RestrictStartDate="2010-01-01">
        <P3 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2/b"
            RestrictStartDate="2030-01-01"/>
      </P2>
    </Legislation>
    """
    subsection_rows = _run("s. 17(2)", paragraph_later)
    assert compiled == ["uk_interaction_prospective"]
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_in_force"
        for row in subsection_rows
    )
    paragraph_rows = _run("s. 17(2)(b)", paragraph_later)
    assert compiled == []
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_future_rejected"
        for row in paragraph_rows
    )

    schedule_split = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <Schedules>
        <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/1"
                  RestrictStartDate="2001-01-01">
          <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/1/paragraph/1"
                   RestrictStartDate="2010-01-01"/>
          <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/1/paragraph/2"
                   RestrictStartDate="2030-01-01"/>
        </Schedule>
      </Schedules>
    </Legislation>
    """
    admitted_paragraph = _run("Sch. 1 para. 1", schedule_split)
    assert compiled == ["uk_interaction_prospective"]
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_in_force"
        for row in admitted_paragraph
    )
    for provisions in (
        "Sch. 1 para. 1, 2",
        "Sch. 1 para. 1 and 2",
        "Sch. 1 paras. 1, 2",
        "Sch. 1 paras. 2",
    ):
        future = _run(provisions, schedule_split)
        assert compiled == [], provisions
        assert any(
            row["rule_id"] == "uk_effect_pit_prospective_commencement_future_rejected"
            for row in future
        ), provisions
    for provisions in ("Sch. 1 para. 1-2", "Sch. 1 paras. 1 to 2", "Sch. 1 paras. 1-2"):
        withheld = _run(provisions, schedule_split)
        assert compiled == [], provisions
        assert any(
            row["rule_id"] == "uk_effect_pit_prospective_commencement_unresolved"
            for row in withheld
        ), provisions
    for provisions in (
        "Sch. 1 para. 1(2)",
        "Sch. 1 para. 1(2)(a)",
        "Sch. 1 para. 1(2)(a)(i)",
        "Sch. 1 para. 1(2)(a)(i)(ii)(iii)",
    ):
        withheld = _run(provisions, schedule_split)
        assert compiled == [], provisions
        assert any(
            row["rule_id"] == "uk_effect_pit_prospective_commencement_unresolved"
            for row in withheld
        ), provisions

    nested_schedule = b"""
    <Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation">
      <Schedules>
        <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/1"
                  RestrictStartDate="2001-01-01">
          <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/1/paragraph/1"
                   RestrictStartDate="2030-01-01">
            <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/1/paragraph/1/2"
                RestrictStartDate="2010-01-01"/>
            <P3 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/1/paragraph/1/2/a"/>
          </P1group>
        </Schedule>
      </Schedules>
    </Legislation>
    """
    admitted_suffix = _run("Sch. 1 para. 1(2)", nested_schedule)
    assert compiled == ["uk_interaction_prospective"]
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_in_force"
        for row in admitted_suffix
    )
    future_parent = _run("Sch. 1 para. 1", nested_schedule)
    assert compiled == []
    assert any(
        row["rule_id"] == "uk_effect_pit_prospective_commencement_future_rejected"
        for row in future_parent
    )
    for provisions in ("Sch. 1 para. 1(2)(a)", "Sch. 1 para. 1(2)(a)(i)"):
        withheld = _run(provisions, nested_schedule)
        assert compiled == [], provisions
        assert any(
            row["rule_id"] == "uk_effect_pit_prospective_commencement_unresolved"
            for row in withheld
        ), provisions


def _demo_statute(kind: IRNodeKind, label: str, text: str) -> IRStatute:
    return IRStatute(
        statute_id="ukpga/2000/1",
        title="Demo",
        body=IRNode(
            kind=IRNodeKind.BODY,
            label=None,
            text="",
            children=(
                IRNode(
                    kind=kind,
                    label=label,
                    text=text,
                    attrs={"eId": "local-stale"},
                ),
            ),
        ),
        supplements=(),
    )


def test_flat_grounding_requires_text_and_same_kind() -> None:
    statute = _demo_statute(IRNodeKind.SECTION, "1", "Section 1 body text.")
    executor = UKReplayExecutor(
        statute,
        eid_map={"section-1": "section-99", "body:section-1": "section-99"},
        text_map={"section-99": "a wholly different official provision about harbours"},
    )
    executor.ground_ids()
    assert executor.statute.body.children[0].attrs.get("eId") != "section-99"
    assert all(
        event.get("after_eid") != "section-99"
        for event in executor.oracle_alignment_events
    )

    group = _demo_statute(IRNodeKind.P1GROUP, "1", "1 Section 1 body text that is long enough.")
    group_executor = UKReplayExecutor(
        group,
        eid_map={"section-1": "section-1", "body:section-1": "section-1"},
        text_map={"section-1": "1 section 1 body text that is long enough"},
    )
    group_executor.ground_ids()
    assert group_executor.statute.body.children[0].attrs.get("eId") != "section-1"


def test_ordinal_grounding_requires_the_flat_text_check() -> None:
    statute = _demo_statute(IRNodeKind.SECTION, "1", "Short text.")
    refused = UKReplayExecutor(
        statute,
        eid_map={"body:section[1]": "official-1"},
        text_map={},
    )
    refused.ground_ids()
    assert refused.statute.body.children[0].attrs.get("eId") != "official-1"

    mismatched = UKReplayExecutor(
        statute,
        eid_map={"body:section[1]": "official-1"},
        text_map={"official-1": "no"},
    )
    mismatched.ground_ids()
    assert mismatched.statute.body.children[0].attrs.get("eId") != "official-1"

    oracle_text = _grounding_node_full_text(statute.body.children[0])
    accepted = UKReplayExecutor(
        statute,
        eid_map={"body:section[1]": "official-1"},
        text_map={"official-1": oracle_text},
    )
    accepted.ground_ids()
    section = accepted.statute.body.children[0]
    assert section.attrs.get("eId") == "official-1"
    assert any(
        event.get("match_method") == "ordinal" and event.get("after_eid") == "official-1"
        for event in accepted.oracle_alignment_events
    )


def test_bare_schedule_does_not_normalize_to_schedule_1() -> None:
    assert _normalize_uk_source_container_eid("schedule") == "schedule"
    assert _normalize_uk_source_container_eid("schedule-1") == "schedule-1"
    assert _normalize_uk_source_container_eid("schedule") != _normalize_uk_source_container_eid(
        "schedule-1"
    )


def test_pdf_page_extract_failure_does_not_return_a_partial_layout(monkeypatch) -> None:
    class _Page:
        def __init__(self, fail: bool) -> None:
            self.fail = fail

        def extract_words(self) -> list[dict[str, float | str]]:
            if self.fail:
                raise RuntimeError("unreadable page")
            return [
                {"text": "Hello", "x0": 10.0, "x1": 40.0, "top": 10.0, "height": 11.0}
            ]

    class _Pdf:
        pages = (_Page(False), _Page(True))

        def close(self) -> None:
            return None

    class _Pdfplumber:
        @staticmethod
        def open(_bio: io.BytesIO) -> _Pdf:
            return _Pdf()

    monkeypatch.setattr(
        "lawvm.uk_legislation.pdf_layout_uk.importlib.import_module",
        lambda name: _Pdfplumber if name == "pdfplumber" else __import__(name),
    )
    residuals: list[Any] = []
    assert segment_uk_pdf_layout(b"%PDF-1.4", residuals_out=residuals) is None
    assert [item.page_index for item in residuals] == [1]
    assert residuals[0].rule_id == "uk_pdf_page_word_extraction_failed"
    assert last_pdf_page_read_failures() == tuple(residuals)


def test_start_date_witness_cache_is_hash_keyed_and_clearable() -> None:
    clear_start_date_witness_index_cache()
    xml = b"""<Legislation xmlns="http://www.legislation.gov.uk/namespaces/legislation"/>"""
    affecting_provision_start_date_witnesses("s. 1", xml)
    assert _start_date_witness_index_by_sha256
    assert all(len(key) == 64 for key in _start_date_witness_index_by_sha256)
    clear_start_date_witness_index_cache()
    assert not _start_date_witness_index_by_sha256


def test_definition_entry_patterns_are_cached() -> None:
    _compile_definition_entry_start_pattern.cache_clear()
    _compile_definition_entry_range_pattern.cache_clear()
    start_a = _compile_definition_entry_start_pattern(
        "filing date",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )
    start_b = _compile_definition_entry_start_pattern(
        "filing date",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )
    range_a = _compile_definition_entry_range_pattern(
        "filing date",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )
    range_b = _compile_definition_entry_range_pattern(
        "filing date",
        allow_punctuation_spacing=False,
        allow_word_punctuation_elision=False,
    )
    assert start_a is start_b
    assert range_a is range_b
    assert _compile_definition_entry_start_pattern.cache_info().hits == 1
    assert _compile_definition_entry_range_pattern.cache_info().hits == 1
    assert start_a.search("filing date means the day.")
    assert range_a.search("filing date means the day;")
    _compile_insert_after_definition_start_pattern.cache_clear()
    insert_a = _compile_insert_after_definition_start_pattern(
        "filing date",
        False,
        False,
    )
    insert_b = _compile_insert_after_definition_start_pattern(
        "filing date",
        False,
        False,
    )
    assert insert_a is insert_b
    assert _compile_insert_after_definition_start_pattern.cache_info().hits == 1
    assert insert_a.search('"filing date" means the day.')
    explicit_a = _compile_explicit_section_descendant_ref(r"17")
    explicit_b = _compile_explicit_section_descendant_ref(r"17")
    assert explicit_a is explicit_b
    assert explicit_a.search("see 17(2)(b) below")
    assert _UK_CARRIED_PARAGRAPH_DESCENDANT_TOKEN_RE.search("4(a)")
