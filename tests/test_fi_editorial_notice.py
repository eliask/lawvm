"""The Finland editorial-notice owner and the consumers that read it.

Texts marked "corpus" are verbatim Finlex consolidated-oracle node texts
collected from data/finlex.farchive; they are inlined so the test needs no
archive.
"""

from lxml import etree
import pytest

import lawvm.finland.inline_repeal_stub  # noqa: F401 — Finland projection bootstrap
from lawvm.finland.editorial_notice import (
    canonical_amendment_id,
    contains_repeal_notice,
    editorial_notice_source_amendment_id,
    finlex_editorial_notice_ordinals,
    is_finlex_editorial_notice_text,
    opens_with_repeal_notice,
    scan_finlex_editorial_notices,
)
from lawvm.semantic import projection
from lawvm.semantic.projection import semantic_structure_from_oracle
from lawvm.tools import bench, dangling_temporal_cause as dc
from lawvm.tools.oracle_text import _is_repeal_marker_text


def test_scanner_reads_unit_range_authority_and_citation() -> None:
    (notice,) = scan_finlex_editorial_notices(
        "1–2 momentit on kumottu A:lla 30.4.1998/298, joka tulee voimaan 1.5.1998."
    )

    assert notice.kind == "repeal"
    assert notice.unit == "subsection"
    assert notice.spec == "1–2"
    assert notice.ordinals == (1, 2)
    assert notice.authority == "A:lla"
    assert notice.citation == "30.4.1998/298"
    assert notice.amendment_id == "1998/298"
    assert notice.start == 0


def test_scanner_reads_title_between_authority_and_citation() -> None:
    # corpus
    (notice,) = scan_finlex_editorial_notices(
        "1 momentti on kumottu L:lla isyyslain voimaanpanosta 5.9.1975/701."
    )

    assert notice.amendment_id == "1975/701"
    assert notice.ordinals == (1,)


def test_scanner_reads_temporary_validity_notice() -> None:
    (notice,) = scan_finlex_editorial_notices(
        "16 a § oli väliaikaisesti voimassa 1.1.2022–30.6.2022 L:lla 1221/2021."
    )

    assert notice.kind == "temporary_validity"
    assert notice.unit == "section"
    assert notice.spec == "16 a"
    assert notice.ordinals == ()
    assert notice.amendment_id == "2021/1221"


def test_lettered_and_enumerated_specs() -> None:
    assert scan_finlex_editorial_notices("3 a–4 § on kumottu L:lla 1.1.2000/5.")[0].ordinals == ()
    assert scan_finlex_editorial_notices("1, 2 ja 3 kohta on kumottu L:lla 1.1.2020/123.")[0].ordinals == (1, 2, 3)


def test_canonical_amendment_id_forms() -> None:
    assert canonical_amendment_id("16.4.1987/411") == "1987/411"
    assert canonical_amendment_id("984/2021") == "2021/984"
    assert canonical_amendment_id("2000/12") == ""


def test_bare_on_kumottu_in_prose_is_not_a_notice() -> None:
    prose = "Jos sopimus on kumottu lailla tai asetuksella, sovelletaan mitä L:lla 5/2020 säädetään."

    assert not contains_repeal_notice(prose)
    assert not opens_with_repeal_notice(prose)
    assert not contains_repeal_notice("Päätös, joka on kumottu hallinto-oikeudessa, ei ole täytäntöönpanokelpoinen.")


def test_ordinals_ignore_notice_about_a_kohta_of_a_momentti() -> None:
    # corpus: the notice is about kohta d of momentti 1, not about momentti 1.
    text = "1 momentin vanha d kohta on kumottu ja kohdat e–h muutettu kohdiksi d–g P:llä 13.11.1998/846."

    assert is_finlex_editorial_notice_text(text)
    assert finlex_editorial_notice_ordinals(text) is None


def test_ordinals_read_past_parenthetical_former_number() -> None:
    # corpus
    assert finlex_editorial_notice_ordinals(
        "4 momentti (aikaisempi 3 momentti) on kumottu L:lla 11.4.2003/298."
    ) == [4]


def test_oracle_projection_dispatches_to_the_finland_owner() -> None:
    node = etree.fromstring(
        """
        <section xmlns="urn:akn">
          <num>9 §</num>
          <subsection><content><p>1–2 momentit on kumottu L:lla 30.4.1998/298.</p></content></subsection>
          <subsection><content><p>Kolmas momentti on voimassa.</p></content></subsection>
        </section>
        """
    )

    got = semantic_structure_from_oracle(node)

    assert got is not None
    editorial, surviving = got.children
    assert editorial.label_basis == "editorial_repeal_notice"
    assert editorial.label == "1"
    # Repeal does not shift ordinals: the surviving momentti keeps ordinal 3.
    assert surviving.label == "3"


def test_projection_without_a_registered_recognizer_fails_loud() -> None:
    with pytest.raises(projection.OracleEditorialRecognizerMissing):
        projection._is_kumottu_editorial_node("2 § on kumottu L:lla 1.1.2000/1.", "section", jurisdiction="xx")


def test_oracle_text_marks_asetus_repeal_marker_as_note() -> None:
    # corpus: an A:lla marker was previously labeled as current law.
    assert _is_repeal_marker_text("2 momentti on kumottu A:lla 23.1.2025/31.")
    assert _is_repeal_marker_text("4 momentti on kumottu L:lla 22.5.2026/380, joka tulee voimaan 1.9.2026.")


def test_blame_source_reads_lailla_and_titled_citations() -> None:
    # corpus
    assert editorial_notice_source_amendment_id("2 momentti on kumottu lailla 24.7.1981/556.") == "1981/556"
    assert editorial_notice_source_amendment_id("4 § on kumottu P:llä 8.11.2013/415 v. 2014.") == "2013/415"
    assert editorial_notice_source_amendment_id("Tilinpäätös on annettava.") == ""


def test_bench_diagnosis_reads_notice_owner() -> None:
    # corpus: abbreviated authority without citation still marks the oracle as editorial.
    assert bench._classify_section_pair(None, None, "Liite on kumottu A:lla. (28.9.2022/837)") == "KUMOTTU_ORACLE"
    assert bench._classify_section_pair(None, None, "Uusi pykälä lisätään.") == "UNCOVERED_INSERT"


class _Store:
    def __init__(self, xml: bytes) -> None:
        self._xml = xml

    def read_oracle(self, sid: str) -> bytes | None:
        return self._xml


def test_dangling_momentti_note_does_not_cover_a_section() -> None:
    xml = (
        "<body><section><num>5 §</num><subsection>"
        "<p>2 momentti on kumottu L:lla <ref>1.1.2000/5</ref>.</p>"
        "</subsection></section></body>"
    ).encode()
    oracle = dc.RepealNoteCauseOracle(_Store(xml))

    assert oracle.classify("1999/1", "1999/1/2") == (dc.CAUSE_UNDETERMINED, None)


def test_dangling_note_about_another_act_is_not_this_acts_repeal() -> None:
    # corpus: an authorial note naming another act's section.
    xml = (
        "<body><hcontainer name='noteAuthorial'><p>PerusopetusL:n 628/1998 17 § on kumottu "
        "L:lla 1090/2024, ks. PerusopetusL 628/1998 4 a luku.</p></hcontainer>"
        "<section><num>84 §</num><p><i>84 § on kumottu L:lla <ref>16.4.1987/411</ref>.</i></p></section></body>"
    ).encode()
    oracle = dc.RepealNoteCauseOracle(_Store(xml))

    assert oracle.classify("1999/1", "1999/1/17") == (dc.CAUSE_UNDETERMINED, None)
    cause, evidence = oracle.classify("1999/1", "1999/1/84")
    assert cause == dc.CAUSE_REPEALED_TARGET
    assert evidence == dc.RepealNoteEvidence(spec="84", unit="§", amending_act="16.4.1987/411")


def test_dangling_unparseable_oracle_stays_undetermined() -> None:
    oracle = dc.RepealNoteCauseOracle(_Store(b"<body><p>84 \xc2\xa7 on kumottu"))

    assert oracle.classify("1999/1", "1999/1/84") == (dc.CAUSE_UNDETERMINED, None)


def test_dangling_range_note_after_container_coordinate() -> None:
    # corpus 1929/234: the part III range note carries its container prefix.
    xml = (
        "<body><part><num>III OSA</num><content><p>III osa, 67–84 § on kumottu L:lla "
        "<ref href='#entryIntoForce_19870411'>16.4.1987/411</ref>.</p></content></part></body>"
    ).encode()
    oracle = dc.RepealNoteCauseOracle(_Store(xml))

    cause, evidence = oracle.classify("1929/234", "1929/234/70")
    assert cause == dc.CAUSE_REPEALED_TARGET
    assert evidence == dc.RepealNoteEvidence(spec="67–84", unit="§", amending_act="16.4.1987/411")
