"""The Finland editorial-notice owner and the consumers that read it.

Texts marked "corpus" are verbatim Finlex consolidated-oracle node texts
collected from data/finlex.farchive; they are inlined so the test needs no
archive.
"""

import datetime
import subprocess
import sys

from lxml import etree
import pytest

from lawvm.finland.editorial_notice import (
    canonical_amendment_id,
    contains_repeal_notice,
    own_notice_source_amendment_id,
    finlex_editorial_notice_ordinals,
    is_finlex_editorial_notice_text,
    complete_repeal_notice,
    scan_finlex_editorial_notices,
)
from lawvm.finland.oracle_comparison import strip_editorial_annotations
from lawvm.semantic import projection
from lawvm.semantic.projection import semantic_structure_from_oracle
from lawvm.tools import bench, dangling_temporal_cause as dc, evidence, reconcile
from lawvm.tools.oracle_text import _is_repeal_marker_text, build_temporal_spans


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
    assert complete_repeal_notice(prose) is None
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


@pytest.mark.parametrize(
    "notice",
    [
        "84 § ON KUMOTTU p 22/2018 V. 2020, JOKA TULEE VOIMAAN 1.2.2021, AIEMPI SANAMUOTO KUULUU:",
        "1–2momentit OVAT KUMOTTU L 30.4.1998/298.",
        "16 A § OLI VÄLIAIKAISESTI VOIMASSA 1.1.2022–30.6.2022 l:lla 1221/2021.",
        "l:lla 12/1999 MUUTETTU 10 § TULEE VOIMAAN 1.2.2000.",
        "  (29.2.2000/٣٥)  ",
    ],
)
def test_whole_oracle_node_keeps_case_insensitive_notice_forms(notice: str) -> None:
    assert is_finlex_editorial_notice_text(notice)
    assert not is_finlex_editorial_notice_text(f"{notice} Hakijan on liitettävä selvitys.")


def test_inline_editorial_stripping_preserves_its_case_sensitive_grammar() -> None:
    lower = "1–2momentit ovat kumottu L 30.4.1998/298."
    upper = "1–2momentit OVAT KUMOTTU L 30.4.1998/298."
    assert strip_editorial_annotations(f"{lower} Hakijan on liitettävä selvitys.") == (
        "Hakijan on liitettävä selvitys."
    )
    assert strip_editorial_annotations(upper) == upper


def test_whole_oracle_node_rejects_a_long_incomplete_commencement_tail() -> None:
    text = "1 momentti ovat kumottu A 1/2000, joka " + " " * 100_000 + "tulee voimatta."
    assert not is_finlex_editorial_notice_text(text)


def test_jurisdiction_without_a_notice_owner_stays_raw() -> None:
    assert not projection._is_kumottu_editorial_node(
        "2 § on kumottu L:lla 1.1.2000/1.", "section", jurisdiction="xx"
    )


_PROJECT_WITH_ONLY = """
import importlib, sys
from lxml import etree
importlib.import_module(sys.argv[1])
from lawvm.semantic.projection import semantic_structure_from_oracle
node = etree.fromstring(
    '<section xmlns="urn:akn"><num>9 §</num>'
    '<subsection><content><p>1–2 momentit on kumottu L:lla 30.4.1998/298.</p></content></subsection>'
    '<subsection><content><p>Kolmas momentti on voimassa.</p></content></subsection></section>'
)
got = semantic_structure_from_oracle(node)
print(got.children[0].label_basis, got.children[1].label)
"""


@pytest.mark.parametrize(
    "module",
    [
        "lawvm.semantic.projection",
        "lawvm.finland.oracle_comparison",
        "lawvm.finland.oracle_projection",
        "lawvm.finland.structural_section_comparison",
        "lawvm.tools.structural_review",
        "lawvm.tools.export_parquet",
    ],
)
def test_finnish_classification_does_not_depend_on_import_order(module: str) -> None:
    # A fresh interpreter importing only ``module`` must classify the notice
    # exactly as a fully bootstrapped process does.
    result = subprocess.run(
        [sys.executable, "-c", _PROJECT_WITH_ONLY, module],
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
    )
    assert result.stdout.split() == ["editorial_repeal_notice", "3"]


_FIN_NS = "http://data.finlex.fi/schema/finlex"


def _section(*subsections: str) -> bytes:
    body = "".join(f"<subsection><content><p>{text}</p></content></subsection>" for text in subsections)
    return (
        '<section xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" '
        f'xmlns:finlex="{_FIN_NS}" eId="s"><num>3 §</num>{body}</section>'
    ).encode()


_CITED_PROVISIONS = (
    "Jos lupa on kumottu asetuksella 5/1990 säädetyin perustein, hakija voi hakea uutta lupaa.",
    "2 momentti on kumottu L:lla 1.1.2000/5, ks. L 3/1999. Lupa on voimassa viisi vuotta.",
    "Edellä 1 momentissa tarkoitettu päätös on kumottu lailla 12/2005.",
    "Päätös, joka on kumottu L:lla 1.1.2020/5, ei ole täytäntöönpanokelpoinen.",
)


@pytest.mark.parametrize("provision", _CITED_PROVISIONS)
def test_provision_citing_a_repealing_act_stays_current(provision: str) -> None:
    spans = build_temporal_spans(etree.fromstring(_section(provision)), today=datetime.date(2026, 6, 1))

    assert [(span["label"], span["text"]) for span in spans] == [("CURRENT", provision)]


@pytest.mark.parametrize("provision", _CITED_PROVISIONS)
def test_reconcile_keeps_a_provision_citing_a_repealing_act(
    provision: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    section_el = etree.fromstring(_section(provision, "4 momentti on kumottu A:lla 23.1.2025/31."))

    def fake_load(statute_id: str, section_filter: str, at_amendment: str = "", lang: str = "fin") -> dict:
        return {
            "statute_id": statute_id,
            "locator": "finlex://sd-cons/x/main.xml",
            "oracle_cutoff_date": "2025-01-23",
            "oracle_version_amendment_id": "2025/31",
            "found": True,
            "section_el": section_el,
            "error": None,
        }

    monkeypatch.setattr("lawvm.tools.oracle_text.load_oracle_section", fake_load)

    l1 = reconcile.build_oracle_l1("2000/1", "section:3", "2026-06-01")

    assert provision in l1.text
    assert "4 momentti on kumottu" not in l1.text


def test_oracle_text_marks_asetus_repeal_marker_as_note() -> None:
    # corpus: an A:lla marker was previously labeled as current law.
    assert _is_repeal_marker_text("2 momentti on kumottu A:lla 23.1.2025/31.")
    assert _is_repeal_marker_text("4 momentti on kumottu L:lla 22.5.2026/380, joka tulee voimaan 1.9.2026.")


def test_blame_source_reads_the_provisions_own_notice() -> None:
    # corpus
    assert own_notice_source_amendment_id("2 momentti on kumottu lailla 24.7.1981/556.") == "1981/556"
    assert own_notice_source_amendment_id("4 § on kumottu P:llä 8.11.2013/415 v. 2014.") == "2013/415"
    assert own_notice_source_amendment_id("86 § 86 § on kumottu lailla 31.8.1978/671.") == "1978/671"
    assert own_notice_source_amendment_id(
        "21 b § oli väliaikaisesti voimassa 24.11.2021–30.1.2022 L 984/2021."
    ) == "2021/984"
    assert own_notice_source_amendment_id("Tilinpäätös on annettava.") == ""


@pytest.mark.parametrize(
    "text",
    [
        # corpus-shaped authorial notes about other acts
        "Lukiolain 629/1998 18 § on kumottu lailla 714/2018.",
        "Ks. L kunnallisesta viranhaltijasta 304/2003 sekä L:n 734/1992 4 §, joka on kumottu L:lla 30.12.2020/1201.",
        "LuonnonsuojeluL 71/1923 on kumottu L:lla 1096/1996.",
        "Toisen lain 3 § on kumottu L:lla 5/2001.",
        # provision prose citing a repealing act
        "Jos lupa on kumottu asetuksella 5/1990 säädetyin perustein, hakija voi hakea uutta lupaa.",
        "Edellä 1 momentissa tarkoitettu päätös on kumottu lailla 12/2005.",
    ],
)
def test_blame_source_ignores_notes_about_other_acts(text: str) -> None:
    assert own_notice_source_amendment_id(text) == ""
    item = {"blame_source": "", "oracle_text": text}
    assert evidence._recover_oracle_artifact_blame_source(item) == ""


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
