"""Commencement lookup primitive for an affecting act's provisions (§6.8 resolver core)."""
from lawvm.uk_legislation.affecting_act_commencement import (
    START_DATE_PROVENANCE_EXACT,
    START_DATE_PROVENANCE_INHERITED,
    _provision_kind_for_id,
    affecting_provision_in_force,
    affecting_provision_start_date_witnesses,
    affecting_provision_start_dates,
    parse_affecting_provision_refs,
)

_NS = "http://www.legislation.gov.uk/namespaces/legislation"

# Minimal affecting-act XML: section 17 in force 2009-10-31, schedule 5 in force
# 2099-01-01 (genuinely future), section 16 with no start date. Schedules also
# pin that root, Part, and paragraph dates stay distinct.
_AFFECTING_XML = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Body>
    <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/16">
      <P1/>
    </P1group>
    <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
             RestrictStartDate="2009-10-31">
      <P1/>
    </P1group>
  </Body>
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/1999/8/schedule/1"
              RestrictStartDate="2007-03-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1999/8/schedule/1/paragraph/p13"
               RestrictStartDate="1999-09-08"/>
    </Schedule>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/1999/8/schedule/3"
              RestrictStartDate="2022-07-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1999/8/schedule/3/paragraph/1A"
               RestrictStartDate="2012-08-01"/>
    </Schedule>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/1999/8/schedule/4">
      <Part IdURI="http://www.legislation.gov.uk/id/ukpga/1999/8/schedule/4/part/III"
            RestrictStartDate="2015-04-01"/>
    </Schedule>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/schedule/5"
              RestrictStartDate="2099-01-01"/>
  </Schedules>
</Legislation>
""".encode()

class TestParseRefs:
    def test_section_and_schedule(self) -> None:
        refs = parse_affecting_provision_refs("s. 17(2)(b) Sch. 7 Pt. 3")
        assert refs["section"] == set()
        assert refs["subsection"] == set()
        assert refs["paragraph"] == {"17/2/b"}
        assert refs["unresolved"] == set()
        assert refs["schedule"] == set()
        assert refs["schedule_part"] == {"7/iii"}

    def test_plural_section_list_keeps_every_member(self) -> None:
        refs = parse_affecting_provision_refs("ss. 1, 2")
        assert refs["section"] == {"1", "2"}
        assert refs["unresolved"] == set()
        repeated = parse_affecting_provision_refs("s. 1, s. 2")
        assert repeated["section"] == {"1", "2"}
        assert repeated["unresolved"] == set()

    def test_deeper_than_a_paragraph_is_residue(self) -> None:
        refs = parse_affecting_provision_refs("s. 17(2)(b)(i)")
        assert refs["section"] == set()
        assert refs["subsection"] == set()
        assert refs["paragraph"] == set()
        assert refs["unresolved"] == {"17(2)(b)(i)"}

    def test_schedule_only(self) -> None:
        refs = parse_affecting_provision_refs("Sch. 5")
        assert refs["schedule"] == {"5"}
        assert refs["section"] == set()

    def test_plural_schedule_list_keeps_every_member(self) -> None:
        refs = parse_affecting_provision_refs("Schs. 1, 2")
        assert refs["schedule"] == {"1", "2"}
        assert refs["unresolved"] == set()
        joined = parse_affecting_provision_refs("Sch. 1 and 2")
        assert joined["schedule"] == {"1", "2"}
        repeated = parse_affecting_provision_refs("Sch. 1, Sch. 2")
        assert repeated["schedule"] == {"1", "2"}
        assert repeated["unresolved"] == set()

    def test_schedule_range_stays_unresolved(self) -> None:
        refs = parse_affecting_provision_refs("Schs. 1 to 2")
        assert refs["schedule"] == set()
        assert refs["unresolved"]
        dashed = parse_affecting_provision_refs("Sch. 1-3")
        assert dashed["schedule"] == set()
        assert dashed["unresolved"]

    def test_letter_suffix_section(self) -> None:
        assert parse_affecting_provision_refs("s. 23A")["section"] == {"23a"}

    def test_schedule_trail_stops_before_next_top_level_ref(self) -> None:
        refs = parse_affecting_provision_refs("Sch. 5 and s. 17 para. 2")
        assert refs["schedule"] == {"5"}
        assert refs["schedule_paragraph"] == set()

    def test_schedule_paragraph_ref_is_specific(self) -> None:
        refs = parse_affecting_provision_refs("Sch. 3 para. 1A")
        assert refs["schedule"] == set()
        assert refs["schedule_paragraph"] == {"3/1a"}

    def test_schedule_paragraph_list_keeps_every_member(self) -> None:
        listed = parse_affecting_provision_refs("Sch. 1 para. 1, 2")
        assert listed["schedule"] == set()
        assert listed["schedule_paragraph"] == {"1/1", "1/2"}
        assert listed["unresolved"] == set()
        joined = parse_affecting_provision_refs("Sch. 1 para. 1 and 2")
        assert joined["schedule_paragraph"] == {"1/1", "1/2"}
        assert joined["unresolved"] == set()
        plural = parse_affecting_provision_refs("Sch. 1 paras. 1, 2")
        assert plural["schedule"] == set()
        assert plural["schedule_paragraph"] == {"1/1", "1/2"}
        words = parse_affecting_provision_refs("Schedule 1 paragraphs 1 and 2")
        assert words["schedule"] == set()
        assert words["schedule_paragraph"] == {"1/1", "1/2"}
        repeated = parse_affecting_provision_refs("Sch. 1 para. 1, para. 2")
        assert repeated["schedule_paragraph"] == {"1/1", "1/2"}
        assert repeated["unresolved"] == set()

    def test_schedule_paragraph_range_does_not_collapse(self) -> None:
        for cite in ("Sch. 1 para. 1-2", "Sch. 1 paras. 1 to 2", "Sch. 1 paras. 1-2"):
            refs = parse_affecting_provision_refs(cite)
            assert refs["schedule"] == set()
            assert refs["schedule_paragraph"] == set()
            assert refs["unresolved"]

    def test_schedule_paragraph_parenthetical_keeps_its_depth(self) -> None:
        one = parse_affecting_provision_refs("Sch. 1 para. 1(2)")
        assert one["schedule"] == set()
        assert one["schedule_paragraph"] == {"1/1/2"}
        assert one["unresolved"] == set()
        two = parse_affecting_provision_refs("Sch. 1 para. 1(2)(a)")
        assert two["schedule_paragraph"] == {"1/1/2/a"}
        assert two["unresolved"] == set()
        three = parse_affecting_provision_refs("Sch. 1 para. 1(2)(a)(i)")
        assert three["schedule_paragraph"] == {"1/1/2/a/i"}
        assert "1/1" not in three["schedule_paragraph"]
        assert three["unresolved"] == set()
        listed = parse_affecting_provision_refs("Sch. 1 para. 1(2), 2")
        assert listed["schedule_paragraph"] == {"1/1/2", "1/2"}
        assert listed["unresolved"] == set()
        unsupported = parse_affecting_provision_refs("Sch. 1 para. 1(2)(a)(i)(ii)(iii)")
        assert unsupported["schedule"] == set()
        assert unsupported["schedule_paragraph"] == set()
        assert unsupported["unresolved"]

    def test_id_uri_kind_parser_preserves_supported_shapes(self) -> None:
        assert _provision_kind_for_id("/section/17") == ("section", "17")
        assert _provision_kind_for_id("/section/17/2") == ("subsection", "17/2")
        assert _provision_kind_for_id("/section/17/2/b") == ("paragraph", "17/2/b")
        assert _provision_kind_for_id("/section/17/2/b/i") is None
        assert _provision_kind_for_id("/schedule/3/paragraph/p13") == (
            "schedule_paragraph",
            "3/13",
        )
        assert _provision_kind_for_id("/schedule/1/paragraph/1") == (
            "schedule_paragraph",
            "1/1",
        )
        assert _provision_kind_for_id("/schedule/1/paragraph/1/2") == (
            "schedule_paragraph",
            "1/1/2",
        )
        assert _provision_kind_for_id("/schedule/1/paragraph/1/2/a") == (
            "schedule_paragraph",
            "1/1/2/a",
        )
        assert _provision_kind_for_id("/schedule/1/paragraph/1/2/a/i") == (
            "schedule_paragraph",
            "1/1/2/a/i",
        )
        assert _provision_kind_for_id("/schedule/1/paragraph/1/2") != (
            "schedule_paragraph",
            "1/1",
        )
        assert _provision_kind_for_id("/schedules/4/part/III") == (
            "schedule_part",
            "4/iii",
        )
        assert _provision_kind_for_id("/schedule/5") == ("schedule", "5")
        assert _provision_kind_for_id("/chapter/2") is None


class TestStartDates:
    def test_resolves_section_start_date(self) -> None:
        assert affecting_provision_start_dates("s. 17", _AFFECTING_XML) == ["2009-10-31"]

    def test_unresolved_provision_yields_nothing(self) -> None:
        # section 16 has no RestrictStartDate, section 99 does not exist
        assert affecting_provision_start_dates("s. 16", _AFFECTING_XML) == []
        assert affecting_provision_start_dates("s. 99", _AFFECTING_XML) == []

    def test_inherits_date_from_versioned_p1group_when_leaf_has_no_date(self) -> None:
        xml = f"""
        <Legislation xmlns="{_NS}">
          <Body>
            <P1group RestrictStartDate="2024-06-01">
              <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/2024/1/section/2"/>
            </P1group>
          </Body>
        </Legislation>
        """.encode()
        witnesses = affecting_provision_start_date_witnesses("s. 2", xml)
        assert len(witnesses) == 1
        assert witnesses[0].date == "2024-06-01"
        assert witnesses[0].provenance == START_DATE_PROVENANCE_INHERITED
        assert witnesses[0].source_tag == "P1group"
        assert affecting_provision_start_dates("s. 2", xml) == ["2024-06-01"]

    def test_exact_leaf_date_wins_over_inherited_wrapper_date(self) -> None:
        xml = f"""
        <Legislation xmlns="{_NS}">
          <Body>
            <P1group RestrictStartDate="2024-06-01">
              <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/2024/1/section/2"
                  RestrictStartDate="2025-01-01"/>
            </P1group>
          </Body>
        </Legislation>
        """.encode()
        witnesses = affecting_provision_start_date_witnesses("s. 2", xml)
        assert len(witnesses) == 1
        assert witnesses[0].date == "2025-01-01"
        assert witnesses[0].provenance == START_DATE_PROVENANCE_EXACT

    def test_dated_document_shell_is_not_inherited(self) -> None:
        xml = f"""
        <Legislation xmlns="{_NS}" RestrictStartDate="2024-06-01">
          <Body>
            <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/2024/1/section/2"/>
          </Body>
        </Legislation>
        """.encode()
        assert affecting_provision_start_date_witnesses("s. 2", xml) == ()

    def test_no_xml_yields_nothing(self) -> None:
        assert affecting_provision_start_dates("s. 17", None) == []

    def test_schedule_root_date_does_not_inherit_paragraph_date(self) -> None:
        assert affecting_provision_start_dates("Sch. 1", _AFFECTING_XML) == ["2007-03-01"]

    def test_schedule_paragraph_date_is_exact(self) -> None:
        assert affecting_provision_start_dates("Sch. 1 para. 13", _AFFECTING_XML) == [
            "1999-09-08"
        ]
        assert affecting_provision_start_dates("Sch. 3 para. 1A", _AFFECTING_XML) == [
            "2012-08-01"
        ]

    def test_schedule_part_date_accepts_arabic_source_ref(self) -> None:
        assert affecting_provision_start_dates("Sch. 4 Pt. 3", _AFFECTING_XML) == [
            "2015-04-01"
        ]


class TestInForce:
    def test_in_force_when_start_date_before_as_of(self) -> None:
        assert affecting_provision_in_force("s. 17", _AFFECTING_XML, as_of="2026-05-30") is True

    def test_not_in_force_when_genuinely_future(self) -> None:
        # schedule 5 starts 2099 — genuinely uncommenced as of 2026
        assert affecting_provision_in_force("Sch. 5", _AFFECTING_XML, as_of="2026-05-30") is False

    def test_unknown_when_unresolved(self) -> None:
        # never guess: an unresolvable affecting provision is tri-state None
        assert affecting_provision_in_force("s. 16", _AFFECTING_XML, as_of="2026-05-30") is None
        assert affecting_provision_in_force("Sch. 2 para. 6", _AFFECTING_XML, as_of="2026-05-30") is None

    def test_schedule_root_and_paragraph_have_separate_in_force_results(self) -> None:
        assert affecting_provision_in_force("Sch. 3", _AFFECTING_XML, as_of="2020-01-01") is False
        assert (
            affecting_provision_in_force("Sch. 3 para. 1A", _AFFECTING_XML, as_of="2020-01-01")
            is True
        )

    def test_all_cited_must_be_in_force(self) -> None:
        # cites section 17 (in force) AND schedule 5 (future) -> not fully in force
        assert affecting_provision_in_force("s. 17 Sch. 5", _AFFECTING_XML, as_of="2026-05-30") is False

    def test_schedule_paragraph_list_needs_every_member(self) -> None:
        xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1"
              RestrictStartDate="2001-01-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1"
               RestrictStartDate="2010-01-01"/>
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/2"
               RestrictStartDate="2030-01-01"/>
    </Schedule>
  </Schedules>
</Legislation>
""".encode()
        assert affecting_provision_in_force("Sch. 1", xml, as_of="2026-01-01") is True
        assert affecting_provision_in_force("Sch. 1 para. 1", xml, as_of="2026-01-01") is True
        assert affecting_provision_in_force("Sch. 1 para. 2", xml, as_of="2026-01-01") is False
        assert affecting_provision_in_force("Sch. 1 paras. 2", xml, as_of="2026-01-01") is False
        assert affecting_provision_start_dates("Sch. 1 para. 1, 2", xml) == [
            "2010-01-01",
            "2030-01-01",
        ]
        assert affecting_provision_in_force("Sch. 1 para. 1, 2", xml, as_of="2026-01-01") is False
        assert affecting_provision_in_force("Sch. 1 para. 1 and 2", xml, as_of="2026-01-01") is False
        assert affecting_provision_in_force("Sch. 1 paras. 1, 2", xml, as_of="2026-01-01") is False
        assert affecting_provision_in_force("Sch. 1 para. 1 and 2", xml, as_of="2030-01-01") is True
        assert affecting_provision_in_force("Sch. 1 para. 1-2", xml, as_of="2030-01-01") is None
        assert affecting_provision_in_force("Sch. 1 paras. 1 to 2", xml, as_of="2030-01-01") is None
        missing = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1"
              RestrictStartDate="2001-01-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1"
               RestrictStartDate="2010-01-01"/>
    </Schedule>
  </Schedules>
</Legislation>
""".encode()
        assert affecting_provision_in_force("Sch. 1 para. 1, 2", missing, as_of="2026-01-01") is None
        assert affecting_provision_in_force("Sch. 1 paras. 1 and 2", missing, as_of="2026-01-01") is None

    def test_schedule_paragraph_suffix_does_not_use_the_parent_date(self) -> None:
        xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1"
              RestrictStartDate="2001-01-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1"
               RestrictStartDate="2010-01-01">
        <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1/2"
            RestrictStartDate="2030-01-01"/>
        <P3 IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1/2/a"/>
      </P1group>
    </Schedule>
  </Schedules>
</Legislation>
""".encode()
        assert affecting_provision_in_force("Sch. 1", xml, as_of="2026-01-01") is True
        assert affecting_provision_in_force("Sch. 1 para. 1", xml, as_of="2026-01-01") is True
        assert affecting_provision_start_dates("Sch. 1 para. 1(2)", xml) == ["2030-01-01"]
        assert affecting_provision_in_force("Sch. 1 para. 1(2)", xml, as_of="2026-01-01") is False
        assert affecting_provision_in_force("Sch. 1 para. 1(2)", xml, as_of="2030-01-01") is True
        for cite in ("Sch. 1 para. 1(2)(a)", "Sch. 1 para. 1(2)(a)(i)"):
            assert affecting_provision_start_dates(cite, xml) == []
            assert affecting_provision_in_force(cite, xml, as_of="2030-01-01") is None
        parent_only = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1"
              RestrictStartDate="2001-01-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1"
               RestrictStartDate="2010-01-01"/>
    </Schedule>
  </Schedules>
</Legislation>
""".encode()
        for cite in (
            "Sch. 1 para. 1(2)",
            "Sch. 1 para. 1(2)(a)",
            "Sch. 1 para. 1(2)(a)(i)",
            "Sch. 1 para. 1(2)(a)(i)(ii)(iii)",
        ):
            assert affecting_provision_start_dates(cite, parent_only) == []
            assert affecting_provision_in_force(cite, parent_only, as_of="2026-01-01") is None
        wrapped = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1"
              RestrictStartDate="2001-01-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1"
               RestrictStartDate="2010-01-01">
        <P2group RestrictStartDate="2012-04-01">
          <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1/2"/>
        </P2group>
      </P1group>
    </Schedule>
  </Schedules>
</Legislation>
""".encode()
        assert affecting_provision_start_dates("Sch. 1 para. 1(2)", wrapped) == ["2012-04-01"]
        assert affecting_provision_in_force("Sch. 1 para. 1(2)", wrapped, as_of="2011-01-01") is False
        assert affecting_provision_in_force("Sch. 1 para. 1", wrapped, as_of="2011-01-01") is True
        direct_child = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1"
              RestrictStartDate="2001-01-01">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1"
               RestrictStartDate="2010-01-01">
        <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1/2"/>
      </P1group>
    </Schedule>
  </Schedules>
</Legislation>
""".encode()
        assert affecting_provision_start_dates("Sch. 1 para. 1(2)", direct_child) == []
        assert affecting_provision_in_force("Sch. 1 para. 1(2)", direct_child, as_of="2026-01-01") is None
        point_under_subparagraph = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1">
      <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1">
        <P2group RestrictStartDate="2014-05-01">
          <P3 IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1/paragraph/1/2/a"/>
        </P2group>
      </P1group>
    </Schedule>
  </Schedules>
</Legislation>
""".encode()
        assert affecting_provision_start_dates("Sch. 1 para. 1(2)(a)", point_under_subparagraph) == []
        assert affecting_provision_in_force(
            "Sch. 1 para. 1(2)(a)", point_under_subparagraph, as_of="2020-01-01"
        ) is None

    def test_plural_schedule_list_needs_every_member(self) -> None:
        xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Schedules>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/1"
              RestrictStartDate="2010-01-01"/>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/2"/>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/4"
              RestrictStartDate="2011-01-01"/>
    <Schedule IdURI="http://www.legislation.gov.uk/id/ukpga/2010/1/schedule/3"
              RestrictStartDate="2030-01-01"/>
  </Schedules>
</Legislation>
""".encode()
        assert affecting_provision_in_force("Schs. 1, 4", xml, as_of="2026-01-01") is True
        assert affecting_provision_in_force("Schs. 1, 3", xml, as_of="2026-01-01") is False
        assert affecting_provision_in_force("Sch. 1, Sch. 3", xml, as_of="2026-01-01") is False
        assert affecting_provision_in_force("Schs. 1, 2", xml, as_of="2026-01-01") is None
        assert affecting_provision_in_force("Schs. 1 to 3", xml, as_of="2026-01-01") is None
        assert affecting_provision_in_force("Sch. 1-3", xml, as_of="2026-01-01") is None

    def test_subsection_does_not_inherit_the_section_wrapper_date(self) -> None:
        assert (
            affecting_provision_in_force(
                "s. 17(2)(b)",
                _AFFECTING_XML,
                as_of="2026-05-30",
            )
            is None
        )
        later = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Body>
    <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
             RestrictStartDate="2009-10-31">
      <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"/>
      <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2"
          RestrictStartDate="2015-06-01"/>
    </P1group>
  </Body>
</Legislation>
""".encode()
        assert affecting_provision_in_force("s. 17", later, as_of="2012-01-01") is True
        assert affecting_provision_in_force("s. 17(2)", later, as_of="2012-01-01") is False
        assert affecting_provision_in_force("s. 17(2)", later, as_of="2015-06-01") is True
        assert (
            affecting_provision_in_force("s. 17(2)(b)", later, as_of="2015-06-01")
            is None
        )
        mixed = affecting_provision_in_force(
            "s. 17 and s. 18(1)",
            later,
            as_of="2020-01-01",
        )
        assert mixed is None
        nested = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <Body>
    <P1group IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17"
             RestrictStartDate="2009-10-31">
      <P2group RestrictStartDate="2011-04-01">
        <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2"/>
      </P2group>
    </P1group>
  </Body>
</Legislation>
""".encode()
        assert affecting_provision_start_dates("s. 17(2)", nested) == ["2011-04-01"]
        assert affecting_provision_in_force("s. 17(2)", nested, as_of="2010-01-01") is False

    def test_incomplete_list_is_not_in_force(self) -> None:
        xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/1"
      RestrictStartDate="2009-10-31"/>
</Legislation>
""".encode()
        assert affecting_provision_in_force("s. 1", xml, as_of="2026-05-30") is True
        assert affecting_provision_in_force("s. 2", xml, as_of="2026-05-30") is None
        assert affecting_provision_in_force("s. 1, s. 2", xml, as_of="2026-05-30") is None
        assert affecting_provision_in_force("ss. 1, 2", xml, as_of="2026-05-30") is None
        both = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/1"
      RestrictStartDate="2009-10-31"/>
  <P1 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/2"
      RestrictStartDate="2011-01-01"/>
</Legislation>
""".encode()
        assert affecting_provision_in_force("ss. 1, 2", both, as_of="2026-05-30") is True
        assert affecting_provision_in_force("s. 1, s. 2", both, as_of="2010-01-01") is False

    def test_paragraph_uses_its_own_commencement(self) -> None:
        xml = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <P2 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2"
      RestrictStartDate="2010-01-01">
    <P3 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2/b"
        RestrictStartDate="2030-01-01"/>
  </P2>
</Legislation>
""".encode()
        assert affecting_provision_in_force("s. 17(2)", xml, as_of="2026-05-30") is True
        assert affecting_provision_in_force("s. 17(2)(b)", xml, as_of="2026-05-30") is False
        assert parse_affecting_provision_refs("s. 17(2)(b)")["section"] == set()
        witnessed = f"""<?xml version="1.0"?>
<Legislation xmlns="{_NS}">
  <P3group RestrictStartDate="2012-04-01">
    <P3 IdURI="http://www.legislation.gov.uk/id/ukpga/1996/46/section/17/2/b"/>
  </P3group>
</Legislation>
""".encode()
        assert (
            affecting_provision_in_force("s. 17(2)(b)", witnessed, as_of="2026-05-30")
            is True
        )
