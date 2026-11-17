import datetime as dt
from pathlib import Path
from typing import cast

from lxml import etree

from lawvm.corpus_store import CorpusStore
from lawvm.finland import consolidated_artifacts
from lawvm.finland import consolidated_store
from lawvm.finland import corpus as fi_corpus
from lawvm.finland.consolidated_artifacts import (
    ConsolidatedArtifactSelector,
    canonical_consolidated_locator,
    consolidated_family_key,
    consolidated_locator_sort_key,
    extract_consolidated_xml_identity,
)
from lawvm.finland.transparent_store import TransparentCorpusStore

def _xml(*, frbrthis_version: str, frbrversion_number: str, date_consolidated: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <meta>
      <identification>
        <FRBRWork>
          <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@{frbrthis_version}/!main"/>
        </FRBRWork>
        <FRBRExpression>
          <FRBRlanguage language="fin"/>
          <FRBRversionNumber value="{frbrversion_number}"/>
        </FRBRExpression>
        <FRBRManifestation>
          <FRBRdate name="dateConsolidated" date="{date_consolidated}"/>
        </FRBRManifestation>
      </identification>
    </meta>
  </act>
</akomaNtoso>
""".encode()


def _xml_lang(
    *,
    lang: str,
    frbrthis_version: str,
    frbrversion_number: str,
    date_consolidated: str,
) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <meta>
      <identification>
        <FRBRWork>
          <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/{lang}@{frbrthis_version}/!main"/>
        </FRBRWork>
        <FRBRExpression>
          <FRBRlanguage language="{lang}"/>
          <FRBRversionNumber value="{frbrversion_number}"/>
        </FRBRExpression>
        <FRBRManifestation>
          <FRBRdate name="dateConsolidated" date="{date_consolidated}"/>
        </FRBRManifestation>
      </identification>
    </meta>
  </act>
</akomaNtoso>
""".encode()


def _source_xml(*, effective_date: str, issued_date: str | None = None) -> bytes:
    issued = issued_date or effective_date
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <act>
    <meta>
      <identification>
        <FRBRManifestation>
          <FRBRdate name="dateIssued" date="{issued}"/>
        </FRBRManifestation>
      </identification>
      <proprietary>
        <dateEntryIntoForce date="{effective_date}"/>
      </proprietary>
    </meta>
    <dateEntryIntoForce date="{effective_date}"/>
  </act>
</akomaNtoso>
""".encode()


def test_strip_editorial_notes_removes_prior_wording_sibling() -> None:
    root = etree.fromstring(
        b"""<body xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
             xmlns:finlex="http://data.finlex.fi/schema/finlex">
          <section eId="sec_4av20100489">
            <num>4 a \xc2\xa7</num>
            <subsection eId="sec_4av20100489__subsec_1v20230053">
              <content><p>Current first subsection.</p></content>
            </subsection>
            <hcontainer eId="note_3" name="noteAuthorial" finlex:outline="huomautus">
              <content><p>L:lla 53/2023 muutettu 1 momentti tulee voimaan 1.6.2023. Aiempi sanamuoto kuuluu:</p></content>
            </hcontainer>
            <subsection eId="sec_4av20100489__subsec_1v20100489">
              <content><p>Prior first subsection.</p></content>
            </subsection>
            <subsection eId="sec_4av20100489__subsec_2v20230806">
              <content><p>Current second subsection.</p></content>
            </subsection>
          </section>
        </body>"""
    )

    fi_corpus._strip_editorial_note_containers(root)

    text = etree.tostring(root, method="text", encoding="unicode")
    assert "Current first subsection." in text
    assert "Current second subsection." in text
    assert "Aiempi sanamuoto" not in text
    assert "Prior first subsection." not in text


def test_numeric_character_reference_keeps_consolidated_identity(monkeypatch) -> None:
    version_ref = _xml(
        frbrthis_version="202412&#49;9",
        frbrversion_number="202412&#x31;9",
        date_consolidated="2024-12-&#49;9",
    )
    expression_ref = _xml(
        frbrthis_version="not-a-version",
        frbrversion_number="202412&#49;9",
        date_consolidated="2024-12-19",
    )
    parses: list[bytes] = []
    original = consolidated_artifacts.parse_corpus_xml

    def counting(xml_bytes: bytes, **kwargs: object) -> etree._Element:
        parses.append(xml_bytes)
        return original(xml_bytes)

    monkeypatch.setattr(consolidated_artifacts, "parse_corpus_xml", counting)

    identity = extract_consolidated_xml_identity(version_ref)
    expression_identity = extract_consolidated_xml_identity(expression_ref)

    assert parses == []
    assert identity.embedded_version_tag == "20241219"
    assert identity.embedded_frbrthis.endswith("/fin@20241219/!main")
    assert identity.date_consolidated == dt.date(2024, 12, 19)
    assert expression_identity.embedded_version_tag == "20241219"
    assert expression_identity.date_consolidated == dt.date(2024, 12, 19)

    monkeypatch.setattr(
        consolidated_artifacts,
        "_fast_consolidated_xml_identity",
        lambda xml_bytes, preferred_lang=None: None,
    )
    assert extract_consolidated_xml_identity(version_ref) == identity
    assert extract_consolidated_xml_identity(expression_ref) == expression_identity
    assert parses == [version_ref, expression_ref]


def test_unproven_character_reference_does_not_guess_a_consolidated_date() -> None:
    payload = _xml(
        frbrthis_version="20241219",
        frbrversion_number="20241219",
        date_consolidated="2024-12-&#X31;9",
    )

    identity = extract_consolidated_xml_identity(payload)

    assert identity.embedded_version_tag == ""
    assert identity.embedded_frbrthis == ""
    assert identity.date_consolidated is None


_LIVE_FRBR = """
        <FRBRWork>
          <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@20241219/!main"/>
        </FRBRWork>
        <FRBRExpression>
          <FRBRlanguage language="fin"/>
          <FRBRversionNumber value="20241219"/>
        </FRBRExpression>
        <FRBRManifestation>
          <FRBRdate name="dateConsolidated" date="2024-12-19"/>
        </FRBRManifestation>
"""


def _xml_with_markup(markup: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0" xmlns:finlex="urn:finlex">
  <act finlex:origin="statute">
    <meta>
      <identification>
        {markup}
      </identification>
    </meta>
  </act>
</akomaNtoso>
""".encode()


def test_comment_cdata_and_pi_text_are_not_live_consolidated_metadata(monkeypatch) -> None:
    older = (
        '<FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@20100101/!main"/>'
    )
    payloads = [
        _xml_with_markup(f"<!-- {older} -->{_LIVE_FRBR}"),
        _xml_with_markup(f"<note><![CDATA[{older}]]></note>{_LIVE_FRBR}"),
        _xml_with_markup(f"<?old {older} ?>{_LIVE_FRBR}"),
        _xml_with_markup(
            """
            <FRBRWork><FRBRthis value="not-a-version"/></FRBRWork>
            <FRBRExpression>
              <FRBRlanguage language="fin"/>
              <!-- </FRBRExpression><FRBRversionNumber value="19990101"/> -->
              <FRBRversionNumber value="20241219"/>
            </FRBRExpression>
            <FRBRManifestation>
              <FRBRdate name="dateConsolidated" date="2024-12-19"/>
            </FRBRManifestation>
            """
        ),
        _xml_with_markup(
            """
            <FRBRWork>
              <FRBRthis note="a>b" value="/akn/fi/act/statute-consolidated/2014/1429/fin@20241219/!main"/>
            </FRBRWork>
            <FRBRExpression>
              <FRBRlanguage language="fin"/>
              <FRBRversionNumber value="19990101"/>
            </FRBRExpression>
            <FRBRManifestation>
              <FRBRdate name="dateConsolidated" date="2024-12-19"/>
            </FRBRManifestation>
            """
        ),
        _xml_with_markup(
            f"<!-- {older} -->"
            + _LIVE_FRBR.replace("fin@20241219", "fin@202412&#49;9")
            .replace('value="20241219"', 'value="202412&#x31;9"', 1)
            .replace('date="2024-12-19"', 'date="2024-12-&#49;9"')
        ),
    ]
    parses: list[bytes] = []
    original = consolidated_artifacts.parse_corpus_xml

    def counting(xml_bytes: bytes, **kwargs: object) -> etree._Element:
        parses.append(xml_bytes)
        return original(xml_bytes)

    monkeypatch.setattr(consolidated_artifacts, "parse_corpus_xml", counting)
    identities = [extract_consolidated_xml_identity(payload) for payload in payloads]

    assert parses == []
    for identity in identities:
        assert identity.embedded_version_tag == "20241219"
        assert identity.date_consolidated == dt.date(2024, 12, 19)
    assert identities[0].embedded_frbrthis.endswith("/fin@20241219/!main")
    assert identities[3].embedded_frbrthis == ""
    assert "20100101" not in identities[0].embedded_frbrthis

    commented_only = _xml_with_markup(f"<!-- {older} -->")
    doctype = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE akomaNtoso [
  <!ENTITY old '{older}'>
]>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
  <FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@20241219/!main"/>
</akomaNtoso>
""".encode()
    unbound = f"""<!-- {older} -->
<finlex:note><FRBRthis value="/akn/fi/act/statute-consolidated/2014/1429/fin@20241219/!main"/></finlex:note>
""".encode()
    assert extract_consolidated_xml_identity(commented_only) == consolidated_artifacts.ConsolidatedXmlIdentity()
    assert extract_consolidated_xml_identity(doctype).embedded_version_tag == "20241219"
    assert extract_consolidated_xml_identity(unbound) == consolidated_artifacts.ConsolidatedXmlIdentity()

    monkeypatch.setattr(
        consolidated_artifacts,
        "_fast_consolidated_xml_identity",
        lambda xml_bytes, preferred_lang=None: None,
    )
    assert [extract_consolidated_xml_identity(payload) for payload in payloads] == identities
    assert extract_consolidated_xml_identity(doctype).embedded_version_tag == "20241219"


def test_commented_consolidation_date_does_not_pass_an_earlier_cutoff() -> None:
    later = _xml_with_markup(
        '<!-- <FRBRdate name="dateConsolidated" date="2020-06-01"/> -->' + _LIVE_FRBR
    )
    earlier = _xml(
        frbrthis_version="20190101",
        frbrversion_number="20190101",
        date_consolidated="2020-01-01",
    )

    later_identity = extract_consolidated_xml_identity(later)
    assert later_identity.embedded_version_tag == "20241219"
    assert later_identity.date_consolidated == dt.date(2024, 12, 19)

    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [
                "finlex://sd-cons/2014/1429/fin@20241219/main.xml",
                "finlex://sd-cons/2014/1429/fin@20190101/main.xml",
            ]

        def get(self, url: str) -> bytes | None:
            if url.endswith("20241219/main.xml"):
                return later
            return earlier

    artifact = consolidated_store.select_cached_consolidated_artifact(
        DummyArchive(),
        "2014/1429",
        selector=ConsolidatedArtifactSelector.date_consolidated_at_or_before(dt.date(2021, 1, 1)),
    )

    assert artifact is not None
    assert artifact.version_tag == "20190101"
    assert artifact.date_consolidated == dt.date(2020, 1, 1)


def test_extract_consolidated_xml_identity_prefers_frbrthis_version() -> None:
    identity = extract_consolidated_xml_identity(
        _xml(
            frbrthis_version="20190112",
            frbrversion_number="20251497",
            date_consolidated="2024-12-19",
        )
    )

    assert identity.embedded_version_tag == "20190112"
    assert str(identity.date_consolidated) == "2024-12-19"


def test_identity_reader_bounds_markup_search_work_by_input_size(monkeypatch) -> None:
    class SearchCountBytes(bytes):
        markup_search_bytes = 0

        def find(self, sub, start=0, end=None):
            limit = len(self) if end is None else end
            result = super().find(sub, start, limit)
            if sub in (b"&", b"<"):
                self.markup_search_bytes += (result + 1 if result >= 0 else limit) - start
            return result

    def forbid_parse(*_args, **_kwargs):
        raise AssertionError("a supported XML document must use the scanner")

    monkeypatch.setattr(consolidated_artifacts, "parse_corpus_xml", forbid_parse)
    for body in (
        b"<p>Ordinary text.</p>\n" * 2_000,
        b"<p>" + b"Ordinary &amp; text " * 2_000 + b"</p>",
    ):
        payload = SearchCountBytes(
            _xml(
                frbrthis_version="20190112",
                frbrversion_number="20241219",
                date_consolidated="2024-12-19",
            ).replace(b"  </act>", b"<body>" + body + b"</body>  </act>")
        )
        identity = extract_consolidated_xml_identity(payload)
        assert identity.embedded_version_tag == "20190112"
        assert identity.date_consolidated == dt.date(2024, 12, 19)
        assert 0 < payload.markup_search_bytes <= 2 * len(payload)


def test_extract_consolidated_xml_identity_supports_preferred_swe_language() -> None:
    identity = extract_consolidated_xml_identity(
        _xml_lang(
            lang="swe",
            frbrthis_version="20190112",
            frbrversion_number="20190112",
            date_consolidated="2024-12-19",
        ),
        preferred_lang="swe",
    )

    assert identity.embedded_version_tag == "20190112"
    assert identity.embedded_frbrthis.endswith("/swe@20190112/!main")


def test_canonical_consolidated_locator_uses_embedded_identity() -> None:
    locator = "finlex://sd-cons-old/2014/1429/fin@20251497/main.xml"

    canonical = canonical_consolidated_locator(locator, version_tag="20190112")

    assert canonical == "finlex://sd-cons/2014/1429/fin@20190112/main.xml"


def test_consolidated_family_key_tracks_source_family_before_normalization() -> None:
    locator = "finlex://sd-cons/2014/1429/fin@20251497/media/corrigenda/x.gif"

    assert consolidated_family_key(locator) == ("2014/1429", "fin", "20251497")


def test_consolidated_locator_sort_key_prefers_embedded_identity_over_path_suffix() -> None:
    low_embedded_high_path = _xml(
        frbrthis_version="20190011",
        frbrversion_number="20190011",
        date_consolidated="2024-01-01",
    )
    high_embedded_lower_path = _xml(
        frbrthis_version="20240012",
        frbrversion_number="20240012",
        date_consolidated="2024-01-02",
    )

    lower_key = consolidated_locator_sort_key(
        "finlex://sd-cons/2014/1429/fin@20250001/main.xml",
        low_embedded_high_path,
    )
    higher_key = consolidated_locator_sort_key(
        "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
        high_embedded_lower_path,
    )

    assert lower_key < higher_key
    assert lower_key.embedded_version_score == 20190011
    assert higher_key.embedded_version_score == 20240012


def test_best_cached_consolidated_path_index_returns_canonical_locator_from_identity() -> None:
    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/%/fin@%/main.xml"
            return ["finlex://sd-cons/2014/1429/fin@20250001/main.xml"]

        def get(self, url: str) -> bytes | None:
            assert url == "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
            return _xml(
                frbrthis_version="20190112",
                frbrversion_number="20250001",
                date_consolidated="2024-01-02",
            )

    index = consolidated_store.best_cached_consolidated_path_index(DummyArchive())

    assert index == {
        "2014/1429": "finlex://sd-cons/2014/1429/fin@20190112/main.xml",
    }


def test_select_cached_consolidated_artifact_exact_embedded_version_ignores_path_suffix() -> None:
    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml",
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
            ]

        def get(self, url: str) -> bytes | None:
            payloads = {
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml": _xml(
                    frbrthis_version="20190011",
                    frbrversion_number="20250001",
                    date_consolidated="2024-01-01",
                ),
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml": _xml(
                    frbrthis_version="20240012",
                    frbrversion_number="20240012",
                    date_consolidated="2024-01-02",
                ),
            }
            return payloads[url]

    artifact = consolidated_store.select_cached_consolidated_artifact(
        DummyArchive(),
        "2014/1429",
        selector=ConsolidatedArtifactSelector.exact_embedded_version("20190011"),
    )

    assert artifact is not None
    assert artifact.version_tag == "20190011"
    assert artifact.canonical_locator == "finlex://sd-cons/2014/1429/fin@20190011/main.xml"


def test_select_cached_consolidated_artifact_latest_cached_editorial_uses_embedded_identity() -> None:
    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml",
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
            ]

        def get(self, url: str) -> bytes | None:
            payloads = {
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml": _xml(
                    frbrthis_version="20190011",
                    frbrversion_number="20250001",
                    date_consolidated="2024-01-01",
                ),
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml": _xml(
                    frbrthis_version="20240012",
                    frbrversion_number="20240012",
                    date_consolidated="2024-01-02",
                ),
            }
            return payloads[url]

    artifact = consolidated_store.select_cached_consolidated_artifact(
        DummyArchive(),
        "2014/1429",
        selector=ConsolidatedArtifactSelector.latest_cached_editorial(),
    )

    assert artifact is not None
    assert artifact.version_tag == "20240012"
    assert artifact.canonical_locator == "finlex://sd-cons/2014/1429/fin@20240012/main.xml"


def test_select_cached_consolidated_artifact_reuses_metadata_without_retaining_xml(monkeypatch) -> None:
    locators = [
        "finlex://sd-cons/2014/1429/fin@20250001/main.xml",
        "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
    ]
    payloads = {
        locators[0]: _xml(
            frbrthis_version="20190011",
            frbrversion_number="20250001",
            date_consolidated="2024-01-01",
        ),
        locators[1]: _xml(
            frbrthis_version="20240012",
            frbrversion_number="20240012",
            date_consolidated="2024-01-02",
        ),
    }

    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return locators

        def get(self, url: str) -> bytes | None:
            return payloads[url]

    consolidated_store._clear_artifact_record_cache_for_tests()
    parse_count = 0
    original_artifact_record = consolidated_store.artifact_record

    def counted_artifact_record(locator: str, xml: bytes):
        nonlocal parse_count
        parse_count += 1
        return original_artifact_record(locator, xml)

    monkeypatch.setattr(consolidated_store, "artifact_record", counted_artifact_record)

    first = consolidated_store.select_cached_consolidated_artifact(DummyArchive(), "2014/1429")
    second = consolidated_store.select_cached_consolidated_artifact(DummyArchive(), "2014/1429")

    assert first is not None
    assert second is not None
    assert first.version_tag == second.version_tag == "20240012"
    assert parse_count == 2

    payloads[locators[1]] = _xml(
        frbrthis_version="20240013",
        frbrversion_number="20240013",
        date_consolidated="2024-01-03",
    )

    third = consolidated_store.select_cached_consolidated_artifact(DummyArchive(), "2014/1429")

    assert third is not None
    assert third.version_tag == "20240013"
    assert third.xml == payloads[locators[1]]
    assert parse_count == 3
    consolidated_store._clear_artifact_record_cache_for_tests()


def test_unchanged_consolidated_reread_returns_the_same_document() -> None:
    locator = "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    payload = _xml(
        frbrthis_version="20240012",
        frbrversion_number="20240012",
        date_consolidated="2024-01-02",
    )

    class StableArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [locator]

        def get(self, url: str) -> bytes | None:
            assert url == locator
            return payload

    artifact = consolidated_store.select_cached_consolidated_artifact(
        StableArchive(),
        "2014/1429",
    )

    assert artifact is not None
    assert artifact.xml == payload
    assert artifact.version_tag == "20240012"
    assert artifact.date_consolidated == dt.date(2024, 1, 2)


def test_changed_consolidated_reread_reselects_the_new_bytes() -> None:
    locator = "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    listed = _xml(
        frbrthis_version="20240012",
        frbrversion_number="20240012",
        date_consolidated="2024-01-02",
    )
    mutated = _xml(
        frbrthis_version="20240013",
        frbrversion_number="20240013",
        date_consolidated="2024-01-03",
    )

    class MutateOnceArchive:
        def __init__(self) -> None:
            self.calls = 0

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [locator]

        def get(self, url: str) -> bytes | None:
            assert url == locator
            self.calls += 1
            if self.calls == 1:
                return listed
            return mutated

    artifact = consolidated_store.select_cached_consolidated_artifact(
        MutateOnceArchive(),
        "2014/1429",
    )

    assert artifact is not None
    assert artifact.xml == mutated
    identity = extract_consolidated_xml_identity(artifact.xml)
    assert artifact.version_tag == identity.embedded_version_tag == "20240013"
    assert artifact.date_consolidated == identity.date_consolidated == dt.date(2024, 1, 3)


def test_missing_consolidated_reread_reselects_a_remaining_document() -> None:
    high = "finlex://sd-cons/2014/1429/fin@20250001/main.xml"
    low = "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    high_xml = _xml(
        frbrthis_version="20250001",
        frbrversion_number="20250001",
        date_consolidated="2025-01-01",
    )
    low_xml = _xml(
        frbrthis_version="20240012",
        frbrversion_number="20240012",
        date_consolidated="2024-01-02",
    )

    class DisappearingHighArchive:
        def __init__(self) -> None:
            self.high_seen = False

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [high, low]

        def get(self, url: str) -> bytes | None:
            if url == high:
                if self.high_seen:
                    return None
                self.high_seen = True
                return high_xml
            assert url == low
            return low_xml

    artifact = consolidated_store.select_cached_consolidated_artifact(
        DisappearingHighArchive(),
        "2014/1429",
    )

    assert artifact is not None
    assert artifact.xml == low_xml
    assert artifact.version_tag == "20240012"
    assert artifact.locator == low


def test_flapping_consolidated_reread_is_unavailable() -> None:
    locator = "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    listed = _xml(
        frbrthis_version="20240012",
        frbrversion_number="20240012",
        date_consolidated="2024-01-02",
    )
    mutated = _xml(
        frbrthis_version="20240013",
        frbrversion_number="20240013",
        date_consolidated="2024-01-03",
    )

    class FlappingArchive:
        def __init__(self) -> None:
            self.calls = 0

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [locator]

        def get(self, url: str) -> bytes | None:
            assert url == locator
            self.calls += 1
            if self.calls % 2 == 1:
                return listed
            return mutated

    artifact, provenance = consolidated_store.select_cached_consolidated_artifact_with_info(
        FlappingArchive(),
        "2014/1429",
    )

    assert artifact is None
    assert provenance.chosen_version_tag == ""


def test_transparent_store_read_oracle_reuses_selected_pit_within_store() -> None:
    locators = [
        "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
    ]
    payloads = {
        locators[0]: _xml(
            frbrthis_version="20240012",
            frbrversion_number="20240012",
            date_consolidated="2024-01-02",
        ),
    }

    class DummyArchive:
        def __init__(self) -> None:
            self.locator_calls = 0

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            self.locator_calls += 1
            return locators

        def get(self, url: str) -> bytes | None:
            return payloads[url]

        def has(self, url: str, **_kwargs: object) -> bool:
            return url in payloads

    archive = DummyArchive()
    store = TransparentCorpusStore(archive, cache_only=True)

    first = store.read_oracle("2014/1429")
    second = store.read_oracle("2014/1429")

    assert first == second == payloads[locators[0]]
    assert archive.locator_calls == 1
    cached_value = next(iter(store._selected_pit_cache.values()))
    assert cached_value is not None
    locator, version_tag, commitment = cached_value
    assert locator == locators[0]
    assert version_tag == "20240012"
    assert commitment == consolidated_store._xml_content_commitment(payloads[locators[0]])
    assert isinstance(locator, str)
    assert commitment != payloads[locators[0]], "selection cache must not retain XML bytes"


def _bound_version(xml: bytes) -> str:
    return extract_consolidated_xml_identity(xml).embedded_version_tag


def test_warm_reread_keeps_the_selected_byte_commitment(tmp_path: Path) -> None:
    """A file-backed warm reread must not pair a cached version with later bytes.

    The cold consolidated reread already retries or refuses a payload that
    differs from the listing commitment. The warm cache has to keep that
    commitment. Replacing the member after the archive fingerprint is read,
    and before the warm read returns, must not claim version 20190112 for a
    20260001 payload. A change that lands before the call moves the archive
    fingerprint and is selected as the new document. The same flapping
    interval the cold path refuses is still refused with the cache warm and
    with the cache cleared.
    """
    from farchive import Farchive

    from lawvm.core.expression_account import LanguageTag, LegalExpressionRef
    from lawvm.finland.corpus import _archive_fingerprint_token
    from lawvm.finland.language import FinlandExpressionLanguage, finland_sid_to_work_ref

    sid = "2014/1429"
    locator = "finlex://sd-cons/2014/1429/fin@20190112/main.xml"
    old = _xml(
        frbrthis_version="20190112",
        frbrversion_number="20190112",
        date_consolidated="2019-01-12",
    )
    new = _xml(
        frbrthis_version="20260001",
        frbrversion_number="20260001",
        date_consolidated="2026-01-01",
    )
    path = tmp_path / "finlex.farchive"
    inner = Farchive(path, readonly=False)
    selector = ConsolidatedArtifactSelector.latest_cached_editorial()

    class FileBacked:
        def __init__(self) -> None:
            self.path = path
            self.swap_before_return = False

        def locators(self, pattern: str = "%") -> list[str]:
            return inner.locators(pattern)

        def get(self, url: str) -> bytes | None:
            if self.swap_before_return:
                self.swap_before_return = False
                inner.store(url, new, storage_class="xml")
                inner._conn.execute("PRAGMA wal_checkpoint(FULL)")
            return inner.get(url)

        def has(self, url: str, **_kwargs: object) -> bool:
            return inner.has(url)

        def close(self) -> None:
            inner.close()

    archive = FileBacked()
    store = TransparentCorpusStore(archive, cache_only=True)
    try:
        inner.store(locator, old, storage_class="xml")
        inner._conn.execute("PRAGMA wal_checkpoint(FULL)")
        seeded = store._cached_selected_pit("2014", "1429", selector)
        assert seeded is not None
        assert seeded[1] == _bound_version(seeded[0]) == "20190112"

        inner.store(locator, new, storage_class="xml")
        inner._conn.execute("PRAGMA wal_checkpoint(FULL)")
        before = store._cached_selected_pit("2014", "1429", selector)
        assert before is not None
        assert before[1] == _bound_version(before[0]) == "20260001"
        assert store.select_oracle(sid, selector) == before[0]
        fingerprint_after_prior_change = _archive_fingerprint_token(store)

        inner.store(locator, old, storage_class="xml")
        inner._conn.execute("PRAGMA wal_checkpoint(FULL)")
        store._selected_pit_cache.clear()
        restored = store._cached_selected_pit("2014", "1429", selector)
        assert restored is not None
        assert restored[1] == "20190112"
        fingerprint_before_warm = _archive_fingerprint_token(store)
        assert fingerprint_before_warm != fingerprint_after_prior_change

        archive.swap_before_return = True
        torn = store._cached_selected_pit("2014", "1429", selector)
        assert torn is not None
        assert torn[1] == _bound_version(torn[0]) == "20260001"
        assert torn[1] != "20190112"
        public = store.select_oracle(sid, selector)
        assert public == torn[0]
        assert public is not None
        assert _bound_version(public) == torn[1]
        expression = LegalExpressionRef(
            work=finland_sid_to_work_ref(sid),
            language=LanguageTag(value=FinlandExpressionLanguage.FI.value),
        )
        expressed, expressed_version = store.read_oracle_expression_with_info(
            expression,
            selector,
        )
        assert expressed == torn[0]
        assert expressed_version == torn[1]
        assert _archive_fingerprint_token(store) != fingerprint_before_warm
        followed = store._cached_selected_pit("2014", "1429", selector)
        assert followed is not None
        assert followed[1] == _bound_version(followed[0]) == "20260001"
    finally:
        archive.close()


def test_warm_reread_refuses_the_flapping_interval_the_cold_path_refuses() -> None:
    """Clearing the cache is not what makes a torn reread unavailable."""
    locator = "finlex://sd-cons/2014/1429/fin@20190112/main.xml"
    old = _xml(
        frbrthis_version="20190112",
        frbrversion_number="20190112",
        date_consolidated="2019-01-12",
    )
    new = _xml(
        frbrthis_version="20260001",
        frbrversion_number="20260001",
        date_consolidated="2026-01-01",
    )
    selector = ConsolidatedArtifactSelector.latest_cached_editorial()

    class Flapping:
        def __init__(self) -> None:
            self.calls = 0
            self.on = False

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [locator]

        def get(self, url: str) -> bytes:
            assert url == locator
            self.calls += 1
            if not self.on:
                return old
            return new if self.calls % 2 == 1 else old

    archive = Flapping()
    store = TransparentCorpusStore(archive, cache_only=True)
    seeded = store._cached_selected_pit("2014", "1429", selector)
    assert seeded is not None
    assert seeded[1] == "20190112"
    assert archive.calls == 2

    archive.on = True
    warm = store.select_oracle("2014/1429", selector)
    assert warm is None
    assert store._cached_selected_pit("2014", "1429", selector) is None

    store._selected_pit_cache.clear()
    calls_before_cold = archive.calls
    cold = consolidated_store.select_cached_consolidated_artifact(
        archive,
        "2014/1429",
        selector=selector,
    )
    assert cold is None
    assert archive.calls > calls_before_cold


def test_default_single_statute_locator_uses_per_statute_archive_selection() -> None:
    locators = [
        "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
    ]
    payloads = {
        locators[0]: _xml(
            frbrthis_version="20240012",
            frbrversion_number="20240012",
            date_consolidated="2024-01-02",
        ),
    }

    class DummyArchive:
        def __init__(self) -> None:
            self.locator_calls = 0

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            self.locator_calls += 1
            return locators

        def get(self, url: str) -> bytes | None:
            return payloads[url]

    class DummyCorpus:
        def __init__(self) -> None:
            self._archive = DummyArchive()
            self.index_calls = 0

        def oracle_path_index(self, **kwargs: object) -> dict[str, str]:
            self.index_calls += 1
            raise AssertionError("single-statute archive selection must not build the global index")

    fi_corpus._clear_selected_consolidated_locator_cache_for_tests()
    corpus = DummyCorpus()
    corpus_typed = cast(CorpusStore, corpus)

    first = fi_corpus.get_oracle_path("2014/1429", corpus=corpus_typed)
    second = fi_corpus.get_oracle_path("2014/1429", corpus=corpus_typed)

    assert first == second == "finlex://sd-cons/2014/1429/fin@20240012/main.xml"
    assert corpus.index_calls == 0
    assert corpus._archive.locator_calls == 1

    fi_corpus._clear_selected_consolidated_locator_cache_for_tests()
    third = fi_corpus.get_oracle_path("2014/1429", corpus=corpus_typed)

    assert third == first
    assert corpus.index_calls == 0
    assert corpus._archive.locator_calls == 2


def test_selected_consolidated_provenance_still_uses_archive_selection() -> None:
    locators = [
        "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
    ]
    payloads = {
        locators[0]: _xml(
            frbrthis_version="20240012",
            frbrversion_number="20240012",
            date_consolidated="2024-01-02",
        ),
    }

    class DummyArchive:
        locator_calls = 0

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            self.locator_calls += 1
            return locators

        def get(self, url: str) -> bytes | None:
            return payloads[url]

    class DummyCorpus:
        def __init__(self) -> None:
            self._archive = DummyArchive()

        def oracle_path_index(self, **kwargs: object) -> dict[str, str]:
            raise AssertionError("provenance-bearing selection must inspect artifacts")

    fi_corpus._clear_selected_consolidated_locator_cache_for_tests()
    corpus = DummyCorpus()
    corpus_typed = cast(CorpusStore, corpus)

    first = fi_corpus.get_oracle_selection_provenance("2014/1429", corpus=corpus_typed)
    second = fi_corpus.get_oracle_selection_provenance("2014/1429", corpus=corpus_typed)

    assert first == second
    assert first is not None
    assert first.chosen_version_tag == "20240012"
    assert corpus._archive.locator_calls == 1


def test_consolidated_oracle_context_cache_reuses_selected_locator_xml() -> None:
    locators = [
        "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
    ]
    payloads = {
        locators[0]: _xml(
            frbrthis_version="20240012",
            frbrversion_number="20240012",
            date_consolidated="2024-01-02",
        ),
    }

    class DummyArchive:
        def __init__(self) -> None:
            self.locator_calls = 0
            self.get_calls = 0

        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            self.locator_calls += 1
            return locators

        def get(self, url: str) -> bytes | None:
            self.get_calls += 1
            return payloads[url]

    class DummyCorpus:
        def __init__(self) -> None:
            self._archive = DummyArchive()
            self.read_locator_calls = 0

        def oracle_path_index(self, **kwargs: object) -> dict[str, str]:
            raise AssertionError("single-statute context selection must not build the global index")

        def read_locator(self, locator: str) -> bytes | None:
            self.read_locator_calls += 1
            return payloads[locator]

    fi_corpus._clear_selected_consolidated_locator_cache_for_tests()
    corpus = DummyCorpus()
    corpus_typed = cast(CorpusStore, corpus)

    first = fi_corpus.get_consolidated_meta("2014/1429", corpus=corpus_typed)
    second = fi_corpus.get_consolidated_meta("2014/1429", corpus=corpus_typed)

    assert first == second == (dt.date(2024, 1, 2), "2024/12")
    assert corpus._archive.locator_calls == 1
    assert corpus._archive.get_calls == 2
    assert corpus.read_locator_calls == 0

    fi_corpus._clear_selected_consolidated_locator_cache_for_tests()
    third = fi_corpus.get_consolidated_meta("2014/1429", corpus=corpus_typed)

    assert third == first
    assert corpus._archive.locator_calls == 2
    assert corpus._archive.get_calls == 4
    assert corpus.read_locator_calls == 0


def test_select_cached_consolidated_artifact_date_cutoff_selects_latest_on_or_before() -> None:
    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml",
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
                "finlex://sd-cons/2014/1429/fin@20230001/main.xml",
            ]

        def get(self, url: str) -> bytes | None:
            payloads = {
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml": _xml(
                    frbrthis_version="20250001",
                    frbrversion_number="20250001",
                    date_consolidated="2024-02-01",
                ),
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml": _xml(
                    frbrthis_version="20240012",
                    frbrversion_number="20240012",
                    date_consolidated="2024-01-15",
                ),
                "finlex://sd-cons/2014/1429/fin@20230001/main.xml": _xml(
                    frbrthis_version="20230001",
                    frbrversion_number="20230001",
                    date_consolidated="2023-12-31",
                ),
            }
            return payloads[url]

    artifact = consolidated_store.select_cached_consolidated_artifact(
        DummyArchive(),
        "2014/1429",
        selector=ConsolidatedArtifactSelector.date_consolidated_at_or_before(
            dt.date(2024, 1, 31)
        ),
    )

    assert artifact is not None
    assert artifact.version_tag == "20240012"
    assert artifact.date_consolidated == dt.date(2024, 1, 15)


def test_select_cached_consolidated_artifact_bench_comparable_prefers_self_commensurable() -> None:
    """Option Z with 180-day tolerance: bench_comparable rejects artifacts
    whose embedded amendment's effective date is >180 days past the
    date_consolidated stamp, and falls back to an older self-comparable
    variant.

    Fixture:
    - ``20990001`` has effective 2099-02-01 and date_consolidated 2098-01-15.
      Gap = ~383 days → **rejected** by the 180-day tolerance refinement
      added in T5-fix (a3870eea).
    - ``20240012`` has effective 2024-01-01 and date_consolidated 2024-01-15.
      Already-in-force (negative gap) → accepted.

    The older variant is selected because the newer one is outside the
    Finlex drafting lead-time window and is treated as a real metadata
    inconsistency rather than a collapsed-dates pathology.

    Provenance: T5 introduced Option Z. T5-fix
    restored the 180-day tolerance matching the
    long-standing ``corpus.py:404`` convention.
    """
    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [
                "finlex://sd-cons/2014/1429/fin@20990001/main.xml",
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
            ]

        def get(self, url: str) -> bytes | None:
            payloads = {
                "finlex://sd-cons/2014/1429/fin@20990001/main.xml": _xml(
                    frbrthis_version="20990001",
                    frbrversion_number="20990001",
                    date_consolidated="2098-01-15",
                ),
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml": _xml(
                    frbrthis_version="20240012",
                    frbrversion_number="20240012",
                    date_consolidated="2024-01-15",
                ),
                "finlex://sd/2099/1/fin/main.xml": _source_xml(effective_date="2099-02-01"),
                "finlex://sd/2024/12/fin/main.xml": _source_xml(effective_date="2024-01-01"),
            }
            return payloads.get(url)

    artifact = consolidated_store.select_cached_consolidated_artifact(
        DummyArchive(),
        "2014/1429",
        selector=ConsolidatedArtifactSelector.bench_comparable(),
    )

    # 180-day tolerance: 20990001 rejected (gap ~383 days); 20240012 wins.
    assert artifact is not None
    assert artifact.version_tag == "20240012"
    assert artifact.canonical_locator == "finlex://sd-cons/2014/1429/fin@20240012/main.xml"


def test_select_cached_consolidated_artifact_bench_comparable_keeps_commenced_early_artifact() -> None:
    class DummyArchive:
        def locators(self, pattern: str = "%") -> list[str]:
            assert pattern == "finlex://sd-cons/2014/1429/fin@%/main.xml"
            return [
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml",
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml",
            ]

        def get(self, url: str) -> bytes | None:
            payloads = {
                "finlex://sd-cons/2014/1429/fin@20250001/main.xml": _xml(
                    frbrthis_version="20250001",
                    frbrversion_number="20250001",
                    date_consolidated="2024-01-15",
                ),
                "finlex://sd-cons/2014/1429/fin@20240012/main.xml": _xml(
                    frbrthis_version="20240012",
                    frbrversion_number="20240012",
                    date_consolidated="2024-01-15",
                ),
                "finlex://sd/2025/1/fin/main.xml": _source_xml(effective_date="2025-02-01"),
                "finlex://sd/2024/12/fin/main.xml": _source_xml(effective_date="2024-01-01"),
            }
            return payloads.get(url)

    artifact = consolidated_store.select_cached_consolidated_artifact(
        DummyArchive(),
        "2014/1429",
        selector=ConsolidatedArtifactSelector.bench_comparable(),
    )

    assert artifact is not None
    assert artifact.version_tag == "20250001"
