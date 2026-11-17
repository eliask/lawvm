from argparse import Namespace
import hashlib
import json
import subprocess
from pathlib import Path
from typing import cast

import pytest

from lawvm.tools import cli
from lawvm.tools import corrigendum as corr_tools
from lawvm.tools import oracle_check
from lawvm.tools.classify_result import ClassifyResult

def test_cli_parser_accepts_corrigendum_manual_template() -> None:
    parser = cli._build_parser()

    args = parser.parse_args(["corrigendum", "manual-template", "991/2012", "--json"])

    assert args.command == "corrigendum"
    assert args.corrigendum_command == "manual-template"
    assert args.amendment_id == "991/2012"
    assert args.json is True

    open_args = parser.parse_args(["corrigendum", "open-manual", "--proof-report"])
    assert open_args.command == "corrigendum"
    assert open_args.corrigendum_command == "open-manual"
    assert open_args.proof_report is True

    args = parser.parse_args(["corrigendum", "review", "1995/1552", "--json"])
    assert args.command == "corrigendum"
    assert args.corrigendum_command == "review"
    assert args.statute_id == "1995/1552"
    assert args.json is True

    args = parser.parse_args(["corrigendum", "verify", "--amendment", "1246/2002"])
    assert args.command == "corrigendum"
    assert args.corrigendum_command == "verify"
    assert args.amendment_id == "1246/2002"

    args = parser.parse_args(["corrigendum", "open-manual", "--limit", "5", "--json"])
    assert args.command == "corrigendum"
    assert args.corrigendum_command == "open-manual"
    assert args.limit == 5
    assert args.json is True
    assert args.all is False

    args = parser.parse_args(["corrigendum", "provenance", "442/2016", "--json"])
    assert args.command == "corrigendum"
    assert args.corrigendum_command == "provenance"
    assert args.amendment_id == "442/2016"
    assert args.json is True

    args = parser.parse_args(["corrigendum", "overview", "--limit", "7", "--live", "--json"])
    assert args.command == "corrigendum"
    assert args.corrigendum_command == "overview"
    assert args.limit == 7
    assert args.live is True
    assert args.json is True

    args = parser.parse_args(["corrigendum", "sources", "--refresh", "--limit", "3", "--json"])
    assert args.command == "corrigendum"
    assert args.corrigendum_command == "sources"
    assert args.refresh is True
    assert args.limit == 3
    assert args.json is True

    args = parser.parse_args(["corrigendum", "backfill-meta", "--update", "--json"])
    assert args.command == "corrigendum"
    assert args.corrigendum_command == "backfill-meta"
    assert args.update is True
    assert args.json is True


def test_manual_corrigendum_overrides_reject_non_object_entries(tmp_path: Path) -> None:
    source_defect_yaml = tmp_path / "source_defect_fixes.yaml"
    source_defect_yaml.write_text(
        "\n".join(
            [
                "- amendment_id: 991/2012",
                "  wrong_text: wrong",
                "  correct_text: right",
                "- silently-dropped-before",
                "- 42",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="non-object entries at indexes: 1, 2"):
        corr_tools._load_manual_override_entries(source_defect_yaml)

    with pytest.raises(ValueError, match="non-object entries at indexes: 1, 2"):
        corr_tools._load_manual_override_counts(source_defect_yaml)


def test_corrigendum_manual_template_prints_yaml(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_manual_template_bundle",
        lambda amendment_id, db_path=None, include_all=False: {
            "amendment_id": amendment_id,
            "records_path": "/tmp/corrigendum_official_fi.jsonl",
            "include_all": include_all,
            "source_defect_yaml_path": "/tmp/source_defect_fixes.yaml",
            "manual_entry_count": 0,
            "already_covered": False,
            "attachment_only_entry_count": 0,
            "entry_count": 1,
            "entries": [
                {
                    "amendment_id": amendment_id,
                    "wrong_text": "sekä 43 b ja 43 c §,",
                    "correct_text": "sekä väliaikaisesti 43 b ja 43 c §,",
                    "correction_type": "johtolause",
                    "notes": "source_pdf=sk20120991_1.pdf; current_verify=False",
                    "verified": "",
                }
            ],
        },
    )

    corr_tools._cmd_manual_template(
        Namespace(amendment_id="991/2012", db=None, all=False, json=False)
    )

    out = capsys.readouterr().out
    assert "# Manual corrigendum scaffold for 991/2012" in out
    assert 'amendment_id: 991/2012' in out
    assert 'wrong_text: sekä 43 b ja 43 c §,' in out


def test_corrigendum_manual_template_prints_no_rows_message(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_manual_template_bundle",
        lambda amendment_id, db_path=None, include_all=False: {
            "amendment_id": amendment_id,
            "records_path": "/tmp/corrigendum_official_fi.jsonl",
            "include_all": include_all,
            "source_defect_yaml_path": "/tmp/source_defect_fixes.yaml",
            "manual_entry_count": 0,
            "already_covered": False,
            "attachment_only_entry_count": 0,
            "entry_count": 0,
            "entries": [],
        },
    )

    corr_tools._cmd_manual_template(
        Namespace(amendment_id="991/2012", db=None, all=False, json=False)
    )

    out = capsys.readouterr().out
    assert "No manual-template items for 991/2012" in out


def test_corrigendum_manual_template_notes_existing_manual_override(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_manual_template_bundle",
        lambda amendment_id, db_path=None, include_all=False: {
            "amendment_id": amendment_id,
            "records_path": "/tmp/corrigendum_official_fi.jsonl",
            "include_all": include_all,
            "source_defect_yaml_path": "/tmp/source_defect_fixes.yaml",
            "manual_entry_count": 2,
            "already_covered": False,
            "attachment_only_entry_count": 0,
            "entry_count": 0,
            "entries": [],
        },
    )

    corr_tools._cmd_manual_template(
        Namespace(amendment_id="991/2012", db=None, all=False, json=False)
    )

    out = capsys.readouterr().out
    assert "# NOTE: 991/2012 already has 2 manual override entries" in out


def test_corrigendum_manual_template_notes_attachment_only_rows(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_manual_template_bundle",
        lambda amendment_id, db_path=None, include_all=False: {
            "amendment_id": amendment_id,
            "records_path": "/tmp/corrigendum_official_fi.jsonl",
            "include_all": include_all,
            "source_defect_yaml_path": "/tmp/source_defect_fixes.yaml",
            "manual_entry_count": 0,
            "already_covered": False,
            "attachment_only_entry_count": 6,
            "entry_count": 0,
            "entries": [],
        },
    )

    corr_tools._cmd_manual_template(
        Namespace(amendment_id="577/2019", db=None, all=False, json=False)
    )

    out = capsys.readouterr().out
    assert "skipped 6 attachment-only items" in out


def test_corrigendum_manual_template_suppresses_db_rows_when_already_covered(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_manual_template_bundle",
        lambda amendment_id, db_path=None, include_all=False: {
            "amendment_id": amendment_id,
            "records_path": "/tmp/corrigendum_official_fi.jsonl",
            "include_all": include_all,
            "source_defect_yaml_path": "/tmp/source_defect_fixes.yaml",
            "manual_entry_count": 2,
            "already_covered": True,
            "attachment_only_entry_count": 0,
            "entry_count": 3,
            "entries": [
                {"amendment_id": amendment_id, "wrong_text": "x", "correct_text": "y", "correction_type": "johtolause", "notes": "", "verified": ""}
            ],
        },
    )

    corr_tools._cmd_manual_template(
        Namespace(amendment_id="442/2016", db=None, all=False, json=False)
    )

    out = capsys.readouterr().out
    assert "already has 2 manual override entries" in out
    assert "manual override already covers this amendment" in out
    assert "# Manual corrigendum scaffold" not in out


def test_build_manual_template_bundle_exports_frontier_surface(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        corr_tools,
        "_load_patch_rows",
        lambda path=None: [
            {
                "stable_id": "sk20120991_1.pdf#0",
                "amendment_id": "991/2012",
                "lang": "fi",
                "source_pdf": "akn/fi/act/statute-consolidated/2012/991/media/corrigenda/sk20120991_1.pdf",
                "pdf_name": "sk20120991_1.pdf",
                "correction_index": 0,
                "correction_type": "johtolause",
                "location_desc": "johtolause",
                "wrong_text": "sekä 43 b ja 43 c §,",
                "correct_text": "sekä väliaikaisesti 43 b ja 43 c §,",
                "llm_confidence": "high",
                "verified_in_source": 0,
                "date_published": "1.1.2013",
                "sha256": "c" * 64,
            },
        ],
    )
    monkeypatch.setattr(corr_tools, "_SOURCE_DEFECT_YAML", tmp_path / "source_defect_fixes.yaml")

    class _Store:
        def read_source(self, sid):
            assert sid == "2012/991"
            return b"<root/>"

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())
    monkeypatch.setattr(corr_tools, "_verify_in_source_xml", lambda source_xml, wrong_text: False)
    monkeypatch.setattr(
        corr_tools,
        "_looks_like_attachment_only_correction",
        lambda location_desc, correction_type, source_xml: False,
    )

    bundle = corr_tools.build_manual_template_bundle("991/2012", db_path=tmp_path / "missing.jsonl")

    assert bundle["entry_count"] == 1
    assert bundle["entries"] == [
        {
            "amendment_id": "991/2012",
            "wrong_text": "sekä 43 b ja 43 c §,",
            "correct_text": "sekä väliaikaisesti 43 b ja 43 c §,",
            "correction_type": "johtolause",
            "notes": (
                "source_pdf=sk20120991_1.pdf; location=johtolause; "
                "extraction_source=high; db_verified=0; current_verify=False"
            ),
            "verified": "",
        }
    ]
    assert len(bundle["source_witnesses"]) == 1
    assert bundle["source_witnesses"][0]["digest"] == "c" * 64
    assert len(bundle["frontier_work_items"]) == 1
    frontier = bundle["frontier_work_items"][0]
    assert frontier["frontier_family"] == "fi_corrigendum_manual_override"
    assert frontier["executable"] is False
    assert frontier["effect_execution_authorization"] is False
    report = bundle["evidence_surface_report"]
    assert report["report_kind"] == "finland_corrigendum_manual_template"
    assert report["replay_claims"] is False
    assert report["summary"]["entry_count"] == 1
    assert report["summary"]["frontier_work_item_count"] == 1
    assert report["summary"]["source_witness_digest_coverage_counts"] == {
        "artifact_and_preview_digest": 1
    }


def test_corrigendum_review_prints_grouped_amendment_evidence(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_review_bundle",
        lambda statute_id, mode="legal_pit", db_path=None: {
            "statute_id": statute_id,
            "mode": mode,
            "title": "Test statute",
            "overall_score": 0.93,
            "section_score": 0.98,
            "source_pathologies": [],
            "contingent_effective_sources": [],
            "amendments": [
                {
                    "amendment_id": "2019/577",
                    "db_amendment_id": "577/2019",
                    "blame_title": "Laki testisäädöksen muuttamisesta",
                    "sections": [
                        {"section": "section:6a", "diagnosis": "REPLAY_MISSING", "oracle_version": ""},
                    ],
                    "linked_sections": [
                        {
                            "section": "section:7",
                            "diagnosis": "REPLAY_EXTRA",
                            "oracle_version": "",
                            "why": "DESTRUCTIVE_SHAPE_LOSS_RISK 7 §",
                        }
                    ],
                    "corrigendum_db_rows": 6,
                    "corrigendum_no_match_rows": 2,
                    "corrigendum_verified_rows": 0,
                    "corrigendum_types": ["johtolause", "table"],
                    "corrigendum_pdfs": ["sk20190577_1.pdf", "sk20190577_2.pdf"],
                    "manual_override_count": 0,
                    "manual_template_entry_count": 2,
                    "relevance_kinds": ["blame", "source_pathology"],
                    "source_pathology_codes": ["DESTRUCTIVE_SHAPE_LOSS_RISK"],
                    "source_pathology_targets": ["7 §"],
                    "contingent_effective": False,
                }
            ],
            "unblamed_sections": [
                {"section": "liitteet", "diagnosis": "LIITE_DIFF", "oracle_version": ""}
            ],
        },
    )

    corr_tools._cmd_review(
        Namespace(statute_id="1995/1552", mode="legal_pit", db=None, json=False)
    )

    out = capsys.readouterr().out
    assert "Related amendments: 1" in out
    assert "2019/577  sections=1  linked=1  db_rows=6  no_match=2  manual=0  manual_open=2" in out
    assert "reasons: blame, source_pathology" in out
    assert "types: johtolause, table" in out
    assert "- section:6a: REPLAY_MISSING" in out
    assert "related current sections:" in out
    assert "- section:7: REPLAY_EXTRA via DESTRUCTIVE_SHAPE_LOSS_RISK 7 §" in out
    assert "Unblamed sections:" in out


def test_build_review_bundle_links_source_pathology_amendment_to_current_section(
    monkeypatch, tmp_path: Path
) -> None:
    official_path = tmp_path / "corrigendum_official_fi.jsonl"
    official_path.write_text(
        '{"statute_id":"1995/1598","amendment_id":"1334/2004","lang":"fi",'
        '"source_pdf":"akn/fi/act/statute-consolidated/1995/1598/media/corrigenda/sk20041334_1.pdf",'
        '"pdf_name":"sk20041334_1.pdf","date_published":"1.1.2005",'
        '"correction_item_count":1,"sha256":"'
        + ("a" * 64)
        + '","verified_in_source":1,"correction_type":"johtolause"}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(corr_tools, "_SOURCE_DEFECT_YAML", tmp_path / "source_defect_fixes.yaml")
    monkeypatch.setattr(
        oracle_check,
        "_classify_statute",
        lambda statute_id, mode: ClassifyResult(
            sid=statute_id,
            title="Test statute",
            mode=mode,
            overall_score=0.91,
            section_score=0.95,
            section_results=[
                {
                    "section": "chapter:13/section:48",
                    "diagnosis": "REPLAY_EXTRA",
                    "blame_source": "",
                    "blame_title": "",
                    "oracle_version": "",
                }
            ],
            source_pathologies=[
                {
                    "code": "DESTRUCTIVE_SHAPE_LOSS_RISK",
                    "message": "x",
                    "source_statute": "2004/1334",
                    "target_kind": "P",
                    "target_label": "48 §",
                }
            ],
            contingent_effective_sources=[],
        ),
    )

    bundle = corr_tools.build_review_bundle(
        "1995/1598",
        mode="legal_pit",
        db_path=official_path,
    )

    assert len(bundle["amendments"]) == 1
    amendment = bundle["amendments"][0]
    assert amendment["amendment_id"] == "2004/1334"
    assert amendment["relevance_kinds"] == ["source_pathology"]
    assert amendment["source_pathology_targets"] == ["48 §"]
    assert amendment["linked_sections"] == [
        {
            "section": "chapter:13/section:48",
            "diagnosis": "REPLAY_EXTRA",
            "oracle_version": "",
            "why": "DESTRUCTIVE_SHAPE_LOSS_RISK 48 §",
        }
    ]
    assert len(amendment["source_witnesses"]) == 1
    assert amendment["source_witnesses"][0]["source_role"] == "finland_corrigendum_pdf"
    assert amendment["source_witnesses"][0]["digest"] == "a" * 64
    report = bundle["evidence_surface_report"]
    assert report["report_kind"] == "finland_corrigendum_review"
    assert report["replay_claims"] is False
    assert report["summary"]["corrigendum_source_witness_count"] == 1
    assert report["summary"]["corrigendum_source_witness_digest_coverage_counts"] == {
        "artifact_and_preview_digest": 1
    }


def test_corrigendum_open_manual_prints_rows(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "list_open_manual_candidates",
        lambda db_path=None, limit=20, include_all=False: [
            {
                "amendment_id": "442/2016",
                "db_row_count": 4,
                "db_no_match_rows": 2,
                "open_manual_rows": 1,
                "attachment_only_rows": 0,
                "manual_entry_count": 2,
            }
        ],
    )

    corr_tools._cmd_open_manual(Namespace(db=None, limit=20, all=False, json=False))

    out = capsys.readouterr().out
    assert "AMENDMENT" in out
    assert "442/2016" in out
    assert "1" in out


def test_corrigendum_open_manual_proof_report_prints_bundle(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_open_manual_bundle",
        lambda db_path=None, limit=20, include_all=False: {
            "rows": [
                {
                    "amendment_id": "442/2016",
                    "open_manual_rows": 1,
                }
            ],
            "row_count": 1,
            "limit": limit,
            "include_all": include_all,
            "evidence_surface_report": {
                "report_kind": "finland_corrigendum_open_manual",
                "replay_claims": False,
            },
        },
    )

    corr_tools._cmd_open_manual(
        Namespace(db=None, limit=20, all=False, json=False, proof_report=True)
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["row_count"] == 1
    assert payload["evidence_surface_report"]["report_kind"] == "finland_corrigendum_open_manual"
    assert payload["evidence_surface_report"]["replay_claims"] is False


def test_build_open_manual_bundle_exports_evidence_surface(monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "list_open_manual_candidates",
        lambda db_path=None, limit=20, include_all=False: [
            {
                "amendment_id": "442/2016",
                "db_row_count": 4,
                "db_no_match_rows": 2,
                "open_manual_rows": 1,
                "attachment_only_rows": 0,
                "manual_entry_count": 0,
            }
        ],
    )

    bundle = corr_tools.build_open_manual_bundle(limit=5)

    assert bundle["row_count"] == 1
    report = cast("dict[str, object]", bundle["evidence_surface_report"])
    assert report["report_kind"] == "finland_corrigendum_open_manual"
    summary = cast("dict[str, object]", report["summary"])
    assert summary["candidate_count"] == 1
    assert report["replay_claims"] is False


def test_corrigendum_provenance_prints_summary(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_provenance_bundle",
        lambda amendment_id, db_path=None: {
            "amendment_id": amendment_id,
            "row_count": 2,
            "verified_count": 1,
            "manual_exact_count": 1,
            "attachment_only_count": 0,
            "open_manual_candidate_count": 0,
            "manual_entry_count": 2,
            "source_defect_yaml_path": "/tmp/source_defect_fixes.yaml",
            "rows": [
                {
                    "correction_index": 0,
                    "correction_type": "johtolause",
                    "db_verified": 1,
                    "current_verified": True,
                    "provenance_status": "source_verified",
                    "source_pdf": "sk20160442_1.pdf",
                    "location_desc": "johtolause",
                },
                {
                    "correction_index": 1,
                    "correction_type": "johtolause",
                    "db_verified": 0,
                    "current_verified": False,
                    "provenance_status": "manual_override_exact",
                    "source_pdf": "sk20160442_1.pdf",
                    "location_desc": "johtolause",
                },
            ],
        },
    )

    corr_tools._cmd_provenance(
        Namespace(amendment_id="442/2016", db=None, json=False)
    )

    out = capsys.readouterr().out
    assert "Amendment    : 442/2016" in out
    assert "Items        : 2" in out
    assert "Manual exact : 1" in out
    assert "source_verified" in out
    assert "manual_override_exact" in out


def test_corrigendum_overview_prints_summary(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "build_overview_bundle",
        lambda db_path=None, limit=10, live=False: {
            "mode": "stored",
            "records_path": "/tmp/corrigendum_official_fi.jsonl",
            "source_defect_yaml_path": "/tmp/source_defect_fixes.yaml",
            "official_item_count": 12,
            "amendment_count": 5,
            "source_pdf_count": 4,
            "missing_amendment_id_count": 0,
            "missing_date_published_count": 3,
            "source_date_status_counts": {"present": 2, "xml_ref_without_date": 2},
            "type_counts": {"johtolause": 5, "prose": 7},
            "status_counts": {
                "source_verified": 9,
                "manual_override_exact": 1,
                "amendment_manually_overridden": 1,
                "attachment_only": 0,
                "unresolved_unverified": 1,
                "unresolved_unreviewed": 0,
                "open_manual_candidate": 0,
            },
            "top_unresolved_amendments": [
                {
                    "amendment_id": "577/2019",
                    "unresolved_unverified": 1,
                    "unresolved_unreviewed": 0,
                    "item_count": 6,
                    "manual_entry_count": 0,
                }
            ],
            "top_open_manual_amendments": [],
            "top_attachment_only_amendments": [],
        },
    )

    corr_tools._cmd_overview(Namespace(db=None, limit=10, live=False, json=False))

    out = capsys.readouterr().out
    assert "Mode         : stored" in out
    assert "Official     : 12 items" in out
    assert "Source date  : present=2, xml_ref_without_date=2" in out
    assert "source_verified" in out
    assert "Top unresolved amendments:" in out
    assert "577/2019" in out


def test_build_provenance_bundle_classifies_row_statuses(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        corr_tools,
        "_load_patch_rows",
        lambda path=None: [
            {
                "stable_id": "sk20160442_1.pdf#0",
                "amendment_id": "442/2016",
                "lang": "fi",
                "source_pdf": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf",
                "pdf_name": "sk20160442_1.pdf",
                "correction_index": 0,
                "correction_type": "johtolause",
                "location_desc": "johtolause",
                "wrong_text": "alpha",
                "correct_text": "beta",
                "llm_confidence": "high",
                "verified_in_source": 1,
                "date_published": "31.5.2016",
                "sha256": "b" * 64,
            },
            {
                "stable_id": "sk20160442_1.pdf#1",
                "amendment_id": "442/2016",
                "lang": "fi",
                "source_pdf": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf",
                "pdf_name": "sk20160442_1.pdf",
                "correction_index": 1,
                "correction_type": "johtolause",
                "location_desc": "johtolause",
                "wrong_text": "gamma",
                "correct_text": "delta",
                "llm_confidence": "medium",
                "verified_in_source": 0,
                "date_published": "31.5.2016",
                "sha256": "b" * 64,
            },
        ],
    )

    source_defect_yaml = tmp_path / "source_defect_fixes.yaml"
    source_defect_yaml.write_text(
        "- amendment_id: \"442/2016\"\n"
        "  wrong_text: \"gamma\"\n"
        "  correct_text: \"delta\"\n"
        "  correction_type: johtolause\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(corr_tools, "_SOURCE_DEFECT_YAML", source_defect_yaml)

    class _Store:
        def read_source(self, sid):
            assert sid == "2016/442"
            return b"<root/>"

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())
    monkeypatch.setattr(
        corr_tools,
        "_verify_in_source_xml",
        lambda source_xml, wrong_text: True if wrong_text == "alpha" else False,
    )
    monkeypatch.setattr(
        corr_tools,
        "_looks_like_attachment_only_correction",
        lambda location_desc, correction_type, source_xml: False,
    )

    bundle = corr_tools.build_provenance_bundle("442/2016", db_path=tmp_path / "missing.jsonl")

    assert bundle["row_count"] == 2
    assert bundle["verified_count"] == 1
    assert bundle["manual_exact_count"] == 1
    assert bundle["open_manual_candidate_count"] == 0
    assert [row["provenance_status"] for row in bundle["rows"]] == [
        "source_verified",
        "manual_override_exact",
    ]
    assert len(bundle["source_witnesses"]) == 1
    assert bundle["source_witnesses"][0]["source_role"] == "finland_corrigendum_pdf"
    assert bundle["source_witnesses"][0]["digest"] == "b" * 64
    assert all(row["source_witness"]["digest"] == "b" * 64 for row in bundle["rows"])
    report = bundle["evidence_surface_report"]
    assert report["report_kind"] == "finland_corrigendum_provenance"
    assert report["replay_claims"] is False
    assert report["agreement_claims"] is False
    assert report["summary"]["provenance_row_count"] == 2
    assert report["summary"]["source_witness_count"] == 1
    assert report["summary"]["status_counts"] == {
        "manual_override_exact": 1,
        "source_verified": 1,
    }
    assert report["summary"]["source_witness_digest_coverage_counts"] == {
        "artifact_and_preview_digest": 1
    }


def test_build_overview_bundle_counts_statuses(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        corr_tools,
        "_load_patch_rows",
        lambda path=None: [
            {
                "stable_id": "a#0",
                "amendment_id": "442/2016",
                "lang": "fi",
                "source_pdf": "a.pdf",
                "correction_index": 0,
                "correction_type": "johtolause",
                "location_desc": "johtolause",
                "wrong_text": "alpha",
                "correct_text": "beta",
            },
            {
                "stable_id": "b#0",
                "amendment_id": "577/2019",
                "lang": "fi",
                "source_pdf": "b.pdf",
                "correction_index": 0,
                "correction_type": "table",
                "location_desc": "liite 1",
                "wrong_text": "gamma",
                "correct_text": "delta",
            },
        ],
    )
    monkeypatch.setattr(corr_tools, "_SOURCE_DEFECT_YAML", tmp_path / "source_defect_fixes.yaml")
    monkeypatch.setattr(
        corr_tools,
        "load_source_records",
        lambda path=None: [
            {"lang": "fi", "date_status": "present"},
            {"lang": "fi", "date_status": "xml_ref_without_date"},
        ],
    )
    (tmp_path / "source_defect_fixes.yaml").write_text(
        "- amendment_id: \"442/2016\"\n"
        "  wrong_text: \"alpha\"\n"
        "  correct_text: \"beta2\"\n"
        "  correction_type: johtolause\n",
        encoding="utf-8",
    )

    class _Store:
        def read_source(self, sid):
            return b'<root href="media/x.pdf" />'

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())
    monkeypatch.setattr(
        corr_tools,
        "_verify_in_source_xml",
        lambda source_xml, wrong_text: True if wrong_text == "alpha" else False,
    )
    monkeypatch.setattr(
        corr_tools,
        "_looks_like_attachment_only_correction",
        lambda location_desc, correction_type, source_xml: correction_type == "table",
    )

    bundle = corr_tools.build_overview_bundle(db_path=tmp_path / "missing.jsonl", limit=5, live=True)

    assert bundle["mode"] == "live"
    assert bundle["limit"] == 5
    assert bundle["official_item_count"] == 2
    assert bundle["missing_amendment_id_count"] == 0
    assert bundle["missing_date_published_count"] == 2
    assert bundle["source_date_status_counts"] == {"present": 1, "xml_ref_without_date": 1}
    assert bundle["status_counts"]["source_verified"] == 1
    assert bundle["status_counts"]["attachment_only"] == 1
    assert bundle["top_attachment_only_amendments"][0]["amendment_id"] == "577/2019"
    report = bundle["evidence_surface_report"]
    assert report["report_kind"] == "finland_corrigendum_overview"
    assert report["replay_claims"] is False
    assert report["agreement_claims"] is False
    assert report["summary"]["official_item_count"] == 2
    assert report["summary"]["amendment_count"] == 2
    assert report["summary"]["top_attachment_only_amendment_count"] == 1
    assert report["summary"]["source_completeness_status_count"] == 1
    assert {row["surface"] for row in report["rows"]} == {
        "corrigendum_overview_attachment_only_amendment",
        "source_completeness_status",
    }
    source_status = next(row for row in report["rows"] if row["surface"] == "source_completeness_status")
    assert source_status["effect_execution_authorization"] is False


def test_build_source_manifest_records_groups_items_per_pdf(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        corr_tools,
        "_load_patch_rows",
        lambda path=None: [
            {
                "stable_id": "a#0",
                "source_pdf": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf",
                "statute_id": "2013/23",
                "amendment_id": "442/2016",
                "lang": "fi",
                "correction_index": 0,
                "date_published": "2016-06-01",
            },
            {
                "stable_id": "a#1",
                "source_pdf": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf",
                "statute_id": "2013/23",
                "amendment_id": "442/2016",
                "lang": "fi",
                "correction_index": 1,
                "date_published": "2016-06-01",
            },
            {
                "stable_id": "b#0",
                "source_pdf": "akn/fi/act/statute-consolidated/2019/577/media/corrigenda/sk20190577_1.pdf",
                "statute_id": "2019/577",
                "amendment_id": "577/2019",
                "lang": "fi",
                "correction_index": 0,
                "date_published": "2019-07-01",
            },
        ],
    )

    class _Store:
        def oracle_path_index(self):
            return {}

        def read_oracle(self, sid: str):
            return None

        def read_corrigendum_media(self, sid: str, filename: str):
            return {
                ("2013/23", "sk20160442_1.pdf"): b"pdf-a",
                ("2019/577", "sk20190577_1.pdf"): b"pdf-b",
            }[(sid, filename)]

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())

    records = corr_tools.build_source_manifest_records(records_path=tmp_path / "ignored.jsonl")

    assert len(records) == 2
    assert records[0]["amendment_id"] == "442/2016"
    assert records[0]["correction_item_count"] == 2
    assert records[0]["pdf_name"] == "sk20160442_1.pdf"
    assert records[0]["date_status"] == "present"
    assert records[0]["sha256"] == hashlib.sha256(b"pdf-a").hexdigest()
    assert records[1]["amendment_id"] == "577/2019"


def test_build_source_manifest_bundle_exports_source_witness_report(tmp_path: Path) -> None:
    records = [
        {
            "source_pdf": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf",
            "pdf_name": "sk20160442_1.pdf",
            "statute_id": "2013/23",
            "amendment_id": "442/2016",
            "lang": "fi",
            "date_published": "2016-06-01",
            "date_status": "present",
            "correction_item_count": 2,
            "sha256": "d" * 64,
            "size_bytes": 321,
        },
        {
            "source_pdf": "akn/fi/act/statute-consolidated/2019/577/media/corrigenda/sk20190577_1.pdf",
            "pdf_name": "sk20190577_1.pdf",
            "statute_id": "2019/577",
            "amendment_id": "577/2019",
            "lang": "fi",
            "date_published": "",
            "date_status": "xml_ref_without_date",
            "correction_item_count": 1,
            "sha256": "e" * 64,
            "size_bytes": 111,
        },
    ]

    bundle = corr_tools.build_source_manifest_bundle(
        records,
        mode="stored",
        official_records_path=tmp_path / "official.jsonl",
        source_records_path=tmp_path / "sources.jsonl",
        limit=1,
    )

    assert bundle["mode"] == "stored"
    assert bundle["limit"] == 1
    assert bundle["pdf_count"] == 2
    assert bundle["amendment_count"] == 2
    assert bundle["total_item_count"] == 3
    assert bundle["date_status_counts"] == {"present": 1, "xml_ref_without_date": 1}
    assert bundle["records_truncated"] is True
    assert len(bundle["records"]) == 1
    assert len(bundle["source_witnesses"]) == 1
    assert bundle["source_witnesses"][0]["digest"] == "d" * 64
    report = bundle["evidence_surface_report"]
    assert report["report_kind"] == "finland_corrigendum_sources"
    assert report["replay_claims"] is False
    assert report["summary"]["pdf_count"] == 2
    assert report["summary"]["shown_record_count"] == 1
    assert report["summary"]["source_witness_digest_coverage_counts"] == {
        "artifact_and_preview_digest": 1
    }


def test_build_source_manifest_records_backfills_missing_metadata_from_xml_refs(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        corr_tools,
        "_load_patch_rows",
        lambda path=None: [
            {
                "stable_id": "x#0",
                "source_pdf": "akn/fi/act/statute-consolidated/2009/1705/media/corrigenda/sk_20241079_1.pdf",
                "statute_id": "2009/1705",
                "amendment_id": None,
                "lang": "fi",
                "correction_index": 0,
                "date_published": None,
            }
        ],
    )

    class _Store:
        def read_oracle(self, sid: str):
            return None

        def read_corrigendum_media(self, sid: str, filename: str):
            assert sid == "2009/1705"
            assert filename == "sk_20241079_1.pdf"
            return b"pdf-x"

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())
    monkeypatch.setattr(
        corr_tools,
        "_get_xml_corrigendum_refs",
        lambda cs, sid: [
            {
                "pdf_href": "corrigenda/sk_20241079_1.pdf",
                "date": "3.7.2025",
                "ref_text": "1079/2024",
            }
        ],
    )

    records = corr_tools.build_source_manifest_records(records_path=tmp_path / "ignored.jsonl")

    assert records == [
        {
            "source_pdf": "akn/fi/act/statute-consolidated/2009/1705/media/corrigenda/sk_20241079_1.pdf",
            "pdf_name": "sk_20241079_1.pdf",
            "statute_id": "2009/1705",
            "amendment_id": "1079/2024",
            "lang": "fi",
            "date_published": "3.7.2025",
            "date_status": "present",
            "correction_item_count": 1,
            "sha256": hashlib.sha256(b"pdf-x").hexdigest(),
            "size_bytes": 5,
        }
    ]


def test_build_source_manifest_records_classifies_missing_date_status(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        corr_tools,
        "_load_patch_rows",
        lambda path=None: [
            {
                "stable_id": "x#0",
                "source_pdf": "akn/fi/act/statute-consolidated/1991/1512/media/corrigenda/sk19911512_1.pdf",
                "statute_id": "1991/1512",
                "amendment_id": "1512/1991",
                "lang": "fi",
                "correction_index": 0,
                "date_published": None,
            }
        ],
    )

    class _Store:
        def read_oracle(self, sid: str):
            return None

        def read_corrigendum_media(self, sid: str, filename: str):
            return b"pdf-y"

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())
    monkeypatch.setattr(
        corr_tools,
        "_get_xml_corrigendum_refs",
        lambda cs, sid: [
            {
                "pdf_href": "corrigenda/sk19911512_1.pdf",
                "date": None,
                "ref_text": "1512/1991",
            }
        ],
    )

    records = corr_tools.build_source_manifest_records(records_path=tmp_path / "ignored.jsonl")

    assert records[0]["date_status"] == "xml_ref_without_date"


def test_corrigendum_sources_prints_summary(capsys, monkeypatch, tmp_path: Path) -> None:
    stored_path = tmp_path / "corrigendum_sources_fi.jsonl"
    monkeypatch.setattr(corr_tools, "_SOURCES_TEXT", stored_path)
    monkeypatch.setattr(
        corr_tools,
        "load_source_records",
        lambda path=None: [
            {
                "source_pdf": "akn/.../sk20160442_1.pdf",
                "pdf_name": "sk20160442_1.pdf",
                "statute_id": "2013/23",
                "amendment_id": "442/2016",
                "lang": "fi",
                "date_published": "2016-06-01",
                "date_status": "present",
                "correction_item_count": 2,
                "sha256": "abc123def456",
                "size_bytes": 321,
            }
        ],
    )

    corr_tools._cmd_sources(Namespace(db=None, refresh=False, limit=5, json=False))

    out = capsys.readouterr().out
    assert "Mode         : stored" in out
    assert "PDFs         : 1" in out
    assert "Items        : 2" in out
    assert "Date status  : present=1" in out
    assert "sk20160442_1.pdf" in out


def test_build_official_metadata_backfill_fills_missing_metadata(monkeypatch, tmp_path: Path) -> None:
    official_path = tmp_path / "corrigendum_official_fi.jsonl"
    monkeypatch.setattr(
        corr_tools,
        "load_official_records",
        lambda path=None: [
            {
                "stable_id": "x#0",
                "source_pdf": "akn/fi/act/statute-consolidated/2009/1705/media/corrigenda/sk_20241079_1.pdf",
                "statute_id": "2009/1705",
                "amendment_id": None,
                "lang": "fi",
                "correction_index": 0,
                "date_published": None,
            }
        ],
    )

    class _Store:
        def read_oracle(self, sid: str):
            return b"<xml />"

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())
    monkeypatch.setattr(
        corr_tools,
        "_get_xml_corrigendum_refs",
        lambda cs, sid: [
            {
                "pdf_href": "corrigenda/sk_20241079_1.pdf",
                "date": "3.7.2025",
                "ref_text": "1079/2024",
            }
        ],
    )

    bundle = corr_tools.build_official_metadata_backfill(records_path=official_path)

    assert bundle["changed_count"] == 1
    assert bundle["changed_items"][0]["after_amendment_id"] == "1079/2024"
    assert bundle["changed_items"][0]["after_date_published"] == "3.7.2025"
    assert bundle["records"][0]["amendment_id"] == "1079/2024"
    assert bundle["records"][0]["date_published"] == "3.7.2025"


def test_build_official_metadata_backfill_classifies_residual_missing_dates(monkeypatch, tmp_path: Path) -> None:
    official_path = tmp_path / "corrigendum_official_fi.jsonl"
    monkeypatch.setattr(
        corr_tools,
        "load_official_records",
        lambda path=None: [
            {
                "stable_id": "x#0",
                "source_pdf": "akn/fi/act/statute-consolidated/1991/1512/media/corrigenda/sk19911512_1.pdf",
                "statute_id": "1991/1512",
                "amendment_id": "1512/1991",
                "lang": "fi",
                "correction_index": 0,
                "date_published": None,
            }
        ],
    )

    class _Store:
        def read_oracle(self, sid: str):
            return b"<xml />"

    monkeypatch.setattr(corr_tools, "_make_corpus_store", lambda: _Store())
    monkeypatch.setattr(
        corr_tools,
        "_get_xml_corrigendum_refs",
        lambda cs, sid: [
            {
                "pdf_href": "corrigenda/sk19911512_1.pdf",
                "date": None,
                "ref_text": "1512/1991",
            }
        ],
    )

    bundle = corr_tools.build_official_metadata_backfill(records_path=official_path)

    assert bundle["changed_count"] == 0
    assert bundle["residual_missing_date_counts"] == {"xml_ref_without_date": 1}
    assert bundle["residual_missing_date_samples"]["xml_ref_without_date"] == [
        {
            "pdf_name": "sk19911512_1.pdf",
            "amendment_id": "1512/1991",
            "statute_id": "1991/1512",
        }
    ]


def test_corrigendum_verify_updates_adjudication_text_corpus(
    capsys, monkeypatch, tmp_path: Path
) -> None:
    official_path = tmp_path / "corrigendum_official_fi.jsonl"
    adjudication_path = tmp_path / "corrigendum_adjudications_fi.jsonl"
    official_path.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(corr_tools, "_OFFICIAL_TEXT", official_path)
    monkeypatch.setattr(corr_tools, "_ADJUDICATIONS_TEXT", adjudication_path)
    monkeypatch.setattr(
        corr_tools,
        "load_official_records",
        lambda path=None: [
            {
                "stable_id": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf#0",
                "lang": "fi",
                "correction_type": "johtolause",
                "amendment_id": "442/2016",
                "wrong_text": "18 §:n 4 ja 5 momentti ja 31 § ja",
            }
        ],
    )
    monkeypatch.setattr(
        corr_tools,
        "load_adjudication_records",
        lambda path=None: [
            {
                "stable_id": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf#0",
                "verified_in_source": 0,
            }
        ],
    )
    monkeypatch.setattr(corr_tools, "_verify_in_source", lambda amendment_id, wrong_text: True)

    written: list[dict] = []

    def _capture(records: list[dict], path=None):
        written[:] = records
        return Path(path) if path is not None else adjudication_path

    monkeypatch.setattr(corr_tools, "write_adjudication_records", _capture)

    corr_tools._cmd_verify(Namespace(type="johtolause", amendment_id="442/2016"))

    out = capsys.readouterr().out
    assert "Verifying 1 johtolause corrections against the corpus store for 442/2016" in out
    assert "Updated: 1  Found in source: 1  Not found: 0  Skipped: 0" in out
    assert written == [
        {
            "stable_id": "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf#0",
            "verified_in_source": 1,
        }
    ]


def test_classify_corrigendum_locators_parses_finlex_scheme_and_rejects_legacy() -> None:
    finnish, swedish, other, unparsed = corr_tools._classify_corrigendum_locators(
        [
            # Current finlex://sd-cons scheme; same PDF cached under two versions
            # must deduplicate to one (sid, filename) entry.
            "finlex://sd-cons/1734/4-000/fin@20180107/media/corrigenda/sk20090135_1.pdf",
            "finlex://sd-cons/1734/4-000/fin@20190812/media/corrigenda/sk20090135_1.pdf",
            # Swedish fs* series under the same statute — reported distinctly.
            "finlex://sd-cons/1734/4-000/swe@20230451/media/corrigenda/fs20090135_1.pdf",
            # Legacy akn scheme is no longer accepted — lands in unparsed.
            "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf",
            # Unrecognized filename series.
            "finlex://sd-cons/2002/1248/fin@20200101/media/corrigenda/zz20200001_1.pdf",
            # Malformed locator — statute id not extractable.
            "finlex://bogus/media/corrigenda/sk20210001_1.pdf",
            # Non-PDF entries are ignored entirely.
            "finlex://sd-cons/1734/4-000/fin@20180107/main.xml",
        ]
    )

    assert finnish == {"1734/4-000": {"sk20090135_1.pdf"}}
    assert swedish == {"1734/4-000": {"fs20090135_1.pdf"}}
    assert other == {"2002/1248": {"zz20200001_1.pdf"}}
    assert unparsed == [
        "akn/fi/act/statute-consolidated/2013/23/media/corrigenda/sk20160442_1.pdf",
        "finlex://bogus/media/corrigenda/sk20210001_1.pdf",
    ]


def test_status_corpus_reports_counts_and_loud_diagnostics(capsys, monkeypatch) -> None:
    monkeypatch.setattr(
        corr_tools,
        "list_cached_corrigendum_locators",
        lambda cs, sid=None, filename=None: [
            "finlex://sd-cons/1734/4-000/fin@20180107/media/corrigenda/sk20090135_1.pdf",
            "finlex://sd-cons/1734/4-000/fin@20190812/media/corrigenda/sk20090135_1.pdf",
            "finlex://sd-cons/2002/1248/fin@20200101/media/corrigenda/sk20030001_1.pdf",
            "finlex://sd-cons/1734/4-000/swe@20230451/media/corrigenda/fs20090135_1.pdf",
            "finlex://bogus/media/corrigenda/sk20210001_1.pdf",
        ],
    )

    corr_tools._status_corpus(cs=object())

    out = capsys.readouterr().out
    assert "Finnish (sk*) corrigendum PDFs : 2" in out
    assert "Statutes affected (Finnish)    : 2" in out
    assert "Swedish (fs*) corrigendum PDFs : 1" in out
    assert "excluded from breakdowns" in out
    # Malformed locator must surface as a loud counted diagnostic with the
    # offending locator embedded, not be silently skipped.
    assert "DIAGNOSTIC corrigendum-locator-unparsed: 1 locator(s)" in out
    assert "finlex://bogus/media/corrigenda/sk20210001_1.pdf" in out


@pytest.mark.parametrize("missing_id", (False, True))
def test_backfill_meta_update_can_read_its_output_and_repair_missing_id(
    tmp_path: Path, missing_id: bool,
) -> None:
    from lawvm.finland import corrigendum_records

    path = tmp_path / "backfill.jsonl"
    row = {
        "stable_id": "sk20220661_1.pdf#0",
        "amendment_id": None if missing_id else "661/2022",
        "correction_type": "johtolause", "wrong_text": "old", "correct_text": "new",
    }
    if missing_id:
        row["source_pdf"] = "sk20220661_1.pdf"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    assert corrigendum_records.load_official_records(path) == [row]
    bundle = corr_tools.build_official_metadata_backfill(records_path=path)
    assert bundle["changed_count"] == int(missing_id)
    assert bundle["records"][0]["amendment_id"] == "661/2022"
    for expected_changed in (int(missing_id), 0):
        result = subprocess.run(
            ["uv", "run", "--no-sync", "lawvm", "corrigendum", "backfill-meta",
             "--db", str(path), "--update"],
            capture_output=True, text=True, check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert "Items        : 1" in result.stdout
        assert f"Changed      : {expected_changed}" in result.stdout
        assert "Updated path : " in result.stdout
        assert corrigendum_records.load_official_records(path)[0]["amendment_id"] == "661/2022"
