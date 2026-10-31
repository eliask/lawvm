import json
from argparse import Namespace
from types import SimpleNamespace

from lawvm.core.ir import IRNode
from lawvm.core.semantic_types import IRNodeKind
from lawvm.tools import verify_chain

def test_verify_chain_main_suppresses_raw_replay_chatter_for_1978_38(
    monkeypatch,
    capsys,
    tmp_path,
) -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
    )

    class FakeCorpus:
        def read_source(self, _sid: str) -> bytes:
            return b"<root/>"

    def fake_process_muutoslaki(request):
        print("COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED")
        print("REPLACE 10 luku otsikko → FAILED")
        print("INSERT 10 luku 16 § 2 mom → FAILED")
        return SimpleNamespace(output=request.state)

    monkeypatch.setattr("lawvm.tools.verify_chain.get_corpus", lambda: FakeCorpus())
    monkeypatch.setattr(
        "lawvm.tools.verify_chain.StatuteContext.from_xml",
        lambda _xml, _postprocessor: SimpleNamespace(base_ir=base_ir),
    )
    monkeypatch.setattr(
        "lawvm.tools.verify_chain._resolve_applicable_amendment_records",
        lambda _sid, _mode: ([{"statute_id": "2001/1"}], None, None),
    )
    monkeypatch.setattr("lawvm.tools.verify_chain._build_pit_map", lambda _sid: {})
    monkeypatch.setattr("lawvm.tools.verify_chain.process_muutoslaki", fake_process_muutoslaki)

    verify_chain.main(
        Namespace(
            sids=["1991/1"],
            no_html=True,
            output=str(tmp_path),
        )
    )

    captured = capsys.readouterr()
    merged = captured.out + captured.err

    assert "COVERAGE.HIGH_UNCOVERED_BODY_DEGRADED" not in merged
    assert "REPLACE 10 luku otsikko → FAILED" not in merged
    assert "INSERT 10 luku 16 § 2 mom → FAILED" not in merged

    payload = json.loads((tmp_path / "1991_1.json").read_text(encoding="utf-8"))
    assert payload["statute_id"] == "1991/1"
    assert payload["total_amendments"] > 0


def test_fetch_html_sections_does_not_create_missing_archive(tmp_path) -> None:
    archive_db = tmp_path / "unused"

    labels, error = verify_chain._fetch_html_sections("2020/369", archive_db=archive_db)

    assert labels == []
    assert "archive fetch error" in error
    assert not archive_db.exists()


def test_verify_chain_retains_source_correction_failure(monkeypatch) -> None:
    base_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(IRNode(kind=IRNodeKind.SECTION, label="1", text="Base"),),
    )

    class FakeCorpus:
        def read_source(self, _sid: str) -> bytes:
            return b"<root/>"

    def _raise(_xml: bytes, _sid: str):
        raise RuntimeError("corrigendum parser unavailable")

    monkeypatch.setattr("lawvm.tools.verify_chain.get_corpus", lambda: FakeCorpus())
    monkeypatch.setattr("lawvm.finland.corrigendum.extract_inline_corrections", _raise)
    monkeypatch.setattr(
        "lawvm.tools.verify_chain.StatuteContext.from_xml",
        lambda _xml, _postprocessor: SimpleNamespace(base_ir=base_ir),
    )
    monkeypatch.setattr(
        "lawvm.tools.verify_chain._resolve_applicable_amendment_records",
        lambda _sid, _mode: ([], None, None),
    )
    monkeypatch.setattr("lawvm.tools.verify_chain._build_pit_map", lambda _sid: {})

    result = verify_chain.verify_chain("1991/1", skip_html=True)

    assert result.source_correction_error == "RuntimeError: corrigendum parser unavailable"
    payload = verify_chain._result_to_json(result)
    assert payload["source_correction_error"] == result.source_correction_error


_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


def _chapter_section(eid: str, num: str, text: str) -> IRNode:
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=num,
        text=text,
        attrs={"eId": eid},
    )


def test_verify_chain_scores_the_named_chapter(monkeypatch) -> None:
    replay_ir = IRNode(
        kind=IRNodeKind.BODY,
        children=(
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="1",
                attrs={"eId": "chp_1"},
                children=(
                    _chapter_section("chp_1__sec_12", "12", "WRONGCHAPTER"),
                    _chapter_section("chp_1__sec_12a", "12 a", "LETTERSECTION"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.CHAPTER,
                label="2",
                attrs={"eId": "chp_2"},
                children=(
                    _chapter_section("chp_2__sec_12v20200101", "12", "NAMEDCHAPTER"),
                    _chapter_section("chp_2__sec_120", "120", "HUNDREDSECTION"),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="1",
                attrs={"eId": "part_1"},
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        attrs={"eId": "part_1__chp_2"},
                        children=(
                            _chapter_section("part_1__chp_2__sec_12", "12", "PARTONE"),
                        ),
                    ),
                ),
            ),
            IRNode(
                kind=IRNodeKind.PART,
                label="2",
                attrs={"eId": "part_2"},
                children=(
                    IRNode(
                        kind=IRNodeKind.CHAPTER,
                        label="2",
                        attrs={"eId": "part_2__chp_2"},
                        children=(
                            _chapter_section(
                                "part_2__chp_2v20200101__sec_12v20200101",
                                "12",
                                "PARTTWO",
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    pit_xml = f"""<akomaNtoso xmlns="{_AKN_NS}"><act><body>
      <chapter eId="chp_1">
        <section eId="chp_1__sec_12"><content><p>WRONGCHAPTER</p></content></section>
        <section eId="chp_1__sec_12a"><content><p>LETTERSECTION</p></content></section>
      </chapter>
      <chapter eId="chp_2">
        <section eId="chp_2__sec_12v20200101"><content><p>NAMEDCHAPTER</p></content></section>
        <section eId="chp_2__sec_120"><content><p>HUNDREDSECTION</p></content></section>
      </chapter>
      <part eId="part_1"><chapter eId="part_1__chp_2">
        <section eId="part_1__chp_2__sec_12"><content><p>PARTONE</p></content></section>
      </chapter></part>
      <part eId="part_2"><chapter eId="part_2__chp_2v20200101">
        <section eId="part_2__chp_2v20200101__sec_12v20200101"><content><p>PARTTWO</p></content></section>
      </chapter></part>
    </body></act></akomaNtoso>""".encode()

    class FakeArchive:
        def get(self, _path: str) -> bytes:
            return pit_xml

    class FakeCorpus:
        _archive = FakeArchive()

        def read_source(self, _sid: str) -> bytes:
            return b"<root/>"

    def fake_process_muutoslaki(request):
        return SimpleNamespace(output=SimpleNamespace(ir=replay_ir))

    monkeypatch.setattr("lawvm.tools.verify_chain.get_corpus", lambda: FakeCorpus())
    monkeypatch.setattr(
        "lawvm.tools.verify_chain.StatuteContext.from_xml",
        lambda _xml, _postprocessor: SimpleNamespace(base_ir=replay_ir),
    )
    monkeypatch.setattr(
        "lawvm.tools.verify_chain._resolve_applicable_amendment_records",
        lambda _sid, _mode: ([{"statute_id": "2001/1"}], None, None),
    )
    monkeypatch.setattr(
        "lawvm.tools.verify_chain._build_pit_map",
        lambda _sid: {"2001/1": "finlex://pit/main.xml"},
    )
    monkeypatch.setattr("lawvm.tools.verify_chain.process_muutoslaki", fake_process_muutoslaki)

    result = verify_chain.verify_chain("1991/1", skip_html=True)

    sections = result.amendment_results[0].sections
    named = sections["chp_2__sec_12"]
    assert named.replay_text == "NAMEDCHAPTER"
    assert named.pit_text is not None and "NAMEDCHAPTER" in named.pit_text
    assert "WRONGCHAPTER" not in (named.replay_text or "")
    assert named.score == 1.0
    assert sections["chp_1__sec_12"].replay_text == "WRONGCHAPTER"
    assert sections["chp_1__sec_12a"].replay_text == "LETTERSECTION"
    assert sections["chp_2__sec_120"].replay_text == "HUNDREDSECTION"
    assert sections["part_1__chp_2__sec_12"].replay_text == "PARTONE"
    assert sections["part_2__chp_2__sec_12"].replay_text == "PARTTWO"
    assert "sec_12" not in sections
    assert result.amendment_results[0].replay_section_count == 6
    assert result.amendment_results[0].pit_section_count == 6
