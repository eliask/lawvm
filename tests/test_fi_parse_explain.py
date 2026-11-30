"""Tests for the ``lawvm fi-parse-explain`` one-clause parse diagnostic.

Two layers:

* Structure (corpus-free, always run): the missing-source path returns a clean
  typed error record without touching the parser.

* Corpus-gated: on a known statute id the diagnostic record carries every
  contracted field (normalized text, parser_lane and any decline witness, the
  totality predicate, and — under --ops — the parsed op codes), and the JSON
  mode serializes. Skips cleanly when the canonical corpus is not linked.
"""

import argparse
import json
import os
from pathlib import Path

import pytest

from lawvm.tools.fi_parse_explain import _collect, main

KNOWN_SID = "2002/375"

# ---------------------------------------------------------------------------
# Structure (corpus-free, always run)
# ---------------------------------------------------------------------------
def test_missing_source_returns_typed_error() -> None:
    record = _collect("9999/99999", want_ops=False)
    assert record["statute_id"] == "9999/99999"
    assert "error" in record
    # No parser fields when there was nothing to parse.
    assert "parser_lane" not in record


def test_johtolause_extraction_failure_is_retained(monkeypatch) -> None:
    import lawvm.tools.fi_parse_explain as explain

    def _raise(_sid: str):
        raise explain.ParseExplainSourceError(
            explain.ParseExplainFailure(
                rule_id="fi_parse_explain_johtolause_extract_failed",
                detail="synthetic source failure",
            )
        )

    monkeypatch.setattr(explain, "_load_johtolause", _raise)
    record = explain._collect("2099/1", want_ops=False)

    assert record["error_rule_id"] == "fi_parse_explain_johtolause_extract_failed"
    assert record["error_detail"] == "synthetic source failure"
    assert "synthetic source failure" in record["error"]


# ---------------------------------------------------------------------------
# Corpus-gated
# ---------------------------------------------------------------------------
def _canonical_corpus_available() -> bool:
    root = os.environ.get("LAWVM_CANONICAL_DATA_ROOT")
    if not root:
        return False
    return (Path(root) / "data" / "finlex.farchive").exists()


_SKIP = pytest.mark.skipif(
    not _canonical_corpus_available(),
    reason="canonical finlex.farchive not linked (LAWVM_CANONICAL_DATA_ROOT unset)",
)


@_SKIP
def test_record_carries_all_contract_fields() -> None:
    record = _collect(KNOWN_SID, want_ops=True)
    assert record["statute_id"] == KNOWN_SID
    assert "error" not in record

    # (1) normalized johtolause text.
    assert record["johtolause"]
    assert "\n" not in record["johtolause"]
    assert "  " not in record["johtolause"]

    # (2) grammar owned or declined, with the decline witness when declined.
    assert record["parser_lane"] in ("grammar_owned", "grammar_declined")
    assert (record["grammar_decline_evidence"] is None) == (
        record["parser_lane"] == "grammar_owned"
    )
    assert "old_vs_new" not in record

    # (3) totality predicate present.
    tot = record["totality"]
    assert isinstance(tot["n_ops"], int)
    assert isinstance(tot["flagged_drops"], list)

    # (4) --ops dumped the op codes.
    assert "parsed_ops" in record
    assert isinstance(record["parsed_ops"], list)


@_SKIP
def test_json_mode_serializes(capsys) -> None:
    args = argparse.Namespace(sid=KNOWN_SID, ops=False, json=True)
    main(args)
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert parsed["statute_id"] == KNOWN_SID
    assert "parser_lane" in parsed
    assert "grammar_decline_evidence" in parsed
    assert "totality" in parsed


@_SKIP
def test_human_mode_prints_key_sections(capsys) -> None:
    args = argparse.Namespace(sid=KNOWN_SID, ops=True, json=False)
    main(args)
    out = capsys.readouterr().out
    assert "fi-parse-explain" in out
    assert "parser_lane" in out
    assert "OLD vs NEW" not in out
    assert "totality predicate" in out
    assert "parsed ops" in out


@_SKIP
@pytest.mark.parametrize(("sid", "span_field", "label", "witness"), [
    ("1973/390", "source_span", "Literal token range", "9"),
    ("1998/29", "annotation_source_span", "Annotation range", ", sellaisena kuin se on viimeksi mainitussa laissa,"),
    ("2023/8", "annotation_source_span", "Annotation range", "asetuksella 207/2006"),
    ("2004/935", "annotation_source_span", "Annotation range", ", sellaisena kuin niistä ovat 63 d ja 63 f § mainitussa laissa 1486/1994"),
])
def test_archived_decline_report_exposes_parser_coordinates(capsys, sid, span_field, label, witness) -> None:
    main(argparse.Namespace(sid=sid, ops=True, json=True))
    record = json.loads(capsys.readouterr().out)
    assert record["parser_lane"] == "grammar_declined"
    assert record["parsed_ops"] == []
    evidence = record["grammar_decline_evidence"]
    assert sum(evidence[field] is not None for field in ("source_span", "annotation_source_span")) == 1
    start, end = evidence[span_field]
    focused_text = evidence["parser_text"][start:end]
    if sid == "2004/935":
        assert focused_text.startswith(witness)
        assert len(evidence["parser_text"]) > 1000
        assert len(evidence["source_snippet"]) == 400 and evidence["source_snippet_truncated"]
    else:
        assert focused_text == witness
    assert witness in evidence["source_snippet"]

    main(argparse.Namespace(sid=sid, ops=True, json=False))
    out = capsys.readouterr().out
    assert evidence["parser_text"] in out
    assert f"{label} (normalized clause): ({start}, {end})" in out


@pytest.mark.parametrize("as_json", [False, True])
def test_archived_partial_output_retains_syntax_without_emitting_ops(capsys, as_json) -> None:
    main(argparse.Namespace(sid="2026/410", ops=True, json=True))
    record = json.loads(capsys.readouterr().out)
    if "error" in record:
        pytest.skip("2026/410 is not in this archive")
    assert "provisional_groups" not in record
    main(argparse.Namespace(sid="2026/410", ops=True, json=as_json, partial=True))
    out = capsys.readouterr().out
    if not as_json:
        assert "The unresolved clause may qualify these groups." in out
        assert "  kumota" in out
        assert "  muuttaa" in out
        assert "parsed ops (0)" in out
        return
    observed = json.loads(out)
    groups = observed.pop("provisional_groups")
    assert [(group["verb"], [node["label"] for node in group["nodes"]]) for group in groups] == [
        ("kumota", ["8"]),
        ("muuttaa", ["14"]),
    ]
    assert observed == record
    assert observed["parsed_ops"] == []


def test_archived_partial_output_preserves_exception(capsys) -> None:
    main(argparse.Namespace(sid="1994/318", ops=True, json=True, partial=True))
    record = json.loads(capsys.readouterr().out)
    if "error" in record:
        pytest.skip("1994/318 is not in this archive")
    replace_group = next(group for group in record["provisional_groups"] if group["verb"] == "muuttaa")
    assert [
        (block["scope_label"], target["label"])
        for block in replace_group["nodes"]
        for target in block.get("targets", [])
        if target["is_exception"]
    ] == [
        ("7", "73"),
    ]
    assert record["parsed_ops"] == []
