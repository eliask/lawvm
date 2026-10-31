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


def test_bisect_failure_carrier_bounds_detail() -> None:
    failure = bisect_support.BisectSupportFailure(
        stage="batch",
        statute_id="2024/1",
        detail="x" * 800,
    )

    assert len(failure.detail) <= 400
    assert failure.as_record()["statute_id"] == "2024/1"
