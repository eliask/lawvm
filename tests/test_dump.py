from argparse import Namespace
from types import SimpleNamespace
import sys
import types
from typing import Any, cast

import pytest

from lawvm.tools import dump
from lawvm.tools import source_dump

def _install_fake_farchive(
    monkeypatch: pytest.MonkeyPatch,
    archive_type: type[object],
) -> None:
    fake_farchive = types.ModuleType("farchive")
    cast(Any, fake_farchive).Farchive = archive_type
    monkeypatch.setitem(sys.modules, "farchive", fake_farchive)


def test_dump_apply_replays_quietly(monkeypatch, capsys) -> None:
    called: dict[str, object] = {}

    def fake_replay_xml(statute_id: str, *, stop_before: str = "", quiet: bool = False):
        called["statute_id"] = statute_id
        called["stop_before"] = stop_before
        called["quiet"] = quiet
        from lawvm.core.ir import IRNode
        from lawvm.core.semantic_types import IRNodeKind
        return SimpleNamespace(
            serialize_text=lambda: "quiet dump text",
            ir=IRNode(kind=IRNodeKind.BODY, text="", children=()),
            title="quiet dump title",
            ctx=SimpleNamespace(attachment_supplements=()),
        )

    monkeypatch.setattr("lawvm.tools.dump.replay_xml", fake_replay_xml)

    dump.main(
        Namespace(
            statute_id="1991/1",
            after="apply",
            source=None,
            address=None,
            before="1992/1",
        )
    )

    assert called == {"statute_id": "1991/1", "stop_before": "1992/1", "quiet": True}
    out = capsys.readouterr().out
    # The dump apply path no longer serializes via ``master.serialize_text()``
    # (corrigenda-session rewired it through ``format_statute_with_attachments``).
    # Verify the rewritten body renders the statute header — that's enough to
    # prove the dump ran through the apply stage without re-parsing source XML.
    assert "Statute: 1991/1" in out
    assert "APPLY" in out


def test_dump_fi_extract_and_normalize_use_replay_state_context(capsys) -> None:
    """Regression: context-aware dump repairs need ReplayState lookup helpers."""
    for stage in ("extract", "normalize"):
        dump.main(
            Namespace(
                statute_id="2017/646",
                after=stage,
                source="2021/1282",
                address="section:2",
                before="",
                jurisdiction="fi",
                db=None,
                json=False,
                hashes=False,
                as_of=None,
            )
        )
        out = capsys.readouterr().out
        assert f"Stage    : {stage.upper()}" in out
        assert "REPLACE 2 § 1 mom 13 kohta" in out


def test_dump_parse_routes_uk_statute_id_to_farchive(monkeypatch, tmp_path, capsys) -> None:
    xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'>
  <Primary>
    <Body>
      <P1 id='section-10'>
        <Pnumber>10</Pnumber>
        <P1para><Text>UK section ten text.</Text></P1para>
      </P1>
    </Body>
  </Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")
    seen: dict[str, Any] = {}

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            seen["path"] = path

        def get(self, locator: str) -> bytes | None:
            seen["locator"] = locator
            return xml

        def close(self) -> None:
            seen["closed"] = True

    _install_fake_farchive(monkeypatch, DummyArchive)

    dump.main(
        Namespace(
            statute_id="ukpga/2002/30",
            after="parse",
            source=None,
            address="section:10",
            before="",
            jurisdiction="fi",
            db=str(db_path),
        )
    )

    out = capsys.readouterr().out
    assert seen["path"] == db_path
    assert seen["locator"] == "https://www.legislation.gov.uk/ukpga/2002/30/enacted/data.xml"
    assert seen["closed"] is True
    assert "Stage    : PARSE (UK enacted source XML from farchive, no replay)" in out
    assert "Kind     : P1" in out
    assert "Label    : 10" in out
    assert "UK section ten text." in out


def test_dump_default_routes_uk_statute_id_to_farchive(monkeypatch, tmp_path, capsys) -> None:
    xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'>
  <Primary>
    <Body>
      <P1 id='section-10'>
        <Pnumber>10</Pnumber>
        <P1para><Text>Default UK dump reads archive source.</Text></P1para>
      </P1>
    </Body>
  </Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")
    seen: dict[str, Any] = {}

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            seen["path"] = path

        def get(self, locator: str) -> bytes | None:
            seen["locator"] = locator
            return xml

        def close(self) -> None:
            seen["closed"] = True

    _install_fake_farchive(monkeypatch, DummyArchive)

    dump.main(
        Namespace(
            statute_id="ukpga/2002/30",
            after=None,
            source=None,
            address="section:10",
            before="",
            jurisdiction="fi",
            db=str(db_path),
        )
    )

    out = capsys.readouterr().out
    assert seen["path"] == db_path
    assert seen["locator"] == "https://www.legislation.gov.uk/ukpga/2002/30/enacted/data.xml"
    assert seen["closed"] is True
    assert "Stage    : PARSE (UK enacted source XML from farchive, no replay)" in out
    assert "Default UK dump reads archive source." in out


def test_source_dump_parse_routes_j_uk_to_farchive(monkeypatch, tmp_path) -> None:
    xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'>
  <Primary><Body><P1><Pnumber>II</Pnumber><P1para><Text>Native source.</Text></P1para></P1></Body></Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            self.path = path

        def get(self, locator: str) -> bytes | None:
            return xml if locator.endswith("/ukpga/2002/30/enacted/data.xml") else None

        def close(self) -> None:
            return None

    _install_fake_farchive(monkeypatch, DummyArchive)

    bundle = source_dump.build_uk_source_dump(
        "ukpga/2002/30",
        "section:2",
        db_path=db_path,
    )

    assert bundle["jurisdiction"] == "uk"
    assert bundle["selected_kind"] == "P1"
    assert bundle["selected_label"] == "II"
    assert "Native source." in bundle["xml"]


def test_source_dump_uk_parse_uses_shared_roman_label_range(monkeypatch, tmp_path) -> None:
    xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'>
  <Primary><Body><P1><Pnumber>LX</Pnumber><P1para><Text>Roman sixty.</Text></P1para></P1></Body></Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            self.path = path

        def get(self, locator: str) -> bytes | None:
            return xml if locator.endswith("/ukpga/2002/30/enacted/data.xml") else None

        def close(self) -> None:
            return None

    _install_fake_farchive(monkeypatch, DummyArchive)

    bundle = source_dump.build_uk_source_dump(
        "ukpga/2002/30",
        "section:60",
        db_path=db_path,
    )

    assert bundle["selected_kind"] == "P1"
    assert bundle["selected_label"] == "LX"
    assert "Roman sixty." in bundle["xml"]


def test_source_dump_uk_parse_finds_metadata_matched_archived_leaf_without_direct_locator(
    monkeypatch,
    tmp_path,
) -> None:
    leaf_locator = "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/30/enacted/data.xml"
    leaf_xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'
    xmlns:ukm='http://www.legislation.gov.uk/namespaces/metadata'>
  <ukm:Year Value='2002'/>
  <ukm:Number Value='30'/>
  <Primary><Body><P1><Pnumber>1</Pnumber><P1para><Text>Leaf-only source.</Text></P1para></P1></Body></Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            self.path = path

        def get(self, locator: str) -> bytes | None:
            return leaf_xml if locator == leaf_locator else None

        def locators(self, pattern: str) -> list[str]:
            assert pattern == "%/enacted/data.xml"
            return [leaf_locator]

        def close(self) -> None:
            return None

    _install_fake_farchive(monkeypatch, DummyArchive)

    bundle = source_dump.build_uk_source_dump("ukpga/2002/30", db_path=db_path)

    assert bundle["source_url"] == leaf_locator
    assert bundle["source_resolution"] == "resolved_archived_enacted_candidate"
    assert "Leaf-only source." in bundle["xml"]


def test_source_dump_uk_parse_scans_archive_when_multiple_choice_has_no_links(
    monkeypatch,
    tmp_path,
) -> None:
    requested_locator = "https://www.legislation.gov.uk/ukpga/1955/18/enacted/data.xml"
    leaf_locator = "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml"
    leaf_xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'
    xmlns:ukm='http://www.legislation.gov.uk/namespaces/metadata'>
  <ukm:Year Value='1955'/>
  <ukm:Number Value='18'/>
  <Primary><Body><P1><Pnumber>1</Pnumber><P1para><Text>Bare 300 resolved by metadata.</Text></P1para></P1></Body></Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            self.path = path

        def get(self, locator: str) -> bytes | None:
            return {
                requested_locator: b"HTTP 300 Multiple Choices",
                leaf_locator: leaf_xml,
            }.get(locator)

        def locators(self, pattern: str) -> list[str]:
            assert pattern == "%/enacted/data.xml"
            return [requested_locator, leaf_locator]

        def close(self) -> None:
            return None

    _install_fake_farchive(monkeypatch, DummyArchive)

    bundle = source_dump.build_uk_source_dump("ukpga/1955/18", db_path=db_path)

    assert bundle["source_url"] == leaf_locator
    assert bundle["requested_source_url"] == requested_locator
    assert bundle["source_resolution"] == "resolved_archived_enacted_candidate"
    assert "Bare 300 resolved by metadata." in bundle["xml"]


def test_dump_uk_parse_resolves_archived_multiple_choice_leaf_source(
    monkeypatch,
    tmp_path,
    capsys,
) -> None:
    requested_locator = "https://www.legislation.gov.uk/ukpga/2002/30/enacted/data.xml"
    leaf_locator = "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml"
    multiple_choices = b"""Multiple Choices
The link that you've followed could mean either of the following:
<a href="/ukpga/Eliz2/3-4/18">Candidate leaf</a>
"""
    leaf_xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'
    xmlns:ukm='http://www.legislation.gov.uk/namespaces/metadata'>
  <ukm:Year Value='2002'/>
  <ukm:Number Value='30'/>
  <Primary>
    <Body>
      <P1><Pnumber>10</Pnumber><P1para><Text>Resolved leaf source.</Text></P1para></P1>
    </Body>
  </Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")
    seen: dict[str, Any] = {"get": []}

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            seen["path"] = path

        def get(self, locator: str) -> bytes | None:
            seen["get"].append(locator)
            return {
                requested_locator: multiple_choices,
                leaf_locator: leaf_xml,
            }.get(locator)

        def close(self) -> None:
            seen["closed"] = True

    _install_fake_farchive(monkeypatch, DummyArchive)

    dump.main(
        Namespace(
            statute_id="ukpga/2002/30",
            after="parse",
            source=None,
            address="section:10",
            before="",
            jurisdiction="fi",
            db=str(db_path),
        )
    )

    out = capsys.readouterr().out
    assert seen["path"] == db_path
    assert seen["get"] == [requested_locator, leaf_locator]
    assert seen["closed"] is True
    assert f"Source   : {leaf_locator}" in out
    assert "Resolve  : resolved_archived_enacted_candidate" in out
    assert f"Requested: {requested_locator}" in out
    assert "Resolved leaf source." in out


def test_source_dump_uk_parse_rejects_ambiguous_archived_leaf_sources(
    monkeypatch,
    tmp_path,
) -> None:
    requested_locator = "https://www.legislation.gov.uk/ukpga/2002/30/enacted/data.xml"
    leaf_a = "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml"
    leaf_b = "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/19/enacted/data.xml"
    multiple_choices = b"""Multiple Choices
The link that you've followed could mean either of the following:
<a href="/ukpga/Eliz2/3-4/18">Candidate A</a>
<a href="/ukpga/Eliz2/4-5/19">Candidate B</a>
"""
    leaf_xml = b"""<Legislation xmlns:ukm='http://www.legislation.gov.uk/namespaces/metadata'>
  <ukm:Year Value='2002'/>
  <ukm:Number Value='30'/>
  <Primary><Body><P1><Pnumber>1</Pnumber><P1para><Text>Candidate.</Text></P1para></P1></Body></Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            self.path = path

        def get(self, locator: str) -> bytes | None:
            return {
                requested_locator: multiple_choices,
                leaf_a: leaf_xml,
                leaf_b: leaf_xml,
            }.get(locator)

        def close(self) -> None:
            return None

    _install_fake_farchive(monkeypatch, DummyArchive)

    with pytest.raises(SystemExit) as exc_info:
        source_dump.build_uk_source_dump("ukpga/2002/30", db_path=db_path)

    message = str(exc_info.value)
    assert "ambiguous UK enacted XML candidates" in message
    assert leaf_a in message
    assert leaf_b in message


def test_source_dump_uk_parse_rejects_ambiguous_bare_multiple_choice_archive_row(
    monkeypatch,
    tmp_path,
) -> None:
    requested_locator = "https://www.legislation.gov.uk/ukpga/1955/18/enacted/data.xml"
    leaf_a = "https://www.legislation.gov.uk/ukpga/Eliz2/3-4/18/enacted/data.xml"
    leaf_b = "https://www.legislation.gov.uk/ukpga/Eliz2/4-5/18/enacted/data.xml"
    leaf_xml = b"""<Legislation xmlns:ukm='http://www.legislation.gov.uk/namespaces/metadata'>
  <ukm:Year Value='1955'/>
  <ukm:Number Value='18'/>
  <Primary><Body><P1><Pnumber>1</Pnumber><P1para><Text>Candidate.</Text></P1para></P1></Body></Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            self.path = path

        def get(self, locator: str) -> bytes | None:
            return {
                requested_locator: b"HTTP 300 Multiple Choices",
                leaf_a: leaf_xml,
                leaf_b: leaf_xml,
            }.get(locator)

        def locators(self, pattern: str) -> list[str]:
            assert pattern == "%/enacted/data.xml"
            return [requested_locator, leaf_a, leaf_b]

        def close(self) -> None:
            return None

    _install_fake_farchive(monkeypatch, DummyArchive)

    with pytest.raises(SystemExit) as exc_info:
        source_dump.build_uk_source_dump("ukpga/1955/18", db_path=db_path)

    message = str(exc_info.value)
    assert "ambiguous UK enacted XML candidates in farchive" in message
    assert "refusing to choose by archive/list order" in message
    assert leaf_a in message
    assert leaf_b in message


def test_source_dump_main_routes_j_uk_to_farchive(monkeypatch, tmp_path, capsys) -> None:
    xml = b"""<Legislation xmlns='http://www.legislation.gov.uk/namespaces/legislation'>
  <Primary>
    <Body>
      <P1 id='section-10'>
        <Pnumber>10</Pnumber>
        <P1para><Text>Main source dump reads farchive.</Text></P1para>
      </P1>
    </Body>
  </Primary>
</Legislation>
"""
    db_path = tmp_path / "uk_legislation.farchive"
    db_path.write_bytes(b"")
    seen: dict[str, Any] = {}

    class DummyArchive:
        def __init__(self, path, **_kwargs: Any):
            seen["path"] = path

        def get(self, locator: str) -> bytes | None:
            seen["locator"] = locator
            return xml

        def close(self) -> None:
            seen["closed"] = True

    _install_fake_farchive(monkeypatch, DummyArchive)

    source_dump.main(
        Namespace(
            statute_id="ukpga/2002/30",
            address="section:10",
            json=False,
            jurisdiction="uk",
            db=str(db_path),
        )
    )

    out = capsys.readouterr().out
    assert seen["path"] == db_path
    assert seen["locator"] == "https://www.legislation.gov.uk/ukpga/2002/30/enacted/data.xml"
    assert seen["closed"] is True
    assert "Stage    : PARSE (UK enacted source XML from farchive, no replay)" in out
    assert f"Archive  : {db_path}" in out
    assert "Main source dump reads farchive." in out


def _dump_namespace(address: str | None, after: str) -> Namespace:
    return Namespace(
        statute_id="1991/1",
        after=after,
        source=None,
        address=address,
        before="",
        jurisdiction="fi",
        db=None,
        json=False,
        hashes=False,
        as_of=None,
    )


_PARSE_ADDRESS_XML = b"""<act>
  <body>
    <chapter><num>1 luku</num>
      <section><num>12 \xc2\xa7</num><content><p>alpha-twelve</p></content></section>
      <section><num>120 \xc2\xa7</num><content><p>alpha-onetwenty</p></content></section>
      <section><num>12a \xc2\xa7</num><content><p>alpha-letter</p></content></section>
    </chapter>
    <part><num>1 osa</num>
      <chapter><num>2 luku</num>
        <section><num>12 \xc2\xa7</num><content><p>beta-twelve</p></content></section>
      </chapter>
    </part>
    <part><num>2 osa</num>
      <chapter><num>2 luku</num>
        <section><num>12 \xc2\xa7</num><content><p>gamma-twelve</p></content></section>
      </chapter>
    </part>
  </body>
</act>
"""


class _AddressCorpus:
    def read_source(self, sid: str) -> bytes | None:
        return _PARSE_ADDRESS_XML if sid == "1991/1" else None


def test_dump_parse_address_keeps_the_named_chapter(monkeypatch, capsys) -> None:
    monkeypatch.setattr(dump, "get_corpus", lambda: _AddressCorpus())

    dump.main(_dump_namespace("chapter:2/section:12", "parse"))
    chapter_out = capsys.readouterr().out
    assert "beta-twelve" in chapter_out
    assert "gamma-twelve" in chapter_out
    assert "alpha-twelve" not in chapter_out
    assert "alpha-onetwenty" not in chapter_out
    assert "alpha-letter" not in chapter_out
    assert "[1 luku]" not in chapter_out

    dump.main(_dump_namespace("part:2/chapter:2/section:12", "parse"))
    part_out = capsys.readouterr().out
    assert "gamma-twelve" in part_out
    assert "beta-twelve" not in part_out
    assert "alpha-twelve" not in part_out

    dump.main(_dump_namespace("section:12", "parse"))
    bare_out = capsys.readouterr().out
    assert "alpha-twelve" in bare_out
    assert "beta-twelve" in bare_out
    assert "gamma-twelve" in bare_out
    assert "alpha-onetwenty" not in bare_out
    assert "alpha-letter" not in bare_out


def test_dump_apply_address_keeps_the_named_chapter(monkeypatch, capsys) -> None:
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    def section(label: str, text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)

    def chapter(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=children)

    def part(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.PART, label=label, children=children)

    body = IRNode(
        kind=IRNodeKind.BODY,
        text="",
        children=(
            chapter(
                "1",
                section("12", "alpha-twelve"),
                section("120", "alpha-onetwenty"),
                section("12a", "alpha-letter"),
            ),
            part("1", chapter("2", section("12", "beta-twelve"))),
            part("2", chapter("2", section("12", "gamma-twelve"))),
        ),
    )

    def fake_replay_xml(statute_id: str, *, stop_before: str = "", quiet: bool = False):
        return SimpleNamespace(
            ir=body,
            tree=None,
            title="address dump",
            ctx=SimpleNamespace(attachment_supplements=()),
        )

    monkeypatch.setattr(dump, "replay_xml", fake_replay_xml)

    expected = {
        "section:12": "alpha-twelve",
        "section:120": "alpha-onetwenty",
        "section:12a": "alpha-letter",
        "chapter:2/section:12": "beta-twelve",
        "part:2/chapter:2/section:12": "gamma-twelve",
    }
    for address, text in expected.items():
        dump.main(_dump_namespace(address, "apply"))
        out = capsys.readouterr().out
        assert text in out
        for other in expected.values():
            if other != text:
                assert other not in out


def test_dump_apply_xml_fallback_keeps_the_named_chapter(monkeypatch, capsys) -> None:
    from lxml import etree

    from lawvm.core.ir import IRNode, LegalAddress, ProvisionTimeline, ProvisionVersion
    from lawvm.core.semantic_types import IRNodeKind

    tree = etree.fromstring(_PARSE_ADDRESS_XML)
    empty = IRNode(kind=IRNodeKind.BODY, text="", children=())
    master = SimpleNamespace(
        ir=empty,
        tree=tree,
        title="stale xml",
        ctx=SimpleNamespace(attachment_supplements=()),
    )

    def fake_replay_xml(statute_id: str, *, stop_before: str = "", quiet: bool = False):
        return master

    monkeypatch.setattr(dump, "replay_xml", fake_replay_xml)

    # The predecessor XML route still names the chapter. Production apply
    # does not call it, so the same missing PIT node stays nonpositive.
    predecessor = dump._original_xml_provision_text(master, "chapter:2/section:12")
    assert predecessor is not None
    assert "beta-twelve" in predecessor
    assert "alpha-twelve" not in predecessor
    part_predecessor = dump._original_xml_provision_text(master, "part:2/chapter:2/section:12")
    assert part_predecessor is not None
    assert "gamma-twelve" in part_predecessor
    assert "beta-twelve" not in part_predecessor

    dump.main(_dump_namespace("chapter:2/section:12", "apply"))
    out = capsys.readouterr().out
    assert "not found in replay output" in out
    assert "beta-twelve" not in out
    assert "alpha-twelve" not in out
    assert "alpha-onetwenty" not in out

    dump.main(_dump_namespace("part:2/chapter:2/section:12", "apply"))
    part_out = capsys.readouterr().out
    assert "not found in replay output" in part_out
    assert "gamma-twelve" not in part_out
    assert "beta-twelve" not in part_out

    repealed = IRNode(kind=IRNodeKind.SECTION, label="12", text="pit-repealed-text")
    body = IRNode(kind=IRNodeKind.BODY, text="", children=(repealed,))
    address = LegalAddress(path=(("section", "12"),))
    placeholder = IRNode(
        kind=IRNodeKind.SECTION,
        label="12",
        attrs={"lawvm_repeal_placeholder": "1"},
    )
    repealed_master = SimpleNamespace(
        ir=body,
        tree=tree,
        title="repealed",
        timelines={
            address: ProvisionTimeline(
                address=address,
                versions=[
                    ProvisionVersion(
                        effective="2020-01-01",
                        enacted="2020-01-01",
                        content=placeholder,
                    )
                ],
            )
        },
        ctx=SimpleNamespace(attachment_supplements=()),
    )

    def fake_repealed(statute_id: str, *, stop_before: str = "", quiet: bool = False):
        return repealed_master

    monkeypatch.setattr(dump, "replay_xml", fake_repealed)
    repealed_namespace = _dump_namespace("section:12", "apply")
    repealed_namespace.as_of = "2024-01-01"
    dump.main(repealed_namespace)
    repealed_out = capsys.readouterr().out
    assert "not found in replay output" in repealed_out
    assert "pit-repealed-text" not in repealed_out
    assert "alpha-twelve" not in repealed_out
    assert dump._original_xml_provision_text(repealed_master, "section:12") is not None


def test_dump_uk_extract_error_routes_to_effect_tools(capsys) -> None:
    with pytest.raises(SystemExit) as exc_info:
        dump.main(
            Namespace(
                statute_id="ukpga/2002/30",
                after="extract",
                source="ukpga/2003/1",
                address=None,
                before="",
                jurisdiction="fi",
                db="does-not-matter.farchive",
            )
        )

    assert exc_info.value.code == 2
    err = capsys.readouterr().err
    assert "archive-backed source parse" in err
    assert "`--after extract`" in err
    assert "uk-effects" in err
    assert "uk-effect" in err
    assert "zip" not in err.lower()


def test_dump_uk_apply_error_routes_to_replay_or_parse(capsys) -> None:
    with pytest.raises(SystemExit) as exc_info:
        dump.main(
            Namespace(
                statute_id="ukpga/2002/30",
                after="apply",
                source=None,
                address=None,
                before="",
                jurisdiction="fi",
                db="does-not-matter.farchive",
            )
        )

    assert exc_info.value.code == 2
    err = capsys.readouterr().err
    assert "archive-backed source parse" in err
    assert "`--after apply`" in err
    assert "uk-replay" in err
    assert "--after parse" in err
    assert "zip" not in err.lower()
