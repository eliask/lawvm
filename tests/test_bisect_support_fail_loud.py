from lawvm.tools import bisect_support
from lawvm.tools.bisect_section import _keys_for_resolved_target

def test_bisect_resolved_key_keeps_chapter_across_a_part_prefix() -> None:
    sections = {
        "chapter:1/section:12": "one",
        "chapter:1/section:120": "twenty",
        "chapter:1/section:12a": "letter",
        "chapter:2/section:12": "two",
        "part:2/chapter:2/section:12": "other-part",
    }
    assert _keys_for_resolved_target(
        "part:1/chapter:2/section:12",
        {"chapter:2/section:12": "two", "chapter:1/section:12": "one"},
    ) == ["chapter:2/section:12"]
    assert _keys_for_resolved_target("chapter:2/section:12", sections) == []
    assert _keys_for_resolved_target(
        "chapter:1/section:120",
        sections,
    ) == ["chapter:1/section:120"]
    assert _keys_for_resolved_target(
        "chapter:2/section:12",
        {"section:12": "bare"},
    ) == ["section:12"]
    assert _keys_for_resolved_target(
        "chapter:2/section:12",
        {"section:12": "bare", "chapter:1/section:12": "one"},
    ) == []
    assert _keys_for_resolved_target("section:12", {"chapter:1/section:120": "no"}) == []


def test_bisect_batch_failure_is_retained_on_section_row(monkeypatch) -> None:
    import lawvm.finland.corpus as corpus_module
    import lawvm.tools.bisect_section as bisect_section_module

    def fail_corpus() -> object:
        raise RuntimeError("corpus unavailable")

    def fail_batch(*_args: object, **_kwargs: object) -> object:
        raise ValueError("batch unavailable")

    monkeypatch.setattr(corpus_module, "get_corpus", fail_corpus)
    monkeypatch.setattr(corpus_module, "get_ground_truth_tree", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bisect_section_module, "build_bisect_bundles_batch", fail_batch)
    monkeypatch.setattr(
        bisect_section_module,
        "build_bisect_bundle",
        lambda *_args, **_kwargs: {
            "baseline_score": 0.5,
            "first_bad_source": "",
            "first_drop_source": "",
            "worst_drops": [],
        },
    )

    rows = bisect_support._section_bisect_support(
        "2024/1",
        "legal_pit",
        [
            {
                "section": "section:1",
                "diagnosis": "REPLAY_EXTRA",
                "blame_source": "",
                "replay_text": "replay",
                "oracle_text": "oracle",
            }
        ],
        oracle_root=None,
    )

    assert len(rows) == 1
    failures = rows[0]["bisect_boundary_failures"]
    assert [item["stage"] for item in failures] == [
        "corpus_acquisition",
        "bisect_bundle_batch",
    ]
    assert failures[0]["rule_id"] == "evidence.bisect_corpus_acquisition_failed"
    assert failures[0]["detail"] == "RuntimeError: corpus unavailable"


def test_compiled_section_actions_use_flat_scope() -> None:
    rows = [
        {
            "action": "repeal",
            "source_statute": "2020/1",
            "target_unit_kind": "section",
            "target_norm": "7",
            "target_chapter": "2",
        },
        {
            "action": "replace",
            "source_statute": "2020/1",
            "target_unit_kind": "section",
            "target_norm": "7",
            "target_chapter": "1",
        },
        {
            "action": "seed",
            "source_statute": "2020/1",
            "target_unit_kind": "chapter",
            "target_norm": "7",
        },
        {
            "action": "replace",
            "source_statute": "2020/1",
            "target": {"section": "7"},
        },
        {
            "action": "insert",
            "source_statute": "1999/1",
            "target_unit_kind": "section",
            "target_norm": "7",
            "target_chapter": "2",
        },
    ]

    assert bisect_support._compiled_section_actions(rows, "2020/1", "chapter:2/section:7") == [
        "repeal"
    ]


def test_bisect_amendment_payload_keeps_the_named_chapter(monkeypatch) -> None:
    from types import SimpleNamespace

    from lxml import etree

    import lawvm.finland.corpus as corpus_module
    import lawvm.finland.process_pipeline as process_pipeline
    import lawvm.finland.replay_request as replay_request
    import lawvm.tools.bisect_section as bisect_section_module
    import lawvm.tools.trace_section as trace_section_module

    xml = """<act><body>
      <chapter><num>1 luku</num>
        <section><num>12 §</num><content><p>WRONGCHAPTER body</p></content></section>
        <section><num>12 a §</num><content><p>LETTERSECTION body</p></content></section>
      </chapter>
      <chapter><num>2 luku</num>
        <section><num>12 §</num>
          <subsection><num>1 momentti</num><content><p>moment</p></content></subsection>
          <content><p>NAMEDCHAPTER body</p></content>
        </section>
        <section><num>120 §</num><content><p>HUNDREDSECTION body</p></content></section>
      </chapter>
      <chapter><num>2 a luku</num>
        <section><num>12 §</num><content><p>ALPHACHAPTER body</p></content></section>
      </chapter>
    </body></act>""".encode()

    class _Corpus:
        def read_source(self, statute_id: str) -> bytes | None:
            if statute_id == "2020/5":
                return xml
            return None

    class _Replay:
        state = SimpleNamespace()
        ctx = SimpleNamespace()

    def _batch(_statute_id, section_keys, *_args, **_kwargs):
        return {
            key: {
                "baseline_score": 0.2,
                "first_bad_source": "",
                "first_drop_source": "",
                "worst_drops": [],
            }
            for key in section_keys
        }

    monkeypatch.setattr(corpus_module, "get_ground_truth_tree", lambda *_a, **_k: None)
    monkeypatch.setattr(bisect_section_module, "build_bisect_bundles_batch", _batch)
    monkeypatch.setattr(replay_request, "call_replay_xml", lambda *_a, **_k: _Replay())
    monkeypatch.setattr(process_pipeline, "process_muutoslaki", lambda *_a, **_k: None)
    monkeypatch.setattr(
        trace_section_module,
        "build_trace_bundle",
        lambda *_a, **_k: {"before_vs_oracle": None, "after_vs_oracle": None},
    )

    root = etree.fromstring(xml)
    payloads = bisect_support._amendment_body_payloads(root)
    named = bisect_support._payload_for_section_key(payloads, "chapter:2/section:12")
    assert named is not None
    assert "NAMEDCHAPTER" in named
    assert "WRONGCHAPTER" not in named
    assert "ALPHACHAPTER" not in named
    assert bisect_support._payload_for_section_key(payloads, "chapter:2a/section:12")
    assert "ALPHACHAPTER" in (
        bisect_support._payload_for_section_key(payloads, "chapter:2a/section:12") or ""
    )
    assert bisect_support._payload_for_section_key(payloads, "section:12") is None
    assert bisect_support._payload_for_section_key(payloads, "section:120")
    assert "HUNDREDSECTION" in (
        bisect_support._payload_for_section_key(payloads, "section:120") or ""
    )
    assert "LETTERSECTION" in (
        bisect_support._payload_for_section_key(payloads, "section:12a") or ""
    )
    assert bisect_support._payload_for_section_key(payloads, "chapter:1/section:120") is None
    hundred = bisect_support._payload_for_section_key(payloads, "chapter:2/section:120")
    assert hundred is not None and "HUNDREDSECTION" in hundred
    assert "NAMEDCHAPTER" not in hundred

    rows = bisect_support._section_bisect_support(
        "1999/1",
        "legal_pit",
        [
            {
                "section": "chapter:2/section:12",
                "diagnosis": "REPLAY_EXTRA",
                "blame_source": "2020/5",
                "replay_text": named,
                "oracle_text": "oracle text that is not the amendment",
            },
            {
                "section": "section:12",
                "diagnosis": "REPLAY_EXTRA",
                "blame_source": "2020/5",
                "replay_text": "WRONGCHAPTER body",
                "oracle_text": "oracle",
            },
            {
                "section": "section:120",
                "diagnosis": "REPLAY_EXTRA",
                "blame_source": "2020/5",
                "replay_text": "other",
                "oracle_text": "oracle",
            },
        ],
        oracle_root=etree.fromstring(b"<act/>"),
        corpus=_Corpus(),
    )
    by_section = {row["section"]: row for row in rows}
    named_row = by_section["chapter:2/section:12"]
    assert named_row["blame_body_has_section_payload"] is True
    assert named_row["blame_payload_vs_replay_score"] >= 0.99
    assert by_section["section:12"]["blame_body_has_section_payload"] is False
    assert by_section["section:12"]["blame_payload_vs_replay_score"] is None
    assert by_section["section:120"]["blame_body_has_section_payload"] is True


def test_bisect_amendment_payload_stays_unread_under_two_parts(monkeypatch) -> None:
    from types import SimpleNamespace

    from lxml import etree

    import lawvm.finland.process_pipeline as process_pipeline
    import lawvm.finland.replay_request as replay_request
    import lawvm.tools.bisect_section as bisect_section_module
    import lawvm.tools.trace_section as trace_section_module

    xml = """<act><body>
      <part><num>1 osa</num>
        <chapter><num>2 luku</num>
          <section><num>12 §</num><content><p>PARTONE body</p></content></section>
        </chapter>
      </part>
      <part><num>2 osa</num>
        <chapter><num>2 luku</num>
          <section><num>12 §</num><content><p>PARTTWO body</p></content></section>
        </chapter>
      </part>
    </body></act>""".encode()

    class _Corpus:
        def read_source(self, statute_id: str) -> bytes | None:
            if statute_id == "2020/5":
                return xml
            return None

    class _Replay:
        state = SimpleNamespace()
        ctx = SimpleNamespace()

    def _batch(_statute_id, section_keys, *_args, **_kwargs):
        return {
            key: {
                "baseline_score": 0.2,
                "first_bad_source": "",
                "first_drop_source": "",
                "worst_drops": [],
            }
            for key in section_keys
        }

    monkeypatch.setattr(bisect_section_module, "build_bisect_bundles_batch", _batch)
    monkeypatch.setattr(replay_request, "call_replay_xml", lambda *_a, **_k: _Replay())
    monkeypatch.setattr(process_pipeline, "process_muutoslaki", lambda *_a, **_k: None)
    monkeypatch.setattr(
        trace_section_module,
        "build_trace_bundle",
        lambda *_a, **_k: {"before_vs_oracle": None, "after_vs_oracle": None},
    )

    rows = bisect_support._section_bisect_support(
        "1999/1",
        "legal_pit",
        [
            {
                "section": "chapter:2/section:12",
                "diagnosis": "REPLAY_EXTRA",
                "blame_source": "2020/5",
                "replay_text": "PARTONE body",
                "oracle_text": "oracle",
            },
            {
                "section": "part:1/chapter:2/section:12",
                "diagnosis": "REPLAY_EXTRA",
                "blame_source": "2020/5",
                "replay_text": "PARTONE body",
                "oracle_text": "oracle",
            },
        ],
        oracle_root=etree.fromstring(b"<act/>"),
        corpus=_Corpus(),
    )
    by_section = {row["section"]: row for row in rows}
    assert by_section["chapter:2/section:12"]["blame_body_has_section_payload"] is False
    assert by_section["chapter:2/section:12"]["blame_payload_vs_replay_score"] is None
    part_row = by_section["part:1/chapter:2/section:12"]
    assert part_row["blame_body_has_section_payload"] is True
    assert part_row["blame_payload_vs_replay_score"] > 0.5


def test_bisect_failure_carrier_bounds_detail() -> None:
    failure = bisect_support.BisectSupportFailure(
        stage="batch",
        statute_id="2024/1",
        detail="x" * 800,
    )

    assert len(failure.detail) <= 400
    assert failure.as_record()["statute_id"] == "2024/1"
