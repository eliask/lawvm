from lawvm.tools import gold

def test_cmd_verify_replays_quietly(monkeypatch, tmp_path, capsys) -> None:
    manifest_path = tmp_path / "manifest.json"
    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    gold_file = gold_dir / "2000_1.json"
    gold_file.write_text(
        '{"verified_date":"2026-03-21","provisions":{"section:1":{"text":"x","tier":2}}}',
        encoding="utf-8",
    )

    monkeypatch.setattr(gold, "_load_manifest", lambda: {"statutes": [{"statute_id": "2000/1", "file": "2000_1.json"}]})
    monkeypatch.setattr(gold, "_get_statutes_list", lambda manifest: list(manifest["statutes"]))
    monkeypatch.setattr(gold, "_gold_dir", lambda: gold_dir)
    monkeypatch.setattr(gold, "_normalize_address", lambda address: address)
    monkeypatch.setattr(gold, "_clean_text", lambda text: text)

    seen: dict[str, object] = {}

    class DummySection:
        pass

    class DummyMaster:
        ir = object()

    def fake_replay_xml(sid: str, mode: str, **kwargs):
        seen["sid"] = sid
        seen["mode"] = mode
        seen.update(kwargs)
        return DummyMaster()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    monkeypatch.setattr(
        "lawvm.finland.section_keys.extract_ir_sections",
        lambda _ir: {"section:1": DummySection()},
    )
    monkeypatch.setattr("lawvm.core.ir_helpers.irnode_to_text", lambda _node: "x")

    gold._cmd_verify("2000/1", "legal_pit")
    out = capsys.readouterr().out

    assert "Verifying 2000/1 against gold" in out
    assert seen["sid"] == "2000/1"
    assert seen["mode"] == "legal_pit"
    assert seen["quiet"] is True


def test_cmd_verify_suppresses_raw_replay_chatter(monkeypatch, tmp_path, capsys) -> None:
    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    gold_file = gold_dir / "1992_1612.json"
    gold_file.write_text(
        '{"verified_date":"2026-03-21","provisions":{"section:1":{"text":"x","tier":2}}}',
        encoding="utf-8",
    )

    monkeypatch.setattr(gold, "_load_manifest", lambda: {"statutes": [{"statute_id": "1992/1612", "file": "1992_1612.json"}]})
    monkeypatch.setattr(gold, "_get_statutes_list", lambda manifest: list(manifest["statutes"]))
    monkeypatch.setattr(gold, "_gold_dir", lambda: gold_dir)
    monkeypatch.setattr(gold, "_normalize_address", lambda address: address)
    monkeypatch.setattr(gold, "_clean_text", lambda text: text)

    class DummySection:
        pass

    class DummyMaster:
        ir = object()

    def fake_replay_xml(sid: str, mode: str, **kwargs):
        if not kwargs.get("quiet"):
            print("Master 1992/1612 rehydrated.")
            print("Applying 2 muutoslait...")
            print("WARNING source pathology:")
        return DummyMaster()

    monkeypatch.setattr("lawvm.finland.replay_entrypoint.replay_xml", fake_replay_xml)
    monkeypatch.setattr(
        "lawvm.finland.section_keys.extract_ir_sections",
        lambda _ir: {"section:1": DummySection()},
    )
    monkeypatch.setattr("lawvm.core.ir_helpers.irnode_to_text", lambda _node: "x")

    gold._cmd_verify("1992/1612", "legal_pit")
    out = capsys.readouterr().out

    assert "Verifying 1992/1612 against gold" in out
    assert "Master 1992/1612 rehydrated." not in out
    assert "Applying 2 muutoslait..." not in out
    assert "WARNING source pathology:" not in out


def test_cmd_verify_keeps_the_named_chapter(monkeypatch, tmp_path, capsys) -> None:
    import json

    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    provisions = {
        "part:1/chapter:2/section:12": {"text": "PARTONE", "tier": 2},
        "part:2/chapter:2/section:12": {"text": "PARTTWO", "tier": 2},
        "chapter:1/section:12": {"text": "WRONGCHAPTER", "tier": 2},
        "chapter:1/section:120": {"text": "HUNDRED", "tier": 2},
        "chapter:1/section:12a": {"text": "LETTER", "tier": 2},
        "chapter:2/section:12": {"text": "NAMEDCHAPTER", "tier": 2},
        "chapter:2a/section:12": {"text": "ALPHACHAPTER", "tier": 2},
        "chapter:2/section:120": {"text": "NOTTHIS", "tier": 2},
        "section:12": {"text": "WRONGCHAPTER", "tier": 2},
    }
    (gold_dir / "1999_1.json").write_text(
        json.dumps({"verified_date": "2026-03-21", "provisions": provisions}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        gold,
        "_load_manifest",
        lambda: {"statutes": [{"statute_id": "1999/1", "file": "1999_1.json"}]},
    )
    monkeypatch.setattr(gold, "_get_statutes_list", lambda manifest: list(manifest["statutes"]))
    monkeypatch.setattr(gold, "_gold_dir", lambda: gold_dir)

    def _section(label: str, text: str) -> IRNode:
        return IRNode(kind=IRNodeKind.SECTION, label=label, text=text)

    def _chapter(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.CHAPTER, label=label, children=children)

    def _part(label: str, *children: IRNode) -> IRNode:
        return IRNode(kind=IRNodeKind.PART, label=label, children=children)

    ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            _part("1", _chapter("2", _section("12", "PARTONE"))),
            _part("2", _chapter("2", _section("12", "PARTTWO"))),
            _chapter("1", _section("12", "WRONGCHAPTER"), _section("120", "HUNDRED"), _section("12a", "LETTER")),
            _chapter("2", _section("12", "NAMEDCHAPTER")),
            _chapter("2a", _section("12", "ALPHACHAPTER")),
        ),
    )

    class _Master:
        ir: IRNode

    master = _Master()
    master.ir = ir

    monkeypatch.setattr(
        "lawvm.finland.replay_entrypoint.replay_xml",
        lambda *_args, **_kwargs: master,
    )

    gold._cmd_verify("1999/1", "legal_pit")
    out = capsys.readouterr().out
    assert "7/9 tier-2 stable" in out
    assert "TIER-2 REGRESSIONS" not in out
    assert "    chapter:2/section:120" in out
    assert "    section:12" in out
    assert "    chapter:2/section:12\n" not in out
    assert "    part:1/chapter:2/section:12" not in out
    assert "    chapter:1/section:12\n" not in out


def test_independent_gold_extract_keeps_the_named_chapter() -> None:
    from lxml import etree

    from scripts.verify_gold_independent import (
        extract_amendment_sections,
        extract_provisions,
        matching_consolidated_keys,
    )

    xml = """<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0"><body>
      <chapter><num>1 luku</num>
        <section><num>12 §</num><content><p>WRONGCHAPTER</p></content></section>
        <section><num>12 a §</num><content><p>LETTERSECTION</p></content></section>
      </chapter>
      <chapter><num>2 luku</num>
        <section><num>12 §</num><content><p>NAMEDCHAPTER</p></content></section>
        <section><num>120 §</num><content><p>HUNDREDSECTION</p></content></section>
      </chapter>
      <part><num>1 osa</num><chapter><num>2 luku</num>
        <section><num>12 §</num><content><p>PARTONE</p></content></section>
      </chapter></part>
      <part><num>2 osa</num><chapter><num>2 luku</num>
        <section><num>12 §</num><content><p>PARTTWO</p></content></section>
      </chapter></part>
    </body></akomaNtoso>"""
    tree = etree.fromstring(xml.encode())
    provisions = extract_provisions(tree)
    amendments = extract_amendment_sections(tree)

    assert "NAMEDCHAPTER" in provisions["chapter:2/section:12"]
    assert "WRONGCHAPTER" not in provisions["chapter:2/section:12"]
    assert "WRONGCHAPTER" in provisions["chapter:1/section:12"]
    assert "LETTERSECTION" in provisions["chapter:1/section:12a"]
    assert "HUNDREDSECTION" in provisions["chapter:2/section:120"]
    assert "PARTONE" in provisions["part:1/chapter:2/section:12"]
    assert "PARTTWO" in provisions["part:2/chapter:2/section:12"]
    assert amendments["chapter:2/section:12"] == provisions["chapter:2/section:12"]
    assert matching_consolidated_keys("chapter:2/section:12", provisions) == [
        "chapter:2/section:12"
    ]
    assert len(matching_consolidated_keys("section:12", provisions)) > 1
